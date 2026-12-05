"""Option A Bronze Iceberg to MotherDuck sync bridge.

MotherDuck's cloud engine cannot currently resolve Basin Catalog Iceberg REST
attaches directly, so local DuckDB 1.5.2 attaches R2 Data Catalog, stages the
Iceberg table to a local ZSTD Parquet file, and loads it into MotherDuck
``bronze.<table>`` via ``read_parquet()``.
"""

import os
import tempfile
from pathlib import Path
from typing import Any

import duckdb
from dagster import (
    AssetExecutionContext,
    AssetKey,
    AssetsDefinition,
    MaterializeResult,
    MetadataValue,
    asset,
)

from atlas.resources.iceberg import IcebergResource

BRONZE_SYNC_SPECS: tuple[tuple[str, str], ...] = (
    ("uniprot", "uniprot_human_reviewed_raw"),
    ("string", "string_interactions_raw"),
    ("hpa", "hpa_proteome_raw"),
    ("hpa_tissue_consensus", "hpa_tissue_consensus_raw"),
    ("gnomad", "gnomad_constraint_raw"),
    ("reactome", "reactome_pathways_raw"),
    ("clinvar", "clinvar_variants_raw"),
    ("chembl_targets", "chembl_targets_raw"),
    ("chembl_bioactivity", "chembl_bioactivity_raw"),
    ("ot_targets", "ot_targets_raw"),
    ("ot_diseases", "ot_diseases_raw"),
    ("ot_associations", "ot_associations_raw"),
    ("ot_associations_datasource", "ot_associations_datasource_raw"),
    ("ot_drugs", "ot_drugs_raw"),
    ("ot_drug_molecules", "ot_drug_molecules_raw"),
    ("ot_drug_moa", "ot_drug_moa_raw"),
    ("ot_associations_history", "ot_associations_history_raw"),
    ("ot_drug_phase_history", "ot_drug_phase_history_raw"),
)


def build_iceberg_export_statements(
    *,
    catalog_uri: str,
    warehouse: str,
    iceberg_token: str,
    table_name: str,
    output_parquet: Path,
    namespace: str = "bronze",
) -> list[str]:
    """Build local DuckDB SQL statements copying one Iceberg table to local Parquet."""
    # 1. Escape single quotes inside SQL string literals for DuckDB SECRET/ATTACH/COPY.
    escaped_token = iceberg_token.replace("'", "''")
    escaped_uri = catalog_uri.replace("'", "''")
    escaped_warehouse = warehouse.replace("'", "''")
    escaped_path = output_parquet.as_posix().replace("'", "''")

    # 2. Return ordered Iceberg setup, attach, and ZSTD Parquet COPY statements.
    return [
        "INSTALL iceberg; LOAD iceberg;",
        "INSTALL httpfs; LOAD httpfs;",
        (f"CREATE OR REPLACE SECRET r2_bronze_iceberg (TYPE ICEBERG, TOKEN '{escaped_token}');"),
        (f"ATTACH '{escaped_warehouse}' AS r2_bronze (TYPE ICEBERG, ENDPOINT '{escaped_uri}');"),
        (
            f"COPY (SELECT * FROM r2_bronze.{namespace}.{table_name}) "
            f"TO '{escaped_path}' (FORMAT PARQUET, COMPRESSION ZSTD);"
        ),
    ]


def build_motherduck_load_statements(
    *,
    table_name: str,
    input_parquet: Path,
    namespace: str = "bronze",
    drop_existing_view: bool = False,
) -> list[str]:
    """Build MotherDuck SQL statements materializing ``bronze.<table>`` from Parquet."""
    escaped_path = input_parquet.as_posix().replace("'", "''")
    # 1. Drop legacy bronze views only when the relation is actually a VIEW.
    stmts = [f"CREATE SCHEMA IF NOT EXISTS {namespace};"]
    if drop_existing_view:
        stmts.append(f"DROP VIEW IF EXISTS {namespace}.{table_name};")
    stmts.append(
        f"CREATE OR REPLACE TABLE {namespace}.{table_name} AS "
        f"SELECT * FROM read_parquet('{escaped_path}');"
    )
    return stmts


def sync_iceberg_table_to_motherduck(
    iceberg: IcebergResource,
    *,
    motherduck_token: str,
    table_name: str,
) -> int:
    """Copy ``bronze.<table_name>`` from Basin Catalog into MotherDuck via local DuckDB."""
    fd, tmp_path = tempfile.mkstemp(suffix=".parquet")
    os.close(fd)
    tmp_parquet = Path(tmp_path)

    try:
        # 1. Read from Basin Catalog via local DuckDB 1.5.2 into a temporary Parquet file.
        local_stmts = build_iceberg_export_statements(
            catalog_uri=iceberg.catalog_uri,
            warehouse=iceberg.warehouse,
            iceberg_token=iceberg.token,
            table_name=table_name,
            output_parquet=tmp_parquet,
            namespace=iceberg.namespace,
        )
        local_conn = duckdb.connect(":memory:")
        try:
            for stmt in local_stmts:
                local_conn.execute(stmt)
        finally:
            local_conn.close()

        # 2. Check existing object type in MotherDuck and load the staged Parquet file.
        md_conn = duckdb.connect(f"md:atlas?motherduck_token={motherduck_token}")
        try:
            existing_type_row = md_conn.execute(
                "SELECT table_type FROM information_schema.tables "
                "WHERE table_schema = ? AND table_name = ?",
                [iceberg.namespace, table_name],
            ).fetchone()
            is_view = existing_type_row is not None and str(existing_type_row[0]) == "VIEW"
            md_stmts = build_motherduck_load_statements(
                table_name=table_name,
                input_parquet=tmp_parquet,
                namespace=iceberg.namespace,
                drop_existing_view=is_view,
            )
            for stmt in md_stmts:
                md_conn.execute(stmt)
            count_row = md_conn.execute(
                f"SELECT COUNT(*) FROM {iceberg.namespace}.{table_name}"
            ).fetchone()
            return int(count_row[0]) if count_row is not None else 0
        finally:
            md_conn.close()
    finally:
        tmp_parquet.unlink(missing_ok=True)


def _make_bronze_sync_asset(table_name: str, upstream_asset_name: str) -> AssetsDefinition:
    """Create a Dagster asset syncing one Bronze Iceberg table into MotherDuck."""

    @asset(
        key=AssetKey(["bronze", table_name]),
        deps=[AssetKey(upstream_asset_name)],
        group_name="bronze_sync",
        compute_kind="duckdb",
    )
    def _sync_asset(
        context: AssetExecutionContext, iceberg: IcebergResource
    ) -> MaterializeResult[Any]:
        """Materialize ``bronze.<table>`` from R2 Iceberg into MotherDuck via local DuckDB.

        Produces: MotherDuck ``atlas.bronze.<table>`` table.
        Depends on: upstream R2 Iceberg ingest asset and Basin Catalog.
        Lands at: MotherDuck ``atlas.bronze.<table>``.
        """
        # 1. Copy the latest Iceberg snapshot into MotherDuck using local DuckDB 1.5.2.
        md_token = os.environ["MOTHERDUCK_TOKEN"]
        row_count = sync_iceberg_table_to_motherduck(
            iceberg,
            motherduck_token=md_token,
            table_name=table_name,
        )
        snapshot = iceberg.current_snapshot(table_name)
        snapshot_id = int(snapshot["snapshot_id"]) if snapshot is not None else -1
        context.log.info(
            "Synced %s.%s to MotherDuck (%d rows, Iceberg snapshot %d)",
            iceberg.namespace,
            table_name,
            row_count,
            snapshot_id,
        )
        return MaterializeResult(
            metadata={
                "num_records": MetadataValue.int(row_count),
                "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.{table_name}"),
                "snapshot_id": MetadataValue.int(snapshot_id),
            }
        )

    return _sync_asset


bronze_sync_assets: list[AssetsDefinition] = [
    _make_bronze_sync_asset(table_name, upstream_name)
    for table_name, upstream_name in BRONZE_SYNC_SPECS
]
