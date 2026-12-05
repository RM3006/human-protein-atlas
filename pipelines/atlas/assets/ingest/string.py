"""STRING-DB interactions -> Bronze Parquet in R2.

Downloads the human protein-protein interaction network (v12.0), maps the native
ENSP IDs to UniProt accessions via the aliases file (the #1 gotcha in this
project per ROADMAP.md Part 2 risks), filters to combined_score >= 700, and
lands (uniprot_a, uniprot_b, combined_score) triplets in R2.

`resolve_string_ids` is a pure function tested independently before integration.
The links file (~190 MB compressed, ~1.6 GB uncompressed) is streamed line-by-line
so it is never fully decompressed in memory.
"""

import gzip
import io
from typing import Any

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.http import IterBytesIO
from atlas.resources.iceberg import IcebergResource

STRING_VERSION = "12.0"
_SPECIES = "9606"
_DL_BASE = "https://stringdb-downloads.org/download"
ALIASES_URL = (
    f"{_DL_BASE}/protein.aliases.v{STRING_VERSION}/"
    f"{_SPECIES}.protein.aliases.v{STRING_VERSION}.txt.gz"
)
LINKS_URL = (
    f"{_DL_BASE}/protein.links.v{STRING_VERSION}/{_SPECIES}.protein.links.v{STRING_VERSION}.txt.gz"
)
PHYSICAL_LINKS_URL = (
    f"{_DL_BASE}/protein.physical.links.v{STRING_VERSION}/"
    f"{_SPECIES}.protein.physical.links.v{STRING_VERSION}.txt.gz"
)
SCORE_THRESHOLD = 700
R2_KEY = f"string/v{STRING_VERSION}/string_interactions.parquet"

RAW_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_a": pl.String(),
    "uniprot_b": pl.String(),
    "combined_score": pl.Int32(),
    "physical_score": pl.Int32(),
    "is_physical_interaction": pl.Boolean(),
}


def _pick_canonical_accession(candidates: list[tuple[str, str]]) -> str | None:
    """Pick the single canonical UniProt accession from one ENSP's alias rows.

    The STRING aliases file lists MULTIPLE accessions per ENSP under the same
    source tags — a mix of the canonical Swiss-Prot accession, secondary/demerged
    accessions, TrEMBL accessions, and bare gene symbols — so "first seen" is
    unreliable (it picked the right answer only ~11% of the time, validated
    against the authoritative UniProt-derived `dim_protein.string_protein_id`).

    Resolution order, each validated against ground truth (~18.8k ENSP IDs):
    1. ``Ensembl_HGNC_uniprot_ids`` — HGNC lists only the canonical accession
       per gene, so this is the strongest signal. When several such rows exist
       (paralogs sharing one transcript), prefer one that also appears in the
       Ensembl_UniProt / UniProt_AC intersection (tier 2's signal).
    2. The intersection of ``Ensembl_UniProt`` and ``UniProt_AC`` aliases, when
       it narrows to exactly one candidate — both tags agreeing is strong
       corroboration.
    3. The first ``UniProt_AC`` alias — narrower than Ensembl_UniProt alone.
       (Note: any non-singleton intersection is necessarily a subset of this
       list, so it's covered here too — no separate intersection fallback needed.)
    4. The first ``Ensembl_UniProt`` alias — last resort, used only when no
       ``UniProt_AC`` alias exists at all.

    Combined accuracy against ground truth: 99.78% (vs. 10.95% for "first
    Ensembl_UniProt seen").
    """
    hgnc = [a for a, s in candidates if s == "Ensembl_HGNC_uniprot_ids"]
    ensembl_uniprot = [a for a, s in candidates if s == "Ensembl_UniProt"]
    uniprot_ac = [a for a, s in candidates if s == "UniProt_AC"]
    ac_set = set(uniprot_ac)
    intersection = [a for a in ensembl_uniprot if a in ac_set]

    if hgnc:
        for accession in hgnc:
            if accession in intersection:
                return accession
        return hgnc[0]
    if len(intersection) == 1:
        return intersection[0]
    if uniprot_ac:
        return uniprot_ac[0]
    if ensembl_uniprot:
        return ensembl_uniprot[0]
    return None


def resolve_string_ids(alias_rows: list[tuple[str, str, str]]) -> dict[str, str]:
    """Map STRING ENSP IDs to UniProt accessions.

    Groups alias rows by ENSP ID and picks one canonical accession per ENSP
    via `_pick_canonical_accession` — see that function for the disambiguation
    strategy and why naive "first Ensembl_UniProt seen" fails.

    Args:
        alias_rows: list of (string_protein_id, alias, source) tuples from the
            STRING aliases file.

    Returns:
        dict mapping ENSP ID (e.g. ``9606.ENSP00000250971``) to UniProt
        accession (e.g. ``P01308``).
    """
    RELEVANT_SOURCES = {"Ensembl_UniProt", "UniProt_AC", "Ensembl_HGNC_uniprot_ids"}
    candidates_by_ensp: dict[str, list[tuple[str, str]]] = {}
    for ensp, alias, source in alias_rows:
        if source in RELEVANT_SOURCES:
            candidates_by_ensp.setdefault(ensp, []).append((alias, source))

    mapping: dict[str, str] = {}
    for ensp, candidates in candidates_by_ensp.items():
        accession = _pick_canonical_accession(candidates)
        if accession is not None:
            mapping[ensp] = accession
    return mapping


def fetch_aliases(client: httpx.Client) -> dict[str, str]:
    """Download the STRING aliases file and return the ENSP -> UniProt mapping."""
    response = client.get(
        ALIASES_URL, follow_redirects=True, headers={"Accept-Encoding": "identity"}
    )
    response.raise_for_status()
    rows: list[tuple[str, str, str]] = []
    with gzip.open(io.BytesIO(response.content)) as gz:
        next(gz)  # skip header: "#string_protein_id\talias\tsource"
        for line in gz:
            parts = line.decode().rstrip("\n").split("\t")
            if len(parts) >= 3:
                rows.append((parts[0], parts[1], parts[2]))
    return resolve_string_ids(rows)


def stream_physical_scores(
    client: httpx.Client, id_map: dict[str, str]
) -> dict[tuple[str, str], int]:
    """Stream STRING physical links into a canonical unordered UniProt pair score map."""
    # 1. Stream physical interactions and keep max physical score per canonical pair.
    scores: dict[tuple[str, str], int] = {}
    with client.stream(
        "GET",
        PHYSICAL_LINKS_URL,
        follow_redirects=True,
        timeout=300.0,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        raw = IterBytesIO(response.iter_bytes(chunk_size=65536))
        with gzip.open(io.BufferedReader(raw)) as gz:  # pyright: ignore[reportArgumentType]
            next(gz)
            for line in gz:
                parts = line.decode().split()
                if len(parts) < 3:
                    continue
                score = int(parts[2])
                if score < SCORE_THRESHOLD:
                    continue
                ua = id_map.get(parts[0])
                ub = id_map.get(parts[1])
                if ua and ub:
                    pair = (ua, ub) if ua <= ub else (ub, ua)
                    prev = scores.get(pair)
                    if prev is None or score > prev:
                        scores[pair] = score
    return scores


def stream_interactions(
    client: httpx.Client,
    id_map: dict[str, str],
    physical_scores: dict[tuple[str, str], int] | None = None,
) -> pl.DataFrame:
    """Stream the STRING links file and return resolved, filtered interactions.

    Resolves both ENSP endpoints to UniProt accessions via ``id_map``. Rows
    where either endpoint has no mapping are silently dropped (unmapped proteins
    are not in Swiss-Prot and are out of scope for the atlas).
    """
    phys_lookup = physical_scores or {}
    rows: list[tuple[str, str, int, int | None, bool]] = []
    unmapped = 0
    # 1. Stream functional STRING links and enrich matching edges with physical scores.
    with client.stream(
        "GET",
        LINKS_URL,
        follow_redirects=True,
        timeout=300.0,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        raw = IterBytesIO(response.iter_bytes(chunk_size=65536))
        with gzip.open(io.BufferedReader(raw)) as gz:  # pyright: ignore[reportArgumentType]
            next(gz)
            for line in gz:
                parts = line.decode().split()
                if len(parts) < 3:
                    continue
                score = int(parts[2])
                if score < SCORE_THRESHOLD:
                    continue
                ua = id_map.get(parts[0])
                ub = id_map.get(parts[1])
                if ua and ub:
                    pair = (ua, ub) if ua <= ub else (ub, ua)
                    phys_score = phys_lookup.get(pair)
                    is_physical = phys_score is not None and phys_score >= SCORE_THRESHOLD
                    rows.append((ua, ub, score, phys_score, is_physical))
                else:
                    unmapped += 1

    if unmapped:
        logger.warning("STRING: %d high-confidence edges had no UniProt mapping", unmapped)

    return pl.DataFrame(
        {
            "uniprot_a": [r[0] for r in rows],
            "uniprot_b": [r[1] for r in rows],
            "combined_score": [r[2] for r in rows],
            "physical_score": [r[3] for r in rows],
            "is_physical_interaction": [r[4] for r in rows],
        },
        schema=RAW_SCHEMA,
    )


@asset(group_name="ingest", compute_kind="python")
def string_interactions_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Human protein-protein interactions from STRING-DB, resolved to UniProt.

    Produces: Iceberg table of (uniprot_a, uniprot_b, combined_score, physical_score,
              is_physical_interaction) rows with combined_score >= 700.
    Depends on: STRING-DB bulk download files v12.0 and the Iceberg resource.
    Lands at: ``bronze.string`` in R2 Data Catalog (``atlas-bronze-iceberg``).
    """
    with httpx.Client(timeout=120.0) as client:
        logger.info("Fetching STRING aliases (%s)...", ALIASES_URL)
        id_map = fetch_aliases(client)
        context.log.info("STRING aliases loaded: %d ENSP -> UniProt mappings", len(id_map))

        logger.info("Streaming STRING physical interactions (%s)...", PHYSICAL_LINKS_URL)
        physical_scores = stream_physical_scores(client, id_map)
        context.log.info(
            "STRING physical pairs loaded (score >= %d): %d",
            SCORE_THRESHOLD,
            len(physical_scores),
        )

        logger.info("Streaming STRING interactions (%s)...", LINKS_URL)
        df = stream_interactions(client, id_map, physical_scores=physical_scores)

    # 1. Commit the resolved STRING interactions snapshot to Bronze Iceberg.
    snapshot_id = iceberg.write_table(df, "string", release=STRING_VERSION)
    context.log.info(
        "Wrote %d interactions to %s.string (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "string_version": MetadataValue.text(STRING_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.string"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
