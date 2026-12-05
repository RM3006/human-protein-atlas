{{ config(materialized='table') }}

-- ESM-2 zero-shot ClinVar pathogenicity benchmark (ROC-AUC, PR-AUC, medians).
-- Scopes: 'global_2star_plus' (stars >= 2), 'per_gene' (genes with >= 10 pathogenic
-- and >= 10 benign scored variants), plus 'macro_per_gene_mean' and
-- 'macro_per_gene_median' summaries across qualifying per-gene rows.
-- Pathogenicity score = -esm2_llr (more negative LLR -> higher pathogenicity score).

WITH scored AS (
    SELECT
        v.uniprot_accession,
        p.gene_symbol,
        v.clinical_label,
        v.review_stars,
        CAST(-v.esm2_llr AS DOUBLE) AS path_score,
        CAST(v.esm2_llr AS DOUBLE)  AS esm2_llr
    FROM {{ ref('fact_variant') }} v
    INNER JOIN {{ ref('dim_protein') }} p
        ON v.uniprot_accession = p.uniprot_accession
    WHERE v.is_scored
      AND v.review_stars >= 1
      AND v.esm2_llr IS NOT NULL
),
scoped_rows AS (
    SELECT
        'global_2star_plus'   AS benchmark_scope,
        'ALL'                 AS uniprot_accession,
        CAST(NULL AS VARCHAR) AS gene_symbol,
        clinical_label,
        path_score,
        esm2_llr
    FROM scored
    WHERE review_stars >= 2

    UNION ALL

    SELECT
        'per_gene'            AS benchmark_scope,
        uniprot_accession,
        gene_symbol,
        clinical_label,
        path_score,
        esm2_llr
    FROM scored
),
scope_counts AS (
    SELECT
        benchmark_scope,
        uniprot_accession,
        ANY_VALUE(gene_symbol) AS gene_symbol,
        COUNT(*) AS n_variants,
        SUM(CASE WHEN clinical_label = 'pathogenic' THEN 1 ELSE 0 END) AS n_pathogenic,
        SUM(CASE WHEN clinical_label = 'benign' THEN 1 ELSE 0 END)     AS n_benign,
        MEDIAN(CASE WHEN clinical_label = 'pathogenic' THEN esm2_llr END) AS median_llr_pathogenic,
        MEDIAN(CASE WHEN clinical_label = 'benign' THEN esm2_llr END)     AS median_llr_benign
    FROM scoped_rows
    GROUP BY benchmark_scope, uniprot_accession
    HAVING (benchmark_scope = 'global_2star_plus' AND n_pathogenic >= 1 AND n_benign >= 1)
        OR (benchmark_scope = 'per_gene' AND n_pathogenic >= 10 AND n_benign >= 10)
),
ranked_asc AS (
    SELECT
        r.benchmark_scope,
        r.uniprot_accession,
        r.clinical_label,
        r.path_score,
        ROW_NUMBER() OVER (
            PARTITION BY r.benchmark_scope, r.uniprot_accession
            ORDER BY r.path_score ASC
        ) AS rn
    FROM scoped_rows r
    INNER JOIN scope_counts c
        ON r.benchmark_scope = c.benchmark_scope
       AND r.uniprot_accession = c.uniprot_accession
),
roc_midranks AS (
    SELECT
        benchmark_scope,
        uniprot_accession,
        clinical_label,
        AVG(CAST(rn AS DOUBLE)) OVER (
            PARTITION BY benchmark_scope, uniprot_accession, path_score
        ) AS midrank
    FROM ranked_asc
),
roc_summary AS (
    SELECT
        benchmark_scope,
        uniprot_accession,
        SUM(CASE WHEN clinical_label = 'pathogenic' THEN midrank ELSE 0.0 END) AS pos_rank_sum
    FROM roc_midranks
    GROUP BY benchmark_scope, uniprot_accession
),
pr_grouped AS (
    SELECT
        r.benchmark_scope,
        r.uniprot_accession,
        r.path_score,
        SUM(CASE WHEN r.clinical_label = 'pathogenic' THEN 1 ELSE 0 END) AS tp_delta,
        COUNT(*) AS tot_delta
    FROM scoped_rows r
    INNER JOIN scope_counts c
        ON r.benchmark_scope = c.benchmark_scope
       AND r.uniprot_accession = c.uniprot_accession
    GROUP BY r.benchmark_scope, r.uniprot_accession, r.path_score
),
pr_cumulative AS (
    SELECT
        benchmark_scope,
        uniprot_accession,
        tp_delta,
        SUM(tp_delta) OVER (
            PARTITION BY benchmark_scope, uniprot_accession
            ORDER BY path_score DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_tp,
        SUM(tot_delta) OVER (
            PARTITION BY benchmark_scope, uniprot_accession
            ORDER BY path_score DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_tot
    FROM pr_grouped
),
pr_summary AS (
    SELECT
        benchmark_scope,
        uniprot_accession,
        SUM(CAST(tp_delta AS DOUBLE) * (CAST(cum_tp AS DOUBLE) / CAST(cum_tot AS DOUBLE))) AS ap_numerator
    FROM pr_cumulative
    GROUP BY benchmark_scope, uniprot_accession
),
base_metrics AS (
    SELECT
        CAST(c.benchmark_scope AS VARCHAR) AS benchmark_scope,
        CAST(c.uniprot_accession AS VARCHAR) AS uniprot_accession,
        CAST(c.gene_symbol AS VARCHAR) AS gene_symbol,
        CAST(c.n_variants AS INTEGER) AS n_variants,
        CAST(c.n_pathogenic AS INTEGER) AS n_pathogenic,
        CAST(c.n_benign AS INTEGER) AS n_benign,
        CAST(
            (rs.pos_rank_sum - (CAST(c.n_pathogenic AS DOUBLE) * (c.n_pathogenic + 1) / 2.0))
            / (CAST(c.n_pathogenic AS DOUBLE) * CAST(c.n_benign AS DOUBLE))
            AS DOUBLE
        ) AS roc_auc,
        CAST(ps.ap_numerator / CAST(c.n_pathogenic AS DOUBLE) AS DOUBLE) AS pr_auc,
        CAST(c.median_llr_pathogenic AS DOUBLE) AS median_llr_pathogenic,
        CAST(c.median_llr_benign AS DOUBLE) AS median_llr_benign
    FROM scope_counts c
    INNER JOIN roc_summary rs
        ON c.benchmark_scope = rs.benchmark_scope
       AND c.uniprot_accession = rs.uniprot_accession
    INNER JOIN pr_summary ps
        ON c.benchmark_scope = ps.benchmark_scope
       AND c.uniprot_accession = ps.uniprot_accession
),
macro_mean AS (
    SELECT
        CAST('macro_per_gene_mean' AS VARCHAR) AS benchmark_scope,
        CAST('ALL_PER_GENE' AS VARCHAR)        AS uniprot_accession,
        CAST(NULL AS VARCHAR)                  AS gene_symbol,
        CAST(SUM(n_variants) AS INTEGER)       AS n_variants,
        CAST(SUM(n_pathogenic) AS INTEGER)     AS n_pathogenic,
        CAST(SUM(n_benign) AS INTEGER)         AS n_benign,
        CAST(AVG(roc_auc) AS DOUBLE)           AS roc_auc,
        CAST(AVG(pr_auc) AS DOUBLE)            AS pr_auc,
        CAST(AVG(median_llr_pathogenic) AS DOUBLE) AS median_llr_pathogenic,
        CAST(AVG(median_llr_benign) AS DOUBLE)     AS median_llr_benign
    FROM base_metrics
    WHERE benchmark_scope = 'per_gene'
    HAVING COUNT(*) >= 1
),
macro_median AS (
    SELECT
        CAST('macro_per_gene_median' AS VARCHAR) AS benchmark_scope,
        CAST('ALL_PER_GENE' AS VARCHAR)          AS uniprot_accession,
        CAST(NULL AS VARCHAR)                    AS gene_symbol,
        CAST(SUM(n_variants) AS INTEGER)         AS n_variants,
        CAST(SUM(n_pathogenic) AS INTEGER)       AS n_pathogenic,
        CAST(SUM(n_benign) AS INTEGER)           AS n_benign,
        CAST(MEDIAN(roc_auc) AS DOUBLE)          AS roc_auc,
        CAST(MEDIAN(pr_auc) AS DOUBLE)           AS pr_auc,
        CAST(MEDIAN(median_llr_pathogenic) AS DOUBLE) AS median_llr_pathogenic,
        CAST(MEDIAN(median_llr_benign) AS DOUBLE)     AS median_llr_benign
    FROM base_metrics
    WHERE benchmark_scope = 'per_gene'
    HAVING COUNT(*) >= 1
)

SELECT * FROM base_metrics
UNION ALL
SELECT * FROM macro_mean
UNION ALL
SELECT * FROM macro_median
