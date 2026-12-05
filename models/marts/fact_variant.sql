{{ config(materialized='table') }}

-- ClinVar GRCh38 missense variants joined with zero-shot ESM-2 masked-marginal scores.
-- Grain: ONE row per (uniprot_accession, protein_pos, ref_aa, alt_aa).

SELECT
    CAST(c.uniprot_accession AS VARCHAR)        AS uniprot_accession,
    CAST(c.protein_pos AS INTEGER)              AS protein_pos,
    CAST(c.ref_aa AS VARCHAR)                   AS ref_aa,
    CAST(c.alt_aa AS VARCHAR)                   AS alt_aa,
    CAST(c.hgvs_p AS VARCHAR)                   AS hgvs_p,
    CAST(c.rs_id AS VARCHAR)                    AS rs_id,
    CAST(c.variation_id AS BIGINT)              AS variation_id,
    CAST(c.clinical_label AS VARCHAR)           AS clinical_label,
    CAST(c.clinical_significance_raw AS VARCHAR) AS clinical_significance_raw,
    CAST(c.review_stars AS SMALLINT)            AS review_stars,
    CAST(c.review_status AS VARCHAR)            AS review_status,
    CAST(c.phenotype_list AS VARCHAR)           AS phenotype_list,
    CAST(s.esm2_llr AS DOUBLE)                  AS esm2_llr,
    CAST(s.log_p_ref AS DOUBLE)                 AS log_p_ref,
    CAST(s.log_p_alt AS DOUBLE)                 AS log_p_alt,
    CAST(COALESCE(s.was_windowed, FALSE) AS BOOLEAN) AS was_windowed,
    CAST(s.esm2_llr IS NOT NULL AS BOOLEAN)     AS is_scored,
    CAST(s.model_version AS VARCHAR)            AS model_version
FROM {{ ref('stg_clinvar') }} c
INNER JOIN {{ ref('dim_protein') }} p
    ON c.uniprot_accession = p.uniprot_accession
LEFT JOIN {{ source('ml', 'fact_variant_esm2_score') }} s
    ON c.uniprot_accession = s.uniprot_accession
   AND c.protein_pos = s.protein_pos
   AND c.ref_aa = s.ref_aa
   AND c.alt_aa = s.alt_aa
