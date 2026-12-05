"""Dagster AssetChecks for Bronze Iceberg snapshots and Gold warehouse quality."""

import os
from typing import Any

import duckdb
from dagster import (
    AssetCheckExecutionContext,
    AssetCheckResult,
    AssetChecksDefinition,
    AssetKey,
    MetadataValue,
    asset_check,
)

from atlas.resources.iceberg import IcebergResource

MIN_MAPPING_COVERAGE = 0.98
MAX_NULL_RATE = 0.05

ICEBERG_CHECK_TARGETS: tuple[tuple[str, str], ...] = (
    ("uniprot_human_reviewed_raw", "uniprot"),
    ("string_interactions_raw", "string"),
    ("hpa_proteome_raw", "hpa"),
    ("hpa_tissue_consensus_raw", "hpa_tissue_consensus"),
    ("gnomad_constraint_raw", "gnomad"),
    ("reactome_pathways_raw", "reactome"),
    ("clinvar_variants_raw", "clinvar"),
    ("clinvar_esm2_scores", "clinvar_esm2_scores"),
    ("llm_rewrite_eval", "llm_rewrite_eval"),
    ("chembl_targets_raw", "chembl_targets"),
    ("chembl_bioactivity_raw", "chembl_bioactivity"),
    ("ot_targets_raw", "ot_targets"),
    ("ot_diseases_raw", "ot_diseases"),
    ("ot_associations_raw", "ot_associations"),
    ("ot_associations_datasource_raw", "ot_associations_datasource"),
    ("ot_drugs_raw", "ot_drugs"),
    ("ot_drug_molecules_raw", "ot_drug_molecules"),
    ("ot_drug_moa_raw", "ot_drug_moa"),
    ("ot_associations_history_raw", "ot_associations_history"),
    ("ot_drug_phase_history_raw", "ot_drug_phase_history"),
)


def evaluate_volume_and_duplicates(
    *,
    total_rows: int,
    distinct_keys: int,
    min_rows: int,
    max_rows: int,
) -> tuple[bool, dict[str, Any]]:
    """Evaluate volume bounds and zero-duplicate-key invariants."""
    duplicate_rows = total_rows - distinct_keys
    passed = min_rows <= total_rows <= max_rows and duplicate_rows == 0
    return passed, {
        "total_rows": total_rows,
        "distinct_keys": distinct_keys,
        "duplicate_rows": duplicate_rows,
        "min_rows": min_rows,
        "max_rows": max_rows,
    }


def evaluate_mapping_coverage(
    *,
    mapped_rows: int,
    total_rows: int,
    min_coverage: float = MIN_MAPPING_COVERAGE,
) -> tuple[bool, float]:
    """Evaluate whether ID-mapping coverage meets ``min_coverage``."""
    if total_rows <= 0:
        return False, 0.0
    coverage = mapped_rows / total_rows
    return coverage >= min_coverage, coverage


def evaluate_null_rate(
    *,
    null_rows: int,
    total_rows: int,
    max_null_rate: float = MAX_NULL_RATE,
) -> tuple[bool, float]:
    """Evaluate whether a column's null rate stays within ``max_null_rate``."""
    if total_rows <= 0:
        return False, 1.0
    rate = null_rows / total_rows
    return rate <= max_null_rate, rate


def _make_iceberg_snapshot_check(asset_name: str, table_name: str) -> AssetChecksDefinition:
    """Create an AssetCheck verifying an Iceberg table has a committed snapshot."""

    @asset_check(
        asset=AssetKey(asset_name),
        name=f"check_{table_name}_iceberg_snapshot",
        description=f"Verify bronze.{table_name} has a valid Iceberg snapshot in Basin Catalog.",
    )
    def _check(context: AssetCheckExecutionContext, iceberg: IcebergResource) -> AssetCheckResult:
        # 1. Inspect the active snapshot metadata in Basin Catalog.
        snapshot = iceberg.current_snapshot(table_name)
        if snapshot is None:
            return AssetCheckResult(
                passed=False,
                metadata={"iceberg_table": MetadataValue.text(f"{iceberg.namespace}.{table_name}")},
            )
        summary: dict[str, Any] = snapshot["summary"]
        added_records = int(summary.get("total-records", summary.get("added-records", 0)))
        context.log.info(
            "Iceberg snapshot %d active for %s.%s",
            snapshot["snapshot_id"],
            iceberg.namespace,
            table_name,
        )
        return AssetCheckResult(
            passed=added_records >= 0,
            metadata={
                "snapshot_id": MetadataValue.int(int(snapshot["snapshot_id"])),
                "total_records": MetadataValue.int(added_records),
                "source_release": MetadataValue.text(str(summary.get("source_release", "unknown"))),
            },
        )

    return _check


iceberg_snapshot_checks: list[AssetChecksDefinition] = [
    _make_iceberg_snapshot_check(asset_name, table_name)
    for asset_name, table_name in ICEBERG_CHECK_TARGETS
]


@asset_check(
    asset=AssetKey("dim_protein"),
    name="check_dim_protein_quality_gate",
    description="Verify dim_protein volume bounds, zero duplicate keys, and null-rate thresholds.",
)
def check_dim_protein_quality_gate() -> AssetCheckResult:
    """Validate dim_protein cardinality, primary-key uniqueness, and null rates."""
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        row = conn.execute(
            "SELECT "
            "COUNT(*) AS total_rows, "
            "COUNT(DISTINCT uniprot_accession) AS distinct_keys, "
            "SUM(CASE WHEN gene_symbol IS NULL THEN 1 ELSE 0 END) AS null_gene_symbols "
            "FROM dim_protein"
        ).fetchone()
    finally:
        conn.close()

    total_rows, distinct_keys, null_gene_symbols = (
        (int(row[0]), int(row[1]), int(row[2])) if row is not None else (0, 0, 0)
    )
    vol_ok, vol_meta = evaluate_volume_and_duplicates(
        total_rows=total_rows,
        distinct_keys=distinct_keys,
        min_rows=19_000,
        max_rows=25_000,
    )
    null_ok, null_rate = evaluate_null_rate(
        null_rows=null_gene_symbols,
        total_rows=total_rows,
        max_null_rate=MAX_NULL_RATE,
    )
    return AssetCheckResult(
        passed=vol_ok and null_ok,
        metadata={
            **{k: MetadataValue.int(v) for k, v in vol_meta.items()},
            "gene_symbol_null_rate": MetadataValue.float(round(null_rate, 4)),
        },
    )


@asset_check(
    asset=AssetKey("fact_protein_disease"),
    name="check_fact_protein_disease_mapping_coverage",
    description=(
        "Verify >= 98% of upstream Open Targets Swiss-Prot disease targets map into dim_protein."
    ),
)
def check_fact_protein_disease_mapping_coverage() -> AssetCheckResult:
    """Validate upstream stg_ot_targets + stg_ot_associations mapping coverage into dim_protein."""
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        # 1. Measure real upstream-to-Gold Swiss-Prot mapping retention at overall_score >= 0.1.
        row = conn.execute(
            "WITH upstream_targets AS ("
            "    SELECT DISTINCT t.uniprot_accession "
            "    FROM stg_ot_targets t "
            "    INNER JOIN stg_ot_associations a "
            "        ON t.ensembl_gene_id = a.ensembl_gene_id "
            "    WHERE t.uniprot_accession IS NOT NULL "
            "      AND a.overall_score >= 0.1"
            ") "
            "SELECT "
            "    COUNT(*) AS total_rows, "
            "    COUNT(p.uniprot_accession) AS mapped_rows "
            "FROM upstream_targets u "
            "LEFT JOIN dim_protein p "
            "    ON u.uniprot_accession = p.uniprot_accession"
        ).fetchone()
    finally:
        conn.close()

    total_rows, mapped_rows = (int(row[0]), int(row[1])) if row is not None else (0, 0)
    passed, coverage = evaluate_mapping_coverage(
        mapped_rows=mapped_rows,
        total_rows=total_rows,
    )
    return AssetCheckResult(
        passed=passed,
        metadata={
            "upstream_targets": MetadataValue.int(total_rows),
            "mapped_targets": MetadataValue.int(mapped_rows),
            "mapping_coverage": MetadataValue.float(round(coverage, 4)),
        },
    )


@asset_check(
    asset=AssetKey("mart_variant_benchmark"),
    name="check_esm2_clinvar_benchmark_auroc",
    description="Verify global 2-star+ and macro per-gene median ESM-2 ClinVar ROC-AUC >= 0.80.",
)
def check_esm2_clinvar_benchmark_auroc() -> AssetCheckResult:
    """Validate global_2star_plus and macro_per_gene_median ROC-AUC in mart_variant_benchmark."""
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        rows = conn.execute(
            "SELECT benchmark_scope, n_variants, roc_auc, pr_auc "
            "FROM mart_variant_benchmark "
            "WHERE benchmark_scope IN ('global_2star_plus', 'macro_per_gene_median')"
        ).fetchall()
    finally:
        conn.close()

    by_scope = {str(r[0]): (int(r[1]), float(r[2]), float(r[3])) for r in rows}
    global_row = by_scope.get("global_2star_plus")
    macro_row = by_scope.get("macro_per_gene_median")
    if global_row is None or macro_row is None:
        return AssetCheckResult(
            passed=False,
            metadata={"present_scopes": MetadataValue.text(", ".join(sorted(by_scope)))},
        )
    g_n, g_roc, g_pr = global_row
    m_n, m_roc, m_pr = macro_row
    return AssetCheckResult(
        passed=g_n >= 10_000 and g_roc >= 0.80 and m_roc >= 0.80,
        metadata={
            "global_n_variants": MetadataValue.int(g_n),
            "global_roc_auc": MetadataValue.float(round(g_roc, 4)),
            "global_pr_auc": MetadataValue.float(round(g_pr, 4)),
            "macro_per_gene_n_variants": MetadataValue.int(m_n),
            "macro_per_gene_median_roc_auc": MetadataValue.float(round(m_roc, 4)),
            "macro_per_gene_median_pr_auc": MetadataValue.float(round(m_pr, 4)),
        },
    )


@asset_check(
    asset=AssetKey("protein_neighbors"),
    name="check_neighbors_whitening_spread",
    description=(
        "Verify fact_protein_neighbor median similarity < 0.85 "
        "(guards against unwhitened anisotropy)."
    ),
)
def check_neighbors_whitening_spread() -> AssetCheckResult:
    """Validate whitened ESM-2 neighbor similarity distribution in fact_protein_neighbor."""
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        row = conn.execute(
            "SELECT "
            "QUANTILE_CONT(similarity, 0.10), "
            "QUANTILE_CONT(similarity, 0.50), "
            "QUANTILE_CONT(similarity, 0.90) "
            "FROM fact_protein_neighbor"
        ).fetchone()
    finally:
        conn.close()

    if row is None or row[1] is None:
        return AssetCheckResult(
            passed=False, metadata={"reason": MetadataValue.text("empty_neighbors")}
        )
    p10, p50, p90 = float(row[0]), float(row[1]), float(row[2])
    return AssetCheckResult(
        passed=p50 < 0.85,
        metadata={
            "p10_similarity": MetadataValue.float(round(p10, 4)),
            "p50_similarity": MetadataValue.float(round(p50, 4)),
            "p90_similarity": MetadataValue.float(round(p90, 4)),
        },
    )


@asset_check(
    asset=AssetKey("mart_release_diff"),
    name="check_release_diff_no_cross_epoch_drug_jumps",
    description=(
        "Verify zero drug_phase_change rows span across the "
        "25.x known_drug -> 26.03 clinical_target epoch break."
    ),
)
def check_release_diff_no_cross_epoch_drug_jumps() -> AssetCheckResult:
    """Validate mart_release_diff excludes cross-epoch drug phase comparisons."""
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        row = conn.execute(
            "SELECT "
            "COUNT(*) FILTER (WHERE diff_type = 'drug_phase_change') AS total_drug_diffs, "
            "COUNT(*) FILTER ("
            "    WHERE diff_type = 'drug_phase_change' "
            "      AND release_from IN ('25.03', '25.09', '25.12') "
            "      AND release_to = '26.03'"
            ") AS cross_epoch_jumps "
            "FROM mart_release_diff"
        ).fetchone()
    finally:
        conn.close()

    total_drug_diffs, cross_epoch_jumps = (int(row[0]), int(row[1])) if row is not None else (0, 0)
    return AssetCheckResult(
        passed=cross_epoch_jumps == 0,
        metadata={
            "total_drug_diffs": MetadataValue.int(total_drug_diffs),
            "cross_epoch_jumps": MetadataValue.int(cross_epoch_jumps),
        },
    )


all_asset_checks: list[AssetChecksDefinition] = [
    *iceberg_snapshot_checks,
    check_dim_protein_quality_gate,
    check_fact_protein_disease_mapping_coverage,
    check_esm2_clinvar_benchmark_auroc,
    check_neighbors_whitening_spread,
    check_release_diff_no_cross_epoch_drug_jumps,
]
