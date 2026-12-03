-- Reactome human UniProt pathway memberships.

SELECT
    uniprot_accession,
    reactome_id,
    pathway_name,
    evidence_code
FROM {{ source('bronze', 'reactome') }}
WHERE uniprot_accession IS NOT NULL
  AND reactome_id IS NOT NULL
