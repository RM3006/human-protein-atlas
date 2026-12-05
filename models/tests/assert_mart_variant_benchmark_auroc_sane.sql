-- Real-data quality gate: ESM-2 ClinVar benchmark global 2-star+ and macro per-gene median ROC-AUC must clear 0.80.
{{ config(tags=['real_data']) }}

SELECT *
FROM {{ ref('mart_variant_benchmark') }}
WHERE (benchmark_scope = 'global_2star_plus' AND (roc_auc < 0.80 OR n_variants < 10000))
   OR (benchmark_scope = 'macro_per_gene_median' AND roc_auc < 0.80)
