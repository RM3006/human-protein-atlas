{{ config(materialized='table') }}

-- Pre-binned ROC and Precision-Recall curve points for Page 4 AI Lab visualization.
-- Downsamples each global scope to <= 101 quantile points along -esm2_llr.

WITH scored AS (
    SELECT
        v.clinical_label,
        v.review_stars,
        CAST(v.esm2_llr AS DOUBLE)  AS esm2_llr,
        CAST(-v.esm2_llr AS DOUBLE) AS path_score
    FROM {{ ref('fact_variant') }} v
    WHERE v.is_scored
      AND v.review_stars >= 1
      AND v.esm2_llr IS NOT NULL
),
scoped AS (
    SELECT 'global' AS benchmark_scope, clinical_label, esm2_llr, path_score FROM scored
    UNION ALL
    SELECT 'global_2star' AS benchmark_scope, clinical_label, esm2_llr, path_score
    FROM scored WHERE review_stars >= 2
),
totals AS (
    SELECT
        benchmark_scope,
        SUM(CASE WHEN clinical_label = 'pathogenic' THEN 1 ELSE 0 END) AS total_pos,
        SUM(CASE WHEN clinical_label = 'benign' THEN 1 ELSE 0 END)     AS total_neg
    FROM scoped
    GROUP BY benchmark_scope
    HAVING total_pos >= 1 AND total_neg >= 1
),
ordered AS (
    SELECT
        s.benchmark_scope,
        s.clinical_label,
        s.esm2_llr,
        NTILE(100) OVER (
            PARTITION BY s.benchmark_scope
            ORDER BY s.path_score DESC
        ) AS bucket_id,
        SUM(CASE WHEN s.clinical_label = 'pathogenic' THEN 1 ELSE 0 END) OVER (
            PARTITION BY s.benchmark_scope
            ORDER BY s.path_score DESC, s.clinical_label ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_tp,
        SUM(CASE WHEN s.clinical_label = 'benign' THEN 1 ELSE 0 END) OVER (
            PARTITION BY s.benchmark_scope
            ORDER BY s.path_score DESC, s.clinical_label ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_fp,
        COUNT(*) OVER (
            PARTITION BY s.benchmark_scope
            ORDER BY s.path_score DESC, s.clinical_label ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_total,
        ROW_NUMBER() OVER (
            PARTITION BY s.benchmark_scope
            ORDER BY s.path_score DESC, s.clinical_label ASC
        ) AS step_rn
    FROM scoped s
    INNER JOIN totals t
        ON s.benchmark_scope = t.benchmark_scope
),
bucket_end AS (
    SELECT
        o.benchmark_scope,
        o.bucket_id AS point_idx,
        o.esm2_llr AS threshold_llr,
        CAST(o.cum_fp AS DOUBLE) / CAST(t.total_neg AS DOUBLE) AS fpr,
        CAST(o.cum_tp AS DOUBLE) / CAST(t.total_pos AS DOUBLE) AS tpr,
        CAST(o.cum_tp AS DOUBLE) / CAST(o.cum_total AS DOUBLE) AS precision_val,
        CAST(o.cum_tp AS DOUBLE) / CAST(t.total_pos AS DOUBLE) AS recall_val,
        ROW_NUMBER() OVER (
            PARTITION BY o.benchmark_scope, o.bucket_id
            ORDER BY o.step_rn DESC
        ) AS in_bucket_rn
    FROM ordered o
    INNER JOIN totals t
        ON o.benchmark_scope = t.benchmark_scope
),
origin AS (
    SELECT
        benchmark_scope,
        CAST(0 AS INTEGER) AS point_idx,
        CAST(NULL AS DOUBLE) AS threshold_llr,
        CAST(0.0 AS DOUBLE) AS fpr,
        CAST(0.0 AS DOUBLE) AS tpr,
        CAST(1.0 AS DOUBLE) AS precision_val,
        CAST(0.0 AS DOUBLE) AS recall_val
    FROM totals
)

SELECT
    CAST(benchmark_scope AS VARCHAR) AS benchmark_scope,
    CAST(point_idx AS INTEGER)       AS point_idx,
    CAST(threshold_llr AS DOUBLE)    AS threshold_llr,
    CAST(fpr AS DOUBLE)              AS fpr,
    CAST(tpr AS DOUBLE)              AS tpr,
    CAST(precision_val AS DOUBLE)    AS precision_val,
    CAST(recall_val AS DOUBLE)       AS recall_val
FROM origin

UNION ALL

SELECT
    CAST(benchmark_scope AS VARCHAR) AS benchmark_scope,
    CAST(point_idx AS INTEGER)       AS point_idx,
    CAST(threshold_llr AS DOUBLE)    AS threshold_llr,
    CAST(fpr AS DOUBLE)              AS fpr,
    CAST(tpr AS DOUBLE)              AS tpr,
    CAST(precision_val AS DOUBLE)    AS precision_val,
    CAST(recall_val AS DOUBLE)       AS recall_val
FROM bucket_end
WHERE in_bucket_rn = 1
ORDER BY benchmark_scope, point_idx
