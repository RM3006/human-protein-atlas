"""Export Gold serving marts from MotherDuck to Cloudflare R2 as sorted Parquet.

The public Streamlit app reads these pre-sorted Parquet files into an
in-process DuckDB instance capped at 400 MB RAM, keeping public serving at
zero MotherDuck compute hours per month.
"""

import hashlib
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
from dagster import AssetExecutionContext, AssetKey, MaterializeResult, MetadataValue, asset

from atlas.resources.r2 import R2Resource

SERVING_PREFIX = "v2"

# (table_name, SELECT projection, ORDER BY expression) for compact sorted Parquet pruning.
SERVING_TABLE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("dim_protein", "*", "uniprot_accession"),
    ("dim_disease", "*", "efo_id"),
    ("dim_drug", "*", "chembl_id"),
    ("fact_protein_tissue", "*", "uniprot_accession, tissue_rank"),
    ("fact_interaction", "*", "uniprot_a, uniprot_b"),
    ("fact_protein_disease", "*", "uniprot_accession, overall_score DESC"),
    ("fact_protein_disease_evidence", "*", "uniprot_accession, efo_id"),
    ("fact_protein_aa_composition", "*", "uniprot_accession, amino_acid_code"),
    ("fact_drug_target_disease", "*", "uniprot_accession, chembl_id, efo_id"),
    ("fact_bioactivity", "*", "uniprot_accession, median_pchembl DESC"),
    ("fact_target_safety", "*", "uniprot_accession, safety_event"),
    ("fact_pathway_membership", "*", "uniprot_accession, reactome_id"),
    ("mart_target_prioritization", "*", "efo_id, overall_score DESC, uniprot_accession"),
    ("mart_atlas_points", "*", "uniprot_accession"),
    # 1. Omit the 1280-dim float vector from UI serving Parquet to stay compact (~19 MB total).
    ("fact_embedding", "uniprot_accession, umap_x, umap_y, was_truncated", "uniprot_accession"),
    ("fact_protein_neighbor", "*", "uniprot_accession, rank"),
    ("fact_variant", "*", "uniprot_accession, protein_pos"),
    ("mart_variant_benchmark", "*", "benchmark_scope, roc_auc DESC"),
    ("mart_variant_benchmark_curves", "*", "benchmark_scope, point_idx"),
    ("mart_druggability_transfer", "*", "max_overall_score DESC, esm2_similarity DESC"),
    ("mart_release_diff", "*", "diff_type, release_to DESC, ABS(score_delta) DESC"),
    ("mart_llm_eval_summary", "*", "uniprot_accession"),
    ("seed_amino_acids", "*", "amino_acid_code"),
)


def build_export_manifest(
    table_stats: list[dict[str, Any]],
    *,
    built_at: datetime | None = None,
) -> dict[str, Any]:
    """Assemble ``v2/manifest.json`` metadata for exported serving Parquet files."""
    timestamp = built_at or datetime.now(UTC)
    return {
        "version": SERVING_PREFIX,
        "built_at": timestamp.isoformat(),
        "tables": {entry["table"]: entry for entry in table_stats},
        "total_bytes": sum(int(entry["bytes"]) for entry in table_stats),
    }


def export_table_to_parquet(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
    order_by: str,
    output_path: Path,
    *,
    columns_sql: str = "*",
    where_sql: str | None = None,
) -> dict[str, Any]:
    """Export one sorted table from DuckDB to ZSTD Parquet and compute its SHA-256."""
    where_clause = f" WHERE {where_sql}" if where_sql else ""
    # 1. Write a sorted ZSTD-compressed Parquet file using DuckDB COPY.
    conn.execute(
        f"COPY (SELECT {columns_sql} FROM {table_name}{where_clause} ORDER BY {order_by}) "
        f"TO '{output_path.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    row_count_result = conn.execute(f"SELECT COUNT(*) FROM {table_name}{where_clause}").fetchone()
    row_count = int(row_count_result[0]) if row_count_result is not None else 0
    payload = output_path.read_bytes()
    return {
        "table": table_name,
        "key": f"{SERVING_PREFIX}/{table_name}.parquet",
        "rows": row_count,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


@asset(
    deps=[
        AssetKey("dim_protein"),
        AssetKey("dim_disease"),
        AssetKey("dim_drug"),
        AssetKey("fact_protein_tissue"),
        AssetKey("fact_interaction"),
        AssetKey("fact_protein_disease"),
        AssetKey("fact_protein_disease_evidence"),
        AssetKey("fact_protein_aa_composition"),
        AssetKey("fact_drug_target_disease"),
        AssetKey("fact_bioactivity"),
        AssetKey("fact_target_safety"),
        AssetKey("fact_pathway_membership"),
        AssetKey("mart_target_prioritization"),
        AssetKey("mart_atlas_points"),
        AssetKey("protein_embeddings"),
        AssetKey("protein_neighbors"),
        AssetKey("fact_variant"),
        AssetKey("mart_variant_benchmark"),
        AssetKey("mart_variant_benchmark_curves"),
        AssetKey("mart_druggability_transfer"),
        AssetKey("mart_release_diff"),
        AssetKey("mart_llm_eval_summary"),
        AssetKey("seed_amino_acids"),
    ],
    group_name="serving",
    compute_kind="duckdb",
)
def export_serving_marts(
    context: AssetExecutionContext, r2_serving: R2Resource
) -> MaterializeResult[Any]:
    """Export MotherDuck Gold tables and ML outputs to ``r2://atlas-serving/v2/``.

    Produces: sorted ZSTD Parquet snapshots plus ``v2/manifest.json``.
    Depends on: all Gold dbt marts, ``protein_embeddings``, and ``protein_neighbors``.
    Lands at: R2 bucket ``atlas-serving`` under prefix ``v2/``.
    """
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    table_stats: list[dict[str, Any]] = []

    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            # 1. Export each serving table sorted by its primary lookup key.
            for table_name, columns_sql, order_by in SERVING_TABLE_SPECS:
                local_path = tmp_root / f"{table_name}.parquet"
                stats = export_table_to_parquet(
                    conn, table_name, order_by, local_path, columns_sql=columns_sql
                )
                r2_serving.write_bytes(
                    local_path.read_bytes(),
                    stats["key"],
                    content_type="application/octet-stream",
                )
                table_stats.append(stats)
                context.log.info(
                    "Exported %s (%d rows, %.2f MB) to r2://%s/%s",
                    table_name,
                    stats["rows"],
                    stats["bytes"] / (1024 * 1024),
                    r2_serving.bucket,
                    stats["key"],
                )
    finally:
        conn.close()

    # 2. Publish the serving manifest recording row counts, sizes, and SHA-256 digests.
    manifest = build_export_manifest(table_stats)
    manifest_key = f"{SERVING_PREFIX}/manifest.json"
    r2_serving.write_json(manifest, manifest_key)

    total_mb = manifest["total_bytes"] / (1024 * 1024)
    return MaterializeResult(
        metadata={
            "num_tables": MetadataValue.int(len(table_stats)),
            "total_mb": MetadataValue.float(round(total_mb, 2)),
            "manifest_key": MetadataValue.text(manifest_key),
        }
    )
