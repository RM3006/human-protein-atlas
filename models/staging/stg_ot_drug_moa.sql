-- Open Targets drug mechanism of action (v26.03).

WITH by_drug AS (
    SELECT
        UNNEST(chemblIds)  AS chembl_id,
        targets,
        mechanismOfAction  AS mechanism_of_action,
        actionType         AS action_type
    FROM {{ source('bronze', 'ot_drug_moa') }}
    WHERE chemblIds IS NOT NULL
      AND targets IS NOT NULL
)

SELECT
    chembl_id,
    UNNEST(targets) AS ensembl_gene_id,
    mechanism_of_action,
    action_type
FROM by_drug
