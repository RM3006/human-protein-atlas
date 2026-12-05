{{ config(materialized='table') }}

-- Reactome human biological pathway memberships per protein.

WITH proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
)

SELECT DISTINCT
    r.uniprot_accession,
    r.reactome_id,
    r.pathway_name,
    r.evidence_code,
    r.top_level_reactome_id,
    r.top_level_pathway_name
FROM {{ ref('stg_reactome') }} r
INNER JOIN proteins p
    ON r.uniprot_accession = p.uniprot_accession
