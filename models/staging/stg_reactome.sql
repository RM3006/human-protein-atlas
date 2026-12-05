-- Reactome human UniProt pathway memberships with canonical top-level root pathway.

SELECT
    uniprot_accession,
    reactome_id,
    pathway_name,
    evidence_code,
    top_level_reactome_id,
    top_level_pathway_name
FROM {{ source('bronze', 'reactome') }}
WHERE uniprot_accession IS NOT NULL
  AND reactome_id IS NOT NULL
