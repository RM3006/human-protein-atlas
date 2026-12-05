{{ config(materialized='table') }}

-- ESM-2 druggability transfer hypotheses: undrugged, high-evidence disease targets
-- sharing >= 0.85 ESM-2 cosine similarity with a Phase 3+/approved drugged target.
-- Grain: ONE row per (undrugged_accession, drugged_neighbor_accession).

WITH drug_target_agg AS (
    SELECT
        fdt.uniprot_accession,
        COUNT(DISTINCT CASE WHEN d.max_phase >= 3 THEN fdt.chembl_id END) AS total_drugs_phase3plus,
        MAX(d.max_phase)                                                  AS max_drug_phase,
        ARG_MAX(d.drug_name, COALESCE(d.max_phase, 0))                    AS top_drug_name,
        ARG_MAX(d.modality, COALESCE(d.max_phase, 0))                     AS top_modality,
        ARG_MAX(fdt.mechanism_of_action, COALESCE(d.max_phase, 0))        AS top_moa
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    GROUP BY fdt.uniprot_accession
),
best_potency AS (
    SELECT
        uniprot_accession,
        MAX(median_pchembl) AS best_pchembl
    FROM {{ ref('fact_bioactivity') }}
    GROUP BY uniprot_accession
),
top_disease_per_protein AS (
    SELECT
        pd.uniprot_accession,
        pd.efo_id                                      AS top_efo_id,
        dd.disease_name                                AS top_disease_name,
        dd.therapeutic_area                            AS top_therapeutic_area,
        CAST(pd.overall_score AS DOUBLE)               AS max_overall_score,
        CAST(COALESCE(ev.genetic_score, 0.0) AS DOUBLE) AS max_genetic_score,
        ROW_NUMBER() OVER (
            PARTITION BY pd.uniprot_accession
            ORDER BY pd.overall_score DESC, COALESCE(ev.genetic_score, 0.0) DESC, pd.efo_id ASC
        ) AS disease_rn
    FROM {{ ref('fact_protein_disease') }} pd
    INNER JOIN {{ ref('dim_disease') }} dd
        ON pd.efo_id = dd.efo_id
    LEFT JOIN {{ ref('fact_protein_disease_evidence') }} ev
        ON pd.uniprot_accession = ev.uniprot_accession
       AND pd.efo_id = ev.efo_id
    WHERE pd.overall_score >= 0.30
),
undrugged_candidates AS (
    SELECT
        p.uniprot_accession,
        p.gene_symbol,
        p.protein_name,
        p.family_group,
        p.pfam_id,
        p.loeuf_score,
        p.pli_score,
        p.tissue_specificity_tau,
        p.top_tissue,
        p.is_druggable_sm,
        p.is_druggable_ab,
        p.has_safety_liability,
        td.top_efo_id,
        td.top_disease_name,
        td.top_therapeutic_area,
        td.max_overall_score,
        td.max_genetic_score
    FROM {{ ref('dim_protein') }} p
    INNER JOIN top_disease_per_protein td
        ON p.uniprot_accession = td.uniprot_accession
       AND td.disease_rn = 1
    LEFT JOIN drug_target_agg dta
        ON p.uniprot_accession = dta.uniprot_accession
    WHERE COALESCE(dta.total_drugs_phase3plus, 0) = 0
),
drugged_neighbors AS (
    SELECT
        p.uniprot_accession,
        p.gene_symbol,
        p.protein_name,
        p.pfam_id,
        dta.total_drugs_phase3plus,
        dta.max_drug_phase,
        dta.top_drug_name,
        dta.top_modality,
        dta.top_moa,
        bp.best_pchembl
    FROM {{ ref('dim_protein') }} p
    INNER JOIN drug_target_agg dta
        ON p.uniprot_accession = dta.uniprot_accession
    LEFT JOIN best_potency bp
        ON p.uniprot_accession = bp.uniprot_accession
    WHERE dta.total_drugs_phase3plus >= 1
)

SELECT
    CAST(u.uniprot_accession AS VARCHAR)        AS undrugged_accession,
    CAST(u.gene_symbol AS VARCHAR)              AS gene_symbol,
    CAST(u.protein_name AS VARCHAR)             AS protein_name,
    CAST(u.family_group AS VARCHAR)             AS family_group,
    CAST(u.pfam_id AS VARCHAR)                  AS pfam_id,
    CAST(u.loeuf_score AS DOUBLE)               AS loeuf_score,
    CAST(u.pli_score AS DOUBLE)                 AS pli_score,
    CAST(u.tissue_specificity_tau AS DOUBLE)    AS tissue_specificity_tau,
    CAST(u.top_tissue AS VARCHAR)               AS top_tissue,
    CAST(u.is_druggable_sm AS BOOLEAN)          AS is_druggable_sm,
    CAST(u.is_druggable_ab AS BOOLEAN)          AS is_druggable_ab,
    CAST(u.has_safety_liability AS BOOLEAN)     AS has_safety_liability,
    CAST(u.top_efo_id AS VARCHAR)               AS top_efo_id,
    CAST(u.top_disease_name AS VARCHAR)         AS top_disease_name,
    CAST(u.top_therapeutic_area AS VARCHAR)     AS top_therapeutic_area,
    CAST(u.max_overall_score AS DOUBLE)         AS max_overall_score,
    CAST(u.max_genetic_score AS DOUBLE)         AS max_genetic_score,
    CAST(dn.uniprot_accession AS VARCHAR)       AS drugged_neighbor_accession,
    CAST(dn.gene_symbol AS VARCHAR)             AS neighbor_gene_symbol,
    CAST(dn.protein_name AS VARCHAR)            AS neighbor_protein_name,
    CAST(dn.pfam_id AS VARCHAR)                 AS neighbor_pfam_id,
    CAST(dn.max_drug_phase AS SMALLINT)         AS neighbor_max_phase,
    CAST(dn.total_drugs_phase3plus AS INTEGER)  AS neighbor_drug_count,
    CAST(dn.top_drug_name AS VARCHAR)           AS neighbor_top_drug_name,
    CAST(dn.top_modality AS VARCHAR)            AS neighbor_top_modality,
    CAST(dn.top_moa AS VARCHAR)                 AS neighbor_top_moa,
    CAST(dn.best_pchembl AS DOUBLE)             AS neighbor_best_pchembl,
    CAST(n.similarity AS DOUBLE)                AS esm2_similarity,
    CAST(n.rank AS INTEGER)                     AS neighbor_rank,
    CAST(
        u.pfam_id IS NOT NULL
        AND dn.pfam_id IS NOT NULL
        AND u.pfam_id = dn.pfam_id
        AS BOOLEAN
    )                                           AS same_pfam_family
FROM {{ source('ml', 'fact_protein_neighbor') }} n
INNER JOIN undrugged_candidates u
    ON n.uniprot_accession = u.uniprot_accession
INNER JOIN drugged_neighbors dn
    ON n.neighbor_accession = dn.uniprot_accession
WHERE n.similarity >= 0.85
  AND u.uniprot_accession <> dn.uniprot_accession
