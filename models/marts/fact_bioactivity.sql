{{ config(materialized='table') }}

-- Quantitative ChEMBL bioactivity per (compound, protein, endpoint, assay type).
-- Computes outlier-resistant median_value_nm from median_pchembl, assay confidence,
-- clinical drug status, and compound selectivity (n_active_targets at pChEMBL >= 6.0).

WITH proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
),
clinical_drugs AS (
    SELECT chembl_id FROM {{ ref('dim_drug') }}
),
grouped AS (
    SELECT
        b.chembl_id,
        b.uniprot_accession,
        b.standard_type,
        b.assay_type,
        CAST(MEDIAN(b.pchembl_value) AS DOUBLE)                    AS median_pchembl,
        CAST(POWER(10.0, 9.0 - MEDIAN(b.pchembl_value)) AS DOUBLE) AS median_value_nm,
        CAST(COUNT(*) AS INTEGER)                                  AS assay_count,
        CAST(MAX(b.confidence_score) AS SMALLINT)                  AS max_confidence_score
    FROM {{ ref('stg_chembl_bioactivity') }} b
    INNER JOIN proteins p
        ON b.uniprot_accession = p.uniprot_accession
    WHERE b.standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')
      AND b.assay_type IN ('B', 'F')
    GROUP BY b.chembl_id, b.uniprot_accession, b.standard_type, b.assay_type
),
compound_selectivity AS (
    SELECT
        chembl_id,
        CAST(COUNT(DISTINCT uniprot_accession) AS INTEGER) AS n_active_targets
    FROM grouped
    WHERE median_pchembl >= 6.0
    GROUP BY chembl_id
)

SELECT
    g.chembl_id,
    g.uniprot_accession,
    g.standard_type,
    g.assay_type,
    g.median_pchembl,
    g.median_value_nm,
    g.assay_count,
    g.max_confidence_score,
    (cd.chembl_id IS NOT NULL)       AS is_clinical_drug,
    COALESCE(cs.n_active_targets, 0) AS n_active_targets
FROM grouped g
LEFT JOIN clinical_drugs cd
    ON g.chembl_id = cd.chembl_id
LEFT JOIN compound_selectivity cs
    ON g.chembl_id = cs.chembl_id
