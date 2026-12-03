-- Open Targets multi-release overall association history (25.03, 25.09, 26.03).

SELECT
    release_version,
    targetId                                AS ensembl_gene_id,
    diseaseId                               AS efo_id,
    CAST(overall_score AS DECIMAL(10, 6))   AS overall_score
FROM {{ source('bronze', 'ot_associations_history') }}
WHERE release_version IS NOT NULL
  AND targetId IS NOT NULL
  AND diseaseId IS NOT NULL
