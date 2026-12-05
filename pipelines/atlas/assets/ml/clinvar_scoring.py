"""Dagster asset: zero-shot ESM-2 masked-marginal scoring for ClinVar variants.

Reads coordinate-verified missense variants from ``stg_clinvar`` joined with
canonical protein sequences in ``stg_uniprot``, selects a stratified benchmark
cohort (default 28,000 variants), scores them via Modal's ``score_variants_batch``
GPU function, and persists scores to Bronze Iceberg and MotherDuck
``ml.fact_variant_esm2_score``.
"""

# 1. Omit 'from __future__ import annotations' to preserve Dagster runtime type hints.

import hashlib
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import modal
import polars as pl
from dagster import (
    AssetExecutionContext,
    AssetKey,
    Config,
    MaterializeResult,
    MetadataValue,
    asset,
)

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

MODAL_APP_NAME = "atlas-esm2"
MODAL_SCORE_FN_NAME = "score_variants_batch"
MODEL_VERSION = "esm2_t33_650M"
SCORE_BATCH_SIZE = 128

SCORE_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_accession": pl.String(),
    "protein_pos": pl.Int32(),
    "ref_aa": pl.String(),
    "alt_aa": pl.String(),
    "esm2_llr": pl.Float32(),
    "log_p_ref": pl.Float32(),
    "log_p_alt": pl.Float32(),
    "was_windowed": pl.Boolean(),
    "model_version": pl.String(),
    "computed_at": pl.Datetime(time_unit="us"),
}


class ClinVarScoringConfig(Config):
    cohort_limit: int = 28_000
    min_review_stars: int = 1
    max_per_gene_tier1: int = 250
    smoke_test_limit: int | None = None
    force: bool = False


def chunk_records(items: list[dict[str, Any]], size: int) -> list[list[dict[str, Any]]]:
    """Split variant dicts into ordered batches of at most ``size``."""
    return [items[i : i + size] for i in range(0, len(items), size)]


def _variant_hash_series(df: pl.DataFrame) -> pl.Series:
    """Compute deterministic SHA-256 hex digest per variant for unbiased ordering."""
    hashes = [
        hashlib.sha256(f"{acc}:{pos}:{ref}:{alt}".encode()).hexdigest()
        for acc, pos, ref, alt in zip(
            df["uniprot_accession"].to_list(),
            df["protein_pos"].to_list(),
            df["ref_aa"].to_list(),
            df["alt_aa"].to_list(),
            strict=True,
        )
    ]
    return pl.Series("_variant_hash", hashes, dtype=pl.String())


def select_stratified_variant_cohort(
    df: pl.DataFrame,
    *,
    limit: int = 28_000,
    min_review_stars: int = 1,
    max_per_gene_tier1: int = 250,
) -> pl.DataFrame:
    """Select a deterministic, unbiased stratified ClinVar missense cohort for ESM-2 scoring.

    Prioritizes:
    1. Balanced per-gene benchmark genes containing both pathogenic and benign
       variants (min 5 of each, capped at ``max_per_gene_tier1`` per gene via
       SHA-256 hash order across the full protein sequence).
    2. Remaining high-confidence variants ordered by ``review_stars DESC`` and
       per-variant SHA-256 hash (eliminating alphabetical accession truncation).
    """
    filtered = df.filter(pl.col("review_stars") >= min_review_stars)
    if filtered.is_empty() or limit <= 0:
        return filtered.head(0)
    if filtered.height <= limit:
        return filtered.sort(["uniprot_accession", "protein_pos", "alt_aa"])

    # 1. Attach deterministic per-variant hash keys to avoid positional or alphabetical bias.
    hashed = filtered.with_columns(_variant_hash_series(filtered))

    # 2. Identify genes with >= 5 pathogenic and >= 5 benign variants for per-gene AUROC.
    gene_counts = hashed.group_by("uniprot_accession").agg(
        (pl.col("clinical_label") == "pathogenic").sum().alias("n_path"),
        (pl.col("clinical_label") == "benign").sum().alias("n_ben"),
    )
    balanced_genes = gene_counts.filter((pl.col("n_path") >= 5) & (pl.col("n_ben") >= 5)).select(
        "uniprot_accession"
    )

    # 3. Sample uniformly across protein positions within balanced genes via hash order.
    tier1_pool = (
        hashed.join(balanced_genes, on="uniprot_accession", how="inner")
        .sort(
            ["uniprot_accession", "review_stars", "_variant_hash"],
            descending=[False, True, False],
        )
        .with_columns(
            pl.int_range(pl.len())
            .over(["uniprot_accession", "clinical_label"])
            .alias("_label_rank")
        )
        .filter(pl.col("_label_rank") < (max_per_gene_tier1 // 2))
        .drop("_label_rank")
    )

    if tier1_pool.height >= limit:
        return (
            tier1_pool.sort(
                ["review_stars", "_variant_hash"],
                descending=[True, False],
            )
            .head(limit)
            .drop("_variant_hash")
            .sort(["uniprot_accession", "protein_pos", "alt_aa"])
        )

    # 4. Fill remaining budget with highest-star variants ordered by hash across all genes.
    remaining_budget = limit - tier1_pool.height
    key_cols = ["uniprot_accession", "protein_pos", "ref_aa", "alt_aa"]
    tier2_pool = (
        hashed.join(tier1_pool.select(key_cols), on=key_cols, how="anti")
        .sort(
            ["review_stars", "_variant_hash"],
            descending=[True, False],
        )
        .head(remaining_budget)
    )

    return (
        pl.concat([tier1_pool, tier2_pool], how="vertical")
        .drop("_variant_hash")
        .sort(["uniprot_accession", "protein_pos", "alt_aa"])
    )


def build_variant_score_df(
    scored_rows: list[dict[str, Any]],
    computed_at: datetime,
) -> pl.DataFrame:
    """Assemble scored variant dicts into the canonical Polars DataFrame."""
    if not scored_rows:
        return pl.DataFrame(schema=SCORE_SCHEMA)  # pyright: ignore[reportArgumentType]
    return pl.DataFrame(
        {
            "uniprot_accession": [str(r["uniprot_accession"]) for r in scored_rows],
            "protein_pos": pl.Series([int(r["protein_pos"]) for r in scored_rows], dtype=pl.Int32),
            "ref_aa": [str(r["ref_aa"]) for r in scored_rows],
            "alt_aa": [str(r["alt_aa"]) for r in scored_rows],
            "esm2_llr": pl.Series([float(r["esm2_llr"]) for r in scored_rows], dtype=pl.Float32),
            "log_p_ref": pl.Series([float(r["log_p_ref"]) for r in scored_rows], dtype=pl.Float32),
            "log_p_alt": pl.Series([float(r["log_p_alt"]) for r in scored_rows], dtype=pl.Float32),
            "was_windowed": pl.Series(
                [bool(r["was_windowed"]) for r in scored_rows], dtype=pl.Boolean
            ),
            "model_version": pl.Series([MODEL_VERSION] * len(scored_rows), dtype=pl.String),
            "computed_at": pl.Series(
                [computed_at] * len(scored_rows), dtype=pl.Datetime(time_unit="us")
            ),
        }
    )


def _write_motherduck_scores(conn: duckdb.DuckDBPyConnection, df: pl.DataFrame) -> None:
    """Materialize ``fact_variant_esm2_score`` in MotherDuck via staged Parquet."""
    fd, tmp_path = tempfile.mkstemp(suffix=".parquet")
    os.close(fd)
    tmp_parquet = Path(tmp_path)
    try:
        df.write_parquet(tmp_parquet)
        conn.execute(
            f"CREATE OR REPLACE TABLE fact_variant_esm2_score AS "
            f"SELECT * FROM read_parquet('{tmp_parquet.as_posix()}')"
        )
    finally:
        tmp_parquet.unlink(missing_ok=True)


@asset(
    deps=[AssetKey("stg_clinvar"), AssetKey("stg_uniprot")],
    group_name="ml",
    compute_kind="modal",
)
def clinvar_esm2_scores(
    context: AssetExecutionContext,
    config: ClinVarScoringConfig,
    iceberg: IcebergResource,
) -> MaterializeResult[Any]:
    """Zero-shot ESM-2 masked-marginal scores for a stratified ClinVar cohort.

    Produces: ``bronze.clinvar_esm2_scores`` in Iceberg and MotherDuck ``fact_variant_esm2_score``.
    Depends on: ``stg_clinvar`` and ``stg_uniprot`` in MotherDuck, plus Modal ``atlas-esm2``.
    Lands at: MotherDuck ``atlas.main.fact_variant_esm2_score``.
    """
    is_smoke = config.smoke_test_limit is not None
    token = os.environ["MOTHERDUCK_TOKEN"]

    # 1. Reuse persisted Iceberg scores when available unless force or smoke_test_limit is set.
    if not config.force and not is_smoke and iceberg.table_exists("clinvar_esm2_scores"):
        existing = iceberg.read_table("clinvar_esm2_scores")
        conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
        try:
            _write_motherduck_scores(conn, existing)
        finally:
            conn.close()
        return MaterializeResult(
            metadata={
                "num_variants": MetadataValue.int(existing.height),
                "skipped": MetadataValue.text("exists_in_iceberg"),
                "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.clinvar_esm2_scores"),
            }
        )

    # 2. Load verified missense variants joined to canonical protein sequences.
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        raw_df = conn.execute(
            "SELECT c.uniprot_accession, c.protein_pos, c.ref_aa, c.alt_aa, "
            "c.clinical_label, c.review_stars, u.sequence "
            "FROM stg_clinvar c "
            "INNER JOIN stg_uniprot u ON c.uniprot_accession = u.uniprot_accession"
        ).pl()
    finally:
        conn.close()

    target_limit = config.smoke_test_limit if is_smoke else config.cohort_limit
    assert target_limit is not None
    cohort = select_stratified_variant_cohort(
        raw_df,
        limit=target_limit,
        min_review_stars=config.min_review_stars,
        max_per_gene_tier1=config.max_per_gene_tier1,
    )
    context.log.info(
        "Selected %d ClinVar variants (smoke=%s) from %d total verified rows",
        cohort.height,
        is_smoke,
        raw_df.height,
    )

    # 3. Dispatch batches to Modal A10G score_variants_batch.
    records = cohort.select(
        ["uniprot_accession", "sequence", "protein_pos", "ref_aa", "alt_aa"]
    ).to_dicts()
    batches = chunk_records(records, SCORE_BATCH_SIZE)
    score_fn: Any = modal.Function.from_name(  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        MODAL_APP_NAME, MODAL_SCORE_FN_NAME
    )

    scored_rows: list[dict[str, Any]] = []
    for batch_idx, batch_out in enumerate(  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        score_fn.map(batches)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    ):
        scored_rows.extend(batch_out)  # pyright: ignore[reportUnknownArgumentType]
        logger.info("Modal variant batch %d/%d complete", batch_idx + 1, len(batches))

    now = datetime.now(UTC)
    df = build_variant_score_df(scored_rows, now)

    if is_smoke:
        return MaterializeResult(
            metadata={
                "num_variants": MetadataValue.int(df.height),
                "smoke_test": MetadataValue.bool(True),
                "model_version": MetadataValue.text(MODEL_VERSION),
                "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
            }
        )

    # 4. Commit full cohort scores to R2 Iceberg and MotherDuck.
    snapshot_id = iceberg.write_table(df, "clinvar_esm2_scores", release=MODEL_VERSION)
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        _write_motherduck_scores(conn, df)
    finally:
        conn.close()

    return MaterializeResult(
        metadata={
            "num_variants": MetadataValue.int(df.height),
            "num_windowed": MetadataValue.int(int(df["was_windowed"].sum())),
            "model_version": MetadataValue.text(MODEL_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.clinvar_esm2_scores"),
            "snapshot_id": MetadataValue.int(snapshot_id),
        }
    )
