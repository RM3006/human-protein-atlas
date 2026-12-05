{{ config(materialized='table') }}

-- Pre-joined serving mart for Target Discovery and prioritization.
-- Grain: ONE row per (uniprot_accession, efo_id) with true uncapped counts.

WITH partner_counts AS (
    SELECT accession AS uniprot_accession, COUNT(*) AS total_partners
    FROM (
        SELECT uniprot_a AS accession FROM {{ ref('fact_interaction') }}
        UNION ALL
        SELECT uniprot_b AS accession FROM {{ ref('fact_interaction') }}
    )
    GROUP BY accession
),
disease_counts AS (
    SELECT uniprot_accession, COUNT(*) AS total_diseases
    FROM {{ ref('fact_protein_disease') }}
    GROUP BY uniprot_accession
),
drug_summary AS (
    SELECT
        fdt.uniprot_accession,
        COUNT(DISTINCT fdt.chembl_id)                                     AS total_drugs_any_phase,
        COUNT(DISTINCT CASE WHEN d.max_phase >= 3 THEN fdt.chembl_id END) AS total_drugs_phase3plus,
        MAX(d.max_phase)                                                  AS max_drug_phase
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    GROUP BY fdt.uniprot_accession
),
top_drug_action AS (
    SELECT
        uniprot_accession,
        action_type AS top_action_type
    FROM (
        SELECT
            fdt.uniprot_accession,
            fdt.action_type,
            ROW_NUMBER() OVER (
                PARTITION BY fdt.uniprot_accession
                ORDER BY
                    COALESCE(d.max_phase, -1) DESC,
                    CASE WHEN fdt.action_type IS NOT NULL THEN 0 ELSE 1 END ASC,
                    fdt.chembl_id ASC,
                    fdt.action_type ASC
            ) AS rn
        FROM {{ ref('fact_drug_target_disease') }} fdt
        INNER JOIN {{ ref('dim_drug') }} d
            ON fdt.chembl_id = d.chembl_id
    )
    WHERE rn = 1
),
drugged_targets AS (
    SELECT DISTINCT fdt.uniprot_accession
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    WHERE d.max_phase >= 3
),
nearest_drugged AS (
    SELECT
        n.uniprot_accession,
        CAST(MAX(n.similarity) AS DOUBLE) AS nearest_drugged_neighbor_sim
    FROM {{ source('ml', 'fact_protein_neighbor') }} n
    INNER JOIN drugged_targets dt
        ON n.neighbor_accession = dt.uniprot_accession
    GROUP BY n.uniprot_accession
),
protein_metrics AS (
    SELECT
        p.uniprot_accession,
        p.gene_symbol,
        p.protein_name,
        p.family_group,
        p.chembl_target_id,
        p.pdb_count,
        p.has_experimental_structure,
        p.loeuf_score,
        p.pli_score,
        p.max_tissue_ntpm,
        p.tissue_specificity_tau,
        p.top_tissue,
        p.is_vital_organ_top_tissue,
        p.subcellular_compartment,
        p.sm_tractability_tier,
        p.ab_tractability_tier,
        p.has_protac_tractability,
        p.has_other_clinical_modality,
        p.is_druggable_sm,
        p.is_druggable_ab,
        p.has_safety_liability,
        CAST(COALESCE(pc.total_partners, 0) AS INTEGER)         AS total_partners,
        CAST(COALESCE(dc.total_diseases, 0) AS INTEGER)         AS total_diseases,
        CAST(COALESCE(ds.total_drugs_any_phase, 0) AS INTEGER)  AS total_drugs_any_phase,
        CAST(COALESCE(ds.total_drugs_phase3plus, 0) AS INTEGER) AS total_drugs_phase3plus,
        CAST(ds.max_drug_phase AS SMALLINT)                     AS max_drug_phase,
        tda.top_action_type,
        nd.nearest_drugged_neighbor_sim
    FROM {{ ref('dim_protein') }} p
    LEFT JOIN partner_counts pc   ON p.uniprot_accession = pc.uniprot_accession
    LEFT JOIN disease_counts dc   ON p.uniprot_accession = dc.uniprot_accession
    LEFT JOIN drug_summary ds     ON p.uniprot_accession = ds.uniprot_accession
    LEFT JOIN top_drug_action tda ON p.uniprot_accession = tda.uniprot_accession
    LEFT JOIN nearest_drugged nd  ON p.uniprot_accession = nd.uniprot_accession
)

SELECT
    pm.uniprot_accession,
    pm.gene_symbol,
    pm.protein_name,
    pm.family_group,
    pd.efo_id,
    dd.disease_name,
    dd.therapeutic_area,
    dd.therapeutic_areas,
    pd.overall_score,
    ev.genetic_score,
    ev.somatic_score,
    ev.known_drug_score,
    ev.functional_score,
    ev.animal_model_score,
    ev.rna_score,
    ev.literature_score,
    ev.pathway_score,
    pm.chembl_target_id,
    pm.pdb_count,
    pm.has_experimental_structure,
    pm.loeuf_score,
    pm.pli_score,
    pm.max_tissue_ntpm,
    pm.tissue_specificity_tau,
    pm.top_tissue,
    pm.is_vital_organ_top_tissue,
    pm.subcellular_compartment,
    pm.sm_tractability_tier,
    pm.ab_tractability_tier,
    pm.has_protac_tractability,
    pm.has_other_clinical_modality,
    pm.is_druggable_sm,
    pm.is_druggable_ab,
    pm.has_safety_liability,
    pm.total_partners,
    pm.total_diseases,
    pm.total_drugs_any_phase,
    pm.total_drugs_phase3plus,
    pm.max_drug_phase,
    pm.top_action_type,
    pm.nearest_drugged_neighbor_sim
FROM {{ ref('fact_protein_disease') }} pd
INNER JOIN protein_metrics pm
    ON pd.uniprot_accession = pm.uniprot_accession
INNER JOIN {{ ref('dim_disease') }} dd
    ON pd.efo_id = dd.efo_id
LEFT JOIN {{ ref('fact_protein_disease_evidence') }} ev
    ON pd.uniprot_accession = ev.uniprot_accession
   AND pd.efo_id = ev.efo_id
