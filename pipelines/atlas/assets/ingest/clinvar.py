"""ClinVar GRCh38 missense variants ingest -> Bronze Iceberg.

Streams NCBI ClinVar ``variant_summary.txt.gz``, filters to human GRCh38
missense SNVs with Pathogenic or Benign clinical assertions, resolves each
record deterministically to a reviewed human UniProt accession via UniProt's
``HUMAN_9606_idmapping.dat.gz`` (RefSeq_NT -> GeneID -> HGNC, never gene
symbol), and commits ``bronze.clinvar`` to R2 Iceberg.
"""

import csv
import gzip
import io
import re
from collections.abc import Iterator
from typing import Any

import httpx
import polars as pl
from dagster import (
    AssetExecutionContext,
    AssetKey,
    MaterializeResult,
    MetadataValue,
    asset,
)

from atlas.logging import logger
from atlas.resources.http import IterBytesIO
from atlas.resources.iceberg import IcebergResource

CLINVAR_URL = "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz"
UNIPROT_IDMAPPING_URL = (
    "https://ftp.uniprot.org/pub/databases/uniprot/current_release/"
    "knowledgebase/idmapping/by_organism/HUMAN_9606_idmapping.dat.gz"
)

# 1. Map 3-letter IUPAC amino acids in HGVS p. notation to 1-letter codes.
AA3_TO_AA1: dict[str, str] = {
    "Ala": "A",
    "Arg": "R",
    "Asn": "N",
    "Asp": "D",
    "Cys": "C",
    "Gln": "Q",
    "Glu": "E",
    "Gly": "G",
    "His": "H",
    "Ile": "I",
    "Leu": "L",
    "Lys": "K",
    "Met": "M",
    "Phe": "F",
    "Pro": "P",
    "Ser": "S",
    "Thr": "T",
    "Trp": "W",
    "Tyr": "Y",
    "Val": "V",
}

_HGVS_MISSENSE_RE = re.compile(
    r"(NM_\d+(?:\.\d+)?)[^:]*:[^(]*\(p\.([A-Z][a-z]{2})(\d+)([A-Z][a-z]{2})\)"
)

_PATHOGENIC_TERMS: frozenset[str] = frozenset(
    {
        "Pathogenic",
        "Likely pathogenic",
        "Pathogenic/Likely pathogenic",
    }
)
_BENIGN_TERMS: frozenset[str] = frozenset(
    {
        "Benign",
        "Likely benign",
        "Benign/Likely benign",
    }
)

_REVIEW_STATUS_STARS: dict[str, int] = {
    "practice guideline": 4,
    "reviewed by expert panel": 3,
    "criteria provided, multiple submitters, no conflicts": 2,
    "criteria provided, conflicting classifications": 1,
    "criteria provided, single submitter": 1,
    "no assertion for the individual variant": 0,
    "no assertion criteria provided": 0,
    "no classification provided": 0,
    "no classification for the single variant": 0,
}

RAW_SCHEMA: dict[str, pl.DataType] = {
    "variation_id": pl.Int64(),
    "rs_id": pl.String(),
    "uniprot_accession": pl.String(),
    "protein_pos": pl.Int32(),
    "ref_aa": pl.String(),
    "alt_aa": pl.String(),
    "clinical_label": pl.String(),
    "clinical_significance_raw": pl.String(),
    "review_stars": pl.Int8(),
    "review_status": pl.String(),
    "phenotype_list": pl.String(),
    "refseq_transcript": pl.String(),
    "hgvs_p": pl.String(),
    "mapping_source": pl.String(),
}


def strip_refseq_version(refseq_id: str) -> str:
    """Strip trailing ``.<version>`` from a RefSeq transcript identifier."""
    return refseq_id.split(".", 1)[0]


def parse_hgvs_missense(name: str) -> tuple[str, int, str, str, str] | None:
    """Extract ``(refseq_transcript, protein_pos, ref_aa, alt_aa, hgvs_p)`` from ClinVar Name.

    Returns ``None`` for non-missense, synonymous, nonsense (``Ter``), or unparseable names.
    """
    match = _HGVS_MISSENSE_RE.search(name)
    if match is None:
        return None
    transcript, ref3, pos_str, alt3 = match.groups()
    ref1 = AA3_TO_AA1.get(ref3)
    alt1 = AA3_TO_AA1.get(alt3)
    if ref1 is None or alt1 is None or ref1 == alt1:
        return None
    pos = int(pos_str)
    if pos < 1:
        return None
    return transcript, pos, ref1, alt1, f"p.{ref3}{pos}{alt3}"


def normalize_clinical_label(clinical_significance: str) -> str | None:
    """Normalize ClinVar clinical significance into ``'pathogenic'`` or ``'benign'``."""
    cleaned = clinical_significance.strip()
    if cleaned in _PATHOGENIC_TERMS:
        return "pathogenic"
    if cleaned in _BENIGN_TERMS:
        return "benign"
    return None


def map_review_stars(review_status: str) -> int:
    """Convert ClinVar ``ReviewStatus`` string to standard 0-4 star count."""
    return _REVIEW_STATUS_STARS.get(review_status.strip().lower(), 0)


def build_idmapping_lookups(
    lines: Iterator[str],
    reviewed_accessions: set[str],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Build deterministic ``(refseq_nt, gene_id, hgnc_id) -> uniprot_accession`` maps.

    Restricts candidates strictly to ``reviewed_accessions`` and resolves ties by
    lexicographically smallest UniProt accession for reproducibility.
    """
    refseq_map: dict[str, str] = {}
    gene_map: dict[str, str] = {}
    hgnc_map: dict[str, str] = {}

    # 1. Scan idmapping.dat rows and keep only RefSeq_NT, GeneID, and HGNC for reviewed proteins.
    for line in lines:
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) != 3:
            continue
        acc, id_type, ext_id = parts
        if acc not in reviewed_accessions:
            continue
        if id_type == "RefSeq_NT":
            key = strip_refseq_version(ext_id)
            prev = refseq_map.get(key)
            if prev is None or acc < prev:
                refseq_map[key] = acc
        elif id_type == "GeneID":
            prev = gene_map.get(ext_id)
            if prev is None or acc < prev:
                gene_map[ext_id] = acc
        elif id_type == "HGNC":
            prev = hgnc_map.get(ext_id)
            if prev is None or acc < prev:
                hgnc_map[ext_id] = acc

    return refseq_map, gene_map, hgnc_map


def parse_clinvar_lines(
    lines: Iterator[str],
    refseq_map: dict[str, str],
    gene_map: dict[str, str],
    hgnc_map: dict[str, str],
) -> pl.DataFrame:
    """Parse ClinVar ``variant_summary.txt`` rows into canonical Bronze records."""
    # 1. Read header line and strip leading '#' on #AlleleID if present.
    reader = csv.reader(lines, delimiter="\t")
    try:
        header = next(reader)
    except StopIteration as exc:
        raise RuntimeError("ClinVar variant_summary stream was empty.") from exc

    header[0] = header[0].lstrip("#")
    col_idx = {name: i for i, name in enumerate(header)}
    required_cols = (
        "Type",
        "Name",
        "GeneID",
        "HGNC_ID",
        "ClinicalSignificance",
        "RS# (dbSNP)",
        "PhenotypeList",
        "Assembly",
        "ReviewStatus",
        "VariationID",
    )
    missing = [c for c in required_cols if c not in col_idx]
    if missing:
        raise RuntimeError(f"ClinVar header missing expected columns: {missing}")

    i_type = col_idx["Type"]
    i_name = col_idx["Name"]
    i_gene = col_idx["GeneID"]
    i_hgnc = col_idx["HGNC_ID"]
    i_sig = col_idx["ClinicalSignificance"]
    i_rs = col_idx["RS# (dbSNP)"]
    i_pheno = col_idx["PhenotypeList"]
    i_asm = col_idx["Assembly"]
    i_rev = col_idx["ReviewStatus"]
    i_vid = col_idx["VariationID"]
    i_origin = col_idx.get("OriginSimple")

    rows: list[dict[str, Any]] = []
    # 2. Stream-filter to germline GRCh38 missense SNVs with Pathogenic or Benign labels.
    for record in reader:
        if len(record) <= i_vid:
            continue
        if record[i_asm] != "GRCh38":
            continue
        if record[i_type] != "single nucleotide variant":
            continue
        if (
            i_origin is not None
            and len(record) > i_origin
            and record[i_origin].strip().lower() == "somatic"
        ):
            continue

        label = normalize_clinical_label(record[i_sig])
        if label is None:
            continue

        parsed_p = parse_hgvs_missense(record[i_name])
        if parsed_p is None:
            continue
        transcript, pos, ref_aa, alt_aa, hgvs_p = parsed_p

        # 3. Resolve to reviewed UniProt accession via RefSeq_NT -> GeneID -> HGNC.
        acc: str | None = None
        mapping_source = ""
        base_tx = strip_refseq_version(transcript)
        if base_tx in refseq_map:
            acc = refseq_map[base_tx]
            mapping_source = "RefSeq_NT"
        elif record[i_gene] in gene_map:
            acc = gene_map[record[i_gene]]
            mapping_source = "GeneID"
        elif record[i_hgnc] in hgnc_map:
            acc = hgnc_map[record[i_hgnc]]
            mapping_source = "HGNC"

        if acc is None:
            continue

        rs_raw = record[i_rs].strip()
        rs_id = f"rs{rs_raw}" if rs_raw and rs_raw != "-1" and rs_raw != "-" else None
        pheno_raw = record[i_pheno].strip()
        phenotype_list = pheno_raw if pheno_raw and pheno_raw not in {"-", "not provided"} else None
        review_status = record[i_rev].strip()

        rows.append(
            {
                "variation_id": int(record[i_vid]),
                "rs_id": rs_id,
                "uniprot_accession": acc,
                "protein_pos": pos,
                "ref_aa": ref_aa,
                "alt_aa": alt_aa,
                "clinical_label": label,
                "clinical_significance_raw": record[i_sig].strip(),
                "review_stars": map_review_stars(review_status),
                "review_status": review_status,
                "phenotype_list": phenotype_list,
                "refseq_transcript": transcript,
                "hgvs_p": hgvs_p,
                "mapping_source": mapping_source,
            }
        )

    if not rows:
        raise RuntimeError("ClinVar parse produced zero GRCh38 missense variants.")

    # 4. Deduplicate on VariationID so duplicate transcript lines do not fan out.
    return (
        pl.DataFrame(rows, schema=RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
        .sort(by=["variation_id", "review_stars"], descending=[False, True])
        .unique(subset=["variation_id"], keep="first", maintain_order=True)
    )


def _fetch_idmapping_lookups(
    client: httpx.Client,
    reviewed_accessions: set[str],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Stream ``HUMAN_9606_idmapping.dat.gz`` and build deterministic xref maps."""
    logger.info("Streaming UniProt human ID mapping from %s...", UNIPROT_IDMAPPING_URL)
    with client.stream(
        "GET",
        UNIPROT_IDMAPPING_URL,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        stream = io.BufferedReader(IterBytesIO(response.iter_bytes(chunk_size=65536)))  # type: ignore[arg-type]
        with gzip.open(stream, "rt", encoding="utf-8", errors="replace") as gz:
            return build_idmapping_lookups(gz, reviewed_accessions)


@asset(
    deps=[AssetKey("uniprot_human_reviewed_raw")],
    group_name="ingest",
    compute_kind="python",
)
def clinvar_variants_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """ClinVar GRCh38 human missense variants -> Bronze Iceberg.

    Produces: Iceberg table of GRCh38 missense SNVs mapped to UniProt accessions.
    Depends on: ``bronze.uniprot`` reviewed accession set and NCBI ClinVar FTP dump.
    Lands at: ``bronze.clinvar`` in R2 Data Catalog.
    """
    # 1. Load canonical reviewed human accessions from Bronze UniProt.
    uniprot_df = iceberg.read_table("uniprot")
    reviewed_accessions = set(uniprot_df["primary_accession"].drop_nulls().to_list())
    context.log.info(
        "Loaded %d reviewed UniProt accessions for ID mapping", len(reviewed_accessions)
    )

    # 2. Stream UniProt ID mapping and ClinVar variant_summary.txt.gz sequentially.
    with httpx.Client(timeout=300.0, follow_redirects=True) as client:
        refseq_map, gene_map, hgnc_map = _fetch_idmapping_lookups(client, reviewed_accessions)
        context.log.info(
            "Built xref maps: RefSeq_NT=%d  GeneID=%d  HGNC=%d",
            len(refseq_map),
            len(gene_map),
            len(hgnc_map),
        )
        logger.info("Streaming ClinVar variant_summary from %s...", CLINVAR_URL)
        with client.stream(
            "GET",
            CLINVAR_URL,
            headers={"Accept-Encoding": "identity"},
        ) as response:
            response.raise_for_status()
            release_tag = response.headers.get("last-modified") or "latest"
            stream = io.BufferedReader(IterBytesIO(response.iter_bytes(chunk_size=65536)))  # type: ignore[arg-type]
            with gzip.open(stream, "rt", encoding="utf-8", errors="replace") as gz:
                df = parse_clinvar_lines(gz, refseq_map, gene_map, hgnc_map)

    # 3. Commit snapshot to Bronze Iceberg.
    snapshot_id = iceberg.write_table(df, "clinvar", release=release_tag)
    n_path = df.filter(pl.col("clinical_label") == "pathogenic").height
    n_ben = df.filter(pl.col("clinical_label") == "benign").height
    context.log.info(
        "Wrote %d ClinVar missense variants (pathogenic=%d, benign=%d) to %s.clinvar (snapshot %d)",
        df.height,
        n_path,
        n_ben,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "num_pathogenic": MetadataValue.int(n_path),
            "num_benign": MetadataValue.int(n_ben),
            "clinvar_release": MetadataValue.text(release_tag),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.clinvar"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
