-- ChEMBL filtered human single-protein pChEMBL bioactivities.

SELECT
    chembl_id,
    uniprot_accession,
    chembl_target_id,
    standard_type,
    assay_type,
    CAST(confidence_score AS SMALLINT) AS confidence_score,
    CAST(pchembl_value AS DOUBLE)      AS pchembl_value,
    CAST(standard_value AS DOUBLE)     AS standard_value,
    standard_units
FROM {{ source('bronze', 'chembl_bioactivity') }}
WHERE chembl_id IS NOT NULL
  AND uniprot_accession IS NOT NULL
  AND pchembl_value IS NOT NULL
  AND standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')
  AND assay_type IN ('B', 'F')
