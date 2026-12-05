-- Real-data quality gate: ESM-2 global ClinVar benchmark ROC-AUC must clear 0.80.
{{ config(tags=['real_data']) }}

SELECT *
FROM {{ ref('mart_variant_benchmark') }}
WHERE benchmark_scope = 'global'
  AND (roc_auc < 0.80 OR n_variants < 10000)
