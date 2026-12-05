"""Human Protein Atlas ingest -> Bronze Parquet in R2.

Downloads proteinatlas.tsv (the all-in-one bulk export from HPA) and parks the
manifest-defined columns in R2. HPA includes a direct ``Uniprot`` column, so no
ID mapping step is required -- this is the simplest ingest in Part 2.
"""

import io
import zipfile
from typing import Any

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

# HPA releases annually. Pin to the current release; bump when HPA ships v25.
HPA_VERSION = "v24"
HPA_URL = "https://www.proteinatlas.org/download/proteinatlas.tsv.zip"
HPA_TISSUE_URL = "https://www.proteinatlas.org/download/tsv/rna_tissue_consensus.tsv.zip"
R2_KEY = f"hpa/{HPA_VERSION}/hpa_proteome.parquet"

# Columns from the HPA v24 file. Note: "Tissue expression" was removed in v24;
# rna_tissue_specificity now carries the equivalent category information.
_HPA_COLUMNS = [
    "Gene",
    "Uniprot",
    "Protein class",
    "RNA tissue specificity",
    "RNA tissue distribution",
    "Subcellular location",
    "Disease involvement",
]

_COLUMN_RENAME: dict[str, str] = {
    "Gene": "gene_symbol",
    "Uniprot": "uniprot_accession",
    "Protein class": "protein_class",
    "RNA tissue specificity": "rna_tissue_specificity",
    "RNA tissue distribution": "rna_tissue_distribution",
    "Subcellular location": "subcellular_location",
    "Disease involvement": "disease_involvement",
}

RAW_SCHEMA: dict[str, pl.DataType] = {
    "gene_symbol": pl.String(),
    "uniprot_accession": pl.String(),
    "protein_class": pl.String(),
    "rna_tissue_specificity": pl.String(),
    "rna_tissue_distribution": pl.String(),
    "subcellular_location": pl.String(),
    "disease_involvement": pl.String(),
}

_TISSUE_COLUMNS = ["Gene", "Gene name", "Tissue", "nTPM"]

_TISSUE_RENAME: dict[str, str] = {
    "Gene": "ensembl_gene_id",
    "Gene name": "gene_symbol",
    "Tissue": "tissue_name",
    "nTPM": "ntpm",
}

TISSUE_RAW_SCHEMA: dict[str, pl.DataType] = {
    "ensembl_gene_id": pl.String(),
    "gene_symbol": pl.String(),
    "tissue_name": pl.String(),
    "ntpm": pl.Float64(),
}


def parse_hpa_tsv(content: bytes) -> pl.DataFrame:
    """Parse HPA TSV bytes into a typed Bronze DataFrame.

    Selects manifest columns, renames to snake_case, splits comma-separated
    UniProt accessions into individual rows, and deduplicates on
    ``uniprot_accession`` keeping the first row.

    Pure and side-effect free; tested independently of network I/O.
    """
    # 1. Read explicit columns as strings and split comma-delimited UniProt accessions.
    df = (
        pl.read_csv(
            io.BytesIO(content),
            separator="\t",
            columns=_HPA_COLUMNS,
            null_values=["", "NA"],
            infer_schema_length=0,
        )
        .rename(_COLUMN_RENAME)
        .with_columns(pl.col("uniprot_accession").str.split(","))
        .explode("uniprot_accession", empty_as_null=True)
        .with_columns(pl.col("uniprot_accession").str.strip_chars())
        .filter(pl.col("uniprot_accession").is_null() | (pl.col("uniprot_accession") != ""))
        .unique(subset=["uniprot_accession"], keep="first", maintain_order=True)  # pyright: ignore[reportUnknownMemberType]
        .cast(RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
    )
    return df


@asset(group_name="ingest", compute_kind="python")
def hpa_proteome_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Human Protein Atlas proteome summary -> Bronze Iceberg.

    Produces: Iceberg table with tissue expression, subcellular location, protein class,
              and disease involvement for ~20k proteins.
    Depends on: proteinatlas.tsv bulk download and the Iceberg resource.
    Lands at: ``bronze.hpa`` in R2 Data Catalog (``atlas-bronze-iceberg``).
    """
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        logger.info("Downloading HPA proteome from %s...", HPA_URL)
        response = client.get(HPA_URL)
        response.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        tsv_names = [n for n in zf.namelist() if n.endswith(".tsv")]
        if not tsv_names:
            raise RuntimeError(f"No .tsv file found inside HPA zip. Contents: {zf.namelist()}")
        with zf.open(tsv_names[0]) as tsv:
            content = tsv.read()

    df = parse_hpa_tsv(content)
    # 1. Commit the HPA proteome summary snapshot to Bronze Iceberg.
    snapshot_id = iceberg.write_table(df, "hpa", release=HPA_VERSION)

    context.log.info(
        "Wrote %d HPA records to %s.hpa (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "hpa_version": MetadataValue.text(HPA_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.hpa"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )


def parse_hpa_tissue_consensus_tsv(content: bytes) -> pl.DataFrame:
    """Parse HPA rna_tissue_consensus.tsv bytes into a typed Bronze DataFrame.

    Pure and side-effect free; tested independently of network I/O.
    """
    # 1. Read explicit columns as strings, rename, drop missing keys, and cast nTPM.
    df = (
        pl.read_csv(
            io.BytesIO(content),
            separator="\t",
            columns=_TISSUE_COLUMNS,
            null_values=["", "NA"],
            infer_schema_length=0,
        )
        .rename(_TISSUE_RENAME)
        .filter(pl.col("ensembl_gene_id").is_not_null() & pl.col("tissue_name").is_not_null())
        .unique(subset=["ensembl_gene_id", "tissue_name"], keep="first", maintain_order=True)  # pyright: ignore[reportUnknownMemberType]
        .cast(TISSUE_RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
    )
    return df


@asset(group_name="ingest", compute_kind="python")
def hpa_tissue_consensus_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Human Protein Atlas consensus RNA tissue expression -> Bronze Iceberg.

    Produces: ~1M-row Iceberg table of (ensembl_gene_id, tissue_name, ntpm).
    Depends on: rna_tissue_consensus.tsv bulk download and the Iceberg resource.
    Lands at: ``bronze.hpa_tissue_consensus`` in R2 Data Catalog.
    """
    # 1. Download and extract rna_tissue_consensus.tsv from the HPA zip archive.
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        logger.info("Downloading HPA tissue consensus from %s...", HPA_TISSUE_URL)
        response = client.get(HPA_TISSUE_URL)
        response.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        tsv_names = [n for n in zf.namelist() if n.endswith(".tsv")]
        if not tsv_names:
            raise RuntimeError(
                f"No .tsv file found inside HPA tissue zip. Contents: {zf.namelist()}"
            )
        with zf.open(tsv_names[0]) as tsv:
            content = tsv.read()

    # 2. Parse and commit the quantitative organ expression snapshot to Bronze Iceberg.
    df = parse_hpa_tissue_consensus_tsv(content)
    snapshot_id = iceberg.write_table(df, "hpa_tissue_consensus", release=HPA_VERSION)
    context.log.info(
        "Wrote %d HPA tissue consensus rows to %s.hpa_tissue_consensus (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "hpa_version": MetadataValue.text(HPA_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.hpa_tissue_consensus"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
