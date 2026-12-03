{{ config(materialized='table') }}

-- Quantitative ChEMBL bioactivity per (drug, protein, assay endpoint type).
-- Summarizes median pChEMBL potency, assay count, and best nanomolar potency.

WITH proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
)

SELECT
    b.chembl_id,
    b.uniprot_accession,
    b.standard_type,
    CAST(MEDIAN(b.pchembl_value) AS DOUBLE) AS median_pchembl,
    CAST(COUNT(*) AS INTEGER)                AS assay_count,
    CAST(
        MIN(
            CASE
                WHEN b.standard_units = 'nM' AND b.standard_value > 0
                THEN b.standard_value
            END
        ) AS DOUBLE
    ) AS min_ic50_nm
FROM {{ ref('stg_chembl_bioactivity') }} b
INNER JOIN proteins p
    ON b.uniprot_accession = p.uniprot_accession
WHERE b.standard_type IS NOT NULL
GROUP BY b.chembl_id, b.uniprot_accession, b.standard_type
