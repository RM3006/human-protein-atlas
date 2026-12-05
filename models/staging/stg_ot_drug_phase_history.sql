-- Open Targets multi-release drug-target clinical phase history (25.03, 25.09, 26.03).

SELECT
    release_version,
    schema_epoch,
    drugId                      AS chembl_id,
    targetId                    AS ensembl_gene_id,
    CAST(max_phase AS SMALLINT) AS max_phase
FROM {{ source('bronze', 'ot_drug_phase_history') }}
WHERE release_version IS NOT NULL
  AND schema_epoch IS NOT NULL
  AND drugId IS NOT NULL
  AND targetId IS NOT NULL
