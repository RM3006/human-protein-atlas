"""gnomAD v4 gene constraint ingest -> Bronze Iceberg.

Downloads the gnomAD v4.1 constraint metrics TSV, filters to Ensembl gene rows
(``ENSG*``), picks one canonical/MANE-Select transcript per Ensembl gene, and
lands ``(ensembl_gene_id, gene_symbol, loeuf_score, pli_score, mis_z_score)``
into ``bronze.gnomad``.
"""

import io
from typing import Any

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

GNOMAD_VERSION = "4.1"
GNOMAD_URL = (
    "https://storage.googleapis.com/gcp-public-data--gnomad/"
    "release/4.1/constraint/gnomad.v4.1.constraint_metrics.tsv"
)

_GNOMAD_COLUMNS = [
    "gene",
    "gene_id",
    "transcript",
    "canonical",
    "mane_select",
    "lof.oe_ci.upper",
    "lof.pLI",
    "mis.z_score",
]

RAW_SCHEMA: dict[str, pl.DataType] = {
    "ensembl_gene_id": pl.String(),
    "gene_symbol": pl.String(),
    "transcript_id": pl.String(),
    "is_canonical": pl.Boolean(),
    "is_mane_select": pl.Boolean(),
    "loeuf_score": pl.Float64(),
    "pli_score": pl.Float64(),
    "mis_z_score": pl.Float64(),
}


def parse_gnomad_constraint_tsv(content: bytes) -> pl.DataFrame:
    """Parse gnomAD v4.1 constraint TSV bytes into one canonical row per Ensembl gene."""
    # 1. Read raw columns as strings so scientific notation and 'NA' parse cleanly.
    raw = pl.read_csv(
        io.BytesIO(content),
        separator="\t",
        columns=_GNOMAD_COLUMNS,
        null_values=["", "NA", "NaN"],
        infer_schema_length=0,
    )

    # 2. Restrict to Ensembl gene records (excluding RefSeq-only duplicate rows).
    ensg = raw.filter(pl.col("gene_id").str.starts_with("ENSG"))
    if ensg.is_empty():
        raise RuntimeError("gnomAD constraint TSV contained zero ENSG* rows.")

    # 3. Cast flags and numeric constraint scores, preferring MANE Select then canonical.
    typed = ensg.select(
        pl.col("gene_id").alias("ensembl_gene_id"),
        pl.col("gene").alias("gene_symbol"),
        pl.col("transcript").alias("transcript_id"),
        (pl.col("canonical") == "true").fill_null(False).alias("is_canonical"),
        (pl.col("mane_select") == "true").fill_null(False).alias("is_mane_select"),
        pl.col("lof.oe_ci.upper").cast(pl.Float64).alias("loeuf_score"),
        pl.col("lof.pLI").cast(pl.Float64).alias("pli_score"),
        pl.col("mis.z_score").cast(pl.Float64).alias("mis_z_score"),
    )
    return (
        typed.sort(
            by=["ensembl_gene_id", "is_mane_select", "is_canonical", "transcript_id"],
            descending=[False, True, True, False],
        )
        .unique(subset=["ensembl_gene_id"], keep="first", maintain_order=True)
        .cast(RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
    )


@asset(group_name="ingest", compute_kind="python")
def gnomad_constraint_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """gnomAD v4.1 human gene constraint metrics -> Bronze Iceberg.

    Produces: Iceberg table of LOEUF, pLI, and missense Z-score per Ensembl gene.
    Depends on: gnomAD v4.1 constraint TSV and the Iceberg resource.
    Lands at: ``bronze.gnomad`` in R2 Data Catalog.
    """
    # 1. Download the gnomAD v4.1 constraint TSV file.
    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        logger.info("Downloading gnomAD v%s constraint metrics...", GNOMAD_VERSION)
        response = client.get(GNOMAD_URL)
        response.raise_for_status()

    # 2. Parse, deduplicate to one transcript per Ensembl gene, and write to Iceberg.
    df = parse_gnomad_constraint_tsv(response.content)
    snapshot_id = iceberg.write_table(df, "gnomad", release=GNOMAD_VERSION)
    context.log.info(
        "Wrote %d gnomAD gene rows to %s.gnomad (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "gnomad_version": MetadataValue.text(GNOMAD_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.gnomad"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
