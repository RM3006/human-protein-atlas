-- Open Targets datasource-level gene-disease evidence scores (v26.03).

SELECT
    targetId                                    AS ensembl_gene_id,
    diseaseId                                   AS efo_id,
    aggregationValue                            AS datasource_id,
    CAST(associationScore AS DECIMAL(10, 6))    AS association_score,
    evidenceCount                               AS evidence_count
FROM {{ source('bronze', 'ot_associations_datasource') }}
WHERE targetId IS NOT NULL
  AND diseaseId IS NOT NULL
  AND aggregationValue IS NOT NULL
