"""Reactome pathway membership ingest -> Bronze Iceberg.

Downloads ``UniProt2Reactome_All_Levels.txt``, filters to human
(``Homo sapiens``), deduplicates ``(uniprot_accession, reactome_id)`` pairs,
and writes ``bronze.reactome``.
"""

import io
from datetime import UTC, datetime
from typing import Any

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

REACTOME_URL = "https://reactome.org/download/current/UniProt2Reactome_All_Levels.txt"
_COLUMNS = [
    "uniprot_accession",
    "reactome_id",
    "reactome_url",
    "pathway_name",
    "evidence_code",
    "species",
]

RAW_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_accession": pl.String(),
    "reactome_id": pl.String(),
    "pathway_name": pl.String(),
    "evidence_code": pl.String(),
}


def parse_reactome_tsv(content: bytes) -> pl.DataFrame:
    """Parse Reactome UniProt2Reactome_All_Levels.txt bytes for human pathways."""
    # 1. Read the 6-column headerless Reactome mapping file.
    raw = pl.read_csv(
        io.BytesIO(content),
        separator="\t",
        has_header=False,
        new_columns=_COLUMNS,
        null_values=["", "NA"],
        infer_schema_length=0,
    )

    # 2. Filter to Homo sapiens rows and deduplicate across evidence codes.
    human = raw.filter(
        (pl.col("species") == "Homo sapiens")
        & pl.col("uniprot_accession").is_not_null()
        & pl.col("reactome_id").is_not_null()
        & pl.col("pathway_name").is_not_null()
    )
    if human.is_empty():
        raise RuntimeError("Reactome mapping contained zero Homo sapiens rows.")

    return (
        human.select(["uniprot_accession", "reactome_id", "pathway_name", "evidence_code"])
        .unique(subset=["uniprot_accession", "reactome_id"], keep="first", maintain_order=True)
        .cast(RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
    )


@asset(group_name="ingest", compute_kind="python")
def reactome_pathways_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Human Reactome pathway memberships -> Bronze Iceberg.

    Produces: Iceberg table of (uniprot_accession, reactome_id, pathway_name).
    Depends on: Reactome ``UniProt2Reactome_All_Levels.txt`` and Iceberg.
    Lands at: ``bronze.reactome`` in R2 Data Catalog.
    """
    # 1. Fetch the Reactome mapping file and resolve release tag from headers or date.
    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        logger.info("Downloading Reactome UniProt mappings from %s...", REACTOME_URL)
        response = client.get(REACTOME_URL)
        response.raise_for_status()
        release_tag = response.headers.get("last-modified") or datetime.now(UTC).strftime("%Y_%m")

    # 2. Parse human rows and commit the Bronze Iceberg snapshot.
    df = parse_reactome_tsv(response.content)
    snapshot_id = iceberg.write_table(df, "reactome", release=release_tag)
    context.log.info(
        "Wrote %d Reactome pathway rows to %s.reactome (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "reactome_release": MetadataValue.text(release_tag),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.reactome"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
