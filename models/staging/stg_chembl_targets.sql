-- ChEMBL UniProt-to-target mapping.

SELECT
    uniprot_accession,
    chembl_target_id
FROM {{ source('bronze', 'chembl_targets') }}
WHERE uniprot_accession IS NOT NULL
  AND chembl_target_id IS NOT NULL
