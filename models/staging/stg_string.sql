-- STRING-DB protein interactions (v12.0), already resolved to UniProt accessions.
-- Both endpoints mapped during ingest; combined_score >= 700 plus physical link enrichment.
-- Source: bronze.string

SELECT
    uniprot_a,
    uniprot_b,
    combined_score,
    physical_score,
    COALESCE(is_physical_interaction, FALSE) AS is_physical_interaction
FROM {{ source('bronze', 'string') }}
