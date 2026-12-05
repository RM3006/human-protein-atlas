{{ config(materialized='table') }}

-- Pre-joined Proteome Atlas UMAP serving mart (one row per protein).
-- Carries dynamic Color-By attributes and true uncapped counts.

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
        COUNT(DISTINCT CASE WHEN d.max_phase >= 3 THEN fdt.chembl_id END) AS total_drugs_phase3plus,
        MAX(d.max_phase)                                                  AS max_drug_phase
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    GROUP BY fdt.uniprot_accession
),
top_pathway AS (
    SELECT
        uniprot_accession,
        ARG_MIN(top_level_pathway_name, top_level_reactome_id) AS top_pathway_name
    FROM {{ ref('fact_pathway_membership') }}
    WHERE top_level_pathway_name IS NOT NULL
      AND top_level_reactome_id IS NOT NULL
    GROUP BY uniprot_accession
)

SELECT
    p.uniprot_accession,
    p.gene_symbol,
    p.protein_name,
    p.family_group,
    CAST(e.umap_x AS DOUBLE)                                AS umap_x,
    CAST(e.umap_y AS DOUBLE)                                AS umap_y,
    COALESCE(e.was_truncated, FALSE)                        AS was_truncated,
    p.pdb_count,
    p.loeuf_score,
    p.pli_score,
    p.max_tissue_ntpm,
    p.tissue_specificity_tau,
    p.top_tissue,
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
    CAST(COALESCE(ds.total_drugs_phase3plus, 0) AS INTEGER) AS total_drugs_phase3plus,
    CAST(ds.max_drug_phase AS SMALLINT)                     AS max_drug_phase,
    tp.top_pathway_name
FROM {{ ref('dim_protein') }} p
INNER JOIN {{ source('ml', 'fact_embedding') }} e
    ON p.uniprot_accession = e.uniprot_accession
LEFT JOIN partner_counts pc ON p.uniprot_accession = pc.uniprot_accession
LEFT JOIN disease_counts dc ON p.uniprot_accession = dc.uniprot_accession
LEFT JOIN drug_summary ds   ON p.uniprot_accession = ds.uniprot_accession
LEFT JOIN top_pathway tp    ON p.uniprot_accession = tp.uniprot_accession
