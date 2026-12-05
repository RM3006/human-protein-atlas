{{ config(materialized='table') }}

-- Protein dimension: one row per reviewed human protein.
-- Enriches every protein with ChEMBL target ID, gnomAD v4 constraint, tiered Open Targets
-- modality tractability and safety flags, HPA quantitative Tau specificity (with >= 1.0 nTPM
-- detection floor and vital-organ flagging), coarse subcellular compartment, and PDB count.

WITH uniprot AS (
    SELECT * FROM {{ ref('stg_uniprot') }}
),
hpa AS (
    SELECT * FROM {{ ref('stg_hpa') }}
),
editorial AS (
    -- chr(65533) = U+FFFD replacement character introduced by dbt-duckdb CSV seed loading.
    SELECT
        uniprot_accession,
        REPLACE(tagline,           chr(65533), chr(8212)) AS tagline,
        REPLACE(function_friendly, chr(65533), chr(8212)) AS function_friendly,
        is_curated
    FROM {{ ref('dim_protein_editorial') }}
),
llm AS (
    SELECT * FROM {{ ref('stg_llm_rewrites') }}
),
chembl_t AS (
    SELECT * FROM {{ ref('stg_chembl_targets') }}
),
ot_targets_map AS (
    SELECT
        ensembl_gene_id,
        uniprot_accession,
        sm_tractability_tier,
        ab_tractability_tier,
        has_protac_tractability,
        has_other_clinical_modality,
        is_druggable_sm,
        is_druggable_ab,
        has_safety_liability
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
ot_protein_flags AS (
    SELECT
        uniprot_accession,
        ARG_MIN(
            sm_tractability_tier,
            CASE sm_tractability_tier
                WHEN 'Clinical Precedence'  THEN 1
                WHEN 'Discovery Precedence' THEN 2
                WHEN 'Predicted Tractable'  THEN 3
                ELSE 4
            END
        )                                AS sm_tractability_tier,
        ARG_MIN(
            ab_tractability_tier,
            CASE ab_tractability_tier
                WHEN 'Clinical Precedence'                  THEN 1
                WHEN 'Predicted High-Conf Surface/Secreted' THEN 2
                WHEN 'Predicted Med/Low-Conf'               THEN 3
                ELSE 4
            END
        )                                AS ab_tractability_tier,
        BOOL_OR(has_protac_tractability) AS has_protac_tractability,
        BOOL_OR(has_other_clinical_modality) AS has_other_clinical_modality,
        BOOL_OR(is_druggable_sm)         AS is_druggable_sm,
        BOOL_OR(is_druggable_ab)         AS is_druggable_ab,
        BOOL_OR(has_safety_liability)    AS has_safety_liability
    FROM ot_targets_map
    GROUP BY uniprot_accession
),
gnomad_protein AS (
    SELECT
        t.uniprot_accession,
        MIN(g.loeuf_score) AS loeuf_score,
        MAX(g.pli_score)   AS pli_score,
        MAX(g.mis_z_score) AS mis_z_score
    FROM ot_targets_map t
    INNER JOIN {{ ref('stg_gnomad') }} g
        ON t.ensembl_gene_id = g.ensembl_gene_id
    GROUP BY t.uniprot_accession
),
tissue_per_protein AS (
    SELECT
        t.uniprot_accession,
        ht.tissue_name,
        MAX(ht.ntpm) AS ntpm
    FROM {{ ref('stg_hpa_tissue') }} ht
    INNER JOIN ot_targets_map t
        ON ht.ensembl_gene_id = t.ensembl_gene_id
    GROUP BY t.uniprot_accession, ht.tissue_name
),
tissue_log AS (
    SELECT
        uniprot_accession,
        tissue_name,
        ntpm,
        LN(1.0 + GREATEST(ntpm, 0.0)) / LN(2.0) AS log2_ntpm,
        MAX(LN(1.0 + GREATEST(ntpm, 0.0)) / LN(2.0)) OVER (PARTITION BY uniprot_accession) AS max_log2,
        COUNT(*) OVER (PARTITION BY uniprot_accession) AS n_tissues,
        ROW_NUMBER() OVER (PARTITION BY uniprot_accession ORDER BY ntpm DESC, tissue_name ASC) AS tissue_rank
    FROM tissue_per_protein
),
tissue_summary AS (
    SELECT
        uniprot_accession,
        CAST(MAX(ntpm) AS DOUBLE) AS max_tissue_ntpm,
        CASE
            WHEN MAX(ntpm) >= 1.0 AND MAX(max_log2) > 0 AND MAX(n_tissues) > 1
            THEN CAST(SUM(1.0 - (log2_ntpm / max_log2)) / (MAX(n_tissues) - 1) AS DOUBLE)
            ELSE NULL
        END AS tissue_specificity_tau,
        CASE
            WHEN MAX(ntpm) >= 1.0 THEN ARG_MIN(tissue_name, tissue_rank)
            ELSE NULL
        END AS top_tissue
    FROM tissue_log
    GROUP BY uniprot_accession
),
class_tokens AS (
    SELECT
        h.uniprot_accession,
        TRIM(UNNEST(string_split(h.protein_class, ','))) AS tok
    FROM hpa h
    WHERE h.protein_class IS NOT NULL AND h.protein_class <> ''
),
family AS (
    SELECT
        ct.uniprot_accession,
        ARG_MIN(m.family_group, m.priority) AS family_group
    FROM class_tokens ct
    JOIN {{ ref('family_group_map') }} m ON ct.tok = m.protein_class_token
    GROUP BY ct.uniprot_accession
)

SELECT
    u.uniprot_accession,
    u.gene_symbol,
    u.protein_name,
    u.sequence_length,
    u.sequence,
    u.pfam_id,
    COALESCE(u.function_raw, 'No information available')                                    AS function_raw,
    COALESCE(editorial.function_friendly, llm.function_friendly, u.function_raw, 'No information available') AS function_friendly,
    COALESCE(editorial.tagline, llm.tagline, 'No information available')                      AS tagline,
    editorial.uniprot_accession IS NOT NULL                                                  AS is_curated,
    u.ensembl_gene_id,
    u.string_protein_id,
    ct.chembl_target_id,
    CAST(u.pdb_count AS INTEGER)                                                             AS pdb_count,
    (u.pdb_count > 0)                                                                        AS has_experimental_structure,
    gn.loeuf_score,
    gn.pli_score,
    gn.mis_z_score,
    COALESCE(ot.sm_tractability_tier, 'None')                                                AS sm_tractability_tier,
    COALESCE(ot.ab_tractability_tier, 'None')                                                AS ab_tractability_tier,
    COALESCE(ot.has_protac_tractability, FALSE)                                              AS has_protac_tractability,
    COALESCE(ot.has_other_clinical_modality, FALSE)                                          AS has_other_clinical_modality,
    COALESCE(ot.is_druggable_sm, FALSE)                                                      AS is_druggable_sm,
    COALESCE(ot.is_druggable_ab, FALSE)                                                      AS is_druggable_ab,
    COALESCE(ot.has_safety_liability, FALSE)                                                 AS has_safety_liability,
    ts.max_tissue_ntpm,
    ts.tissue_specificity_tau,
    ts.top_tissue,
    COALESCE(
        ts.top_tissue IN (
            'heart muscle', 'liver', 'kidney', 'bone marrow',
            'brain', 'cerebral cortex', 'cerebellum', 'hippocampal formation',
            'basal ganglia', 'amygdala', 'thalamus', 'hypothalamus',
            'midbrain', 'pons', 'medulla oblongata', 'spinal cord',
            'choroid plexus', 'white matter'
        ),
        FALSE
    )                                                                                        AS is_vital_organ_top_tissue,
    h.rna_tissue_specificity                                                                 AS tissue_specificity,
    h.rna_tissue_distribution                                                                AS tissue_distribution,
    h.protein_class,
    h.subcellular_location,
    CASE
        WHEN h.subcellular_location ILIKE '%Plasma membrane%'
            THEN 'Plasma membrane'
        WHEN h.protein_class ILIKE '%Predicted secreted proteins%'
          OR h.subcellular_location ILIKE '%Secreted%'
            THEN 'Secreted'
        WHEN h.subcellular_location ILIKE '%Nucleoplasm%'
          OR h.subcellular_location ILIKE '%Nucleoli%'
          OR h.subcellular_location ILIKE '%Nuclear%'
            THEN 'Nuclear'
        WHEN h.subcellular_location IS NOT NULL AND TRIM(h.subcellular_location) <> ''
            THEN 'Intracellular'
        WHEN h.protein_class ILIKE '%Predicted membrane proteins%'
            THEN 'Membrane (unlocalized)'
        ELSE 'Unknown'
    END                                                                                      AS subcellular_compartment,
    COALESCE(fam.family_group, 'Unclassified')                                               AS family_group,
    CURRENT_TIMESTAMP                                                                        AS updated_at
FROM uniprot u
LEFT JOIN hpa h               ON u.uniprot_accession = h.uniprot_accession
LEFT JOIN editorial           ON u.uniprot_accession = editorial.uniprot_accession
LEFT JOIN llm                 ON u.uniprot_accession = llm.uniprot_accession
LEFT JOIN chembl_t ct         ON u.uniprot_accession = ct.uniprot_accession
LEFT JOIN ot_protein_flags ot ON u.uniprot_accession = ot.uniprot_accession
LEFT JOIN gnomad_protein gn   ON u.uniprot_accession = gn.uniprot_accession
LEFT JOIN tissue_summary ts   ON u.uniprot_accession = ts.uniprot_accession
LEFT JOIN family fam          ON u.uniprot_accession = fam.uniprot_accession
