{{ config(materialized='table') }}

-- ESM-2 druggability transfer hypotheses: undrugged or early-clinical, genetically
-- supported disease targets sharing whitened ESM-2 similarity and at least one shared
-- Pfam domain with a Phase 3+/approved non-withdrawn small-molecule target.
-- Threshold calibrated on whitened ESM-2 embeddings (all-but-the-top PCs=3):
-- live quantiles p10=0.4410, p50=0.6280, p90=0.8897; raw same-Pfam precision@0.70 = 77.83%
-- (n=125,917), @0.75 = 85.98% (n=93,289), @0.80 = 91.84% (n=68,729). Combined with
-- same_pfam_family = TRUE and small-molecule non-withdrawn Phase 3+ filter.
-- Grain: ONE row per (undrugged_accession, drugged_neighbor_accession).

WITH candidate_drug_status AS (
    SELECT
        fdt.uniprot_accession,
        COUNT(DISTINCT CASE WHEN d.max_phase >= 3 THEN fdt.chembl_id END) AS total_drugs_phase3plus,
        MAX(d.max_phase)                                                  AS max_drug_phase
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    GROUP BY fdt.uniprot_accession
),
drug_target_potency AS (
    SELECT
        chembl_id,
        uniprot_accession,
        median_pchembl                             AS drug_pchembl,
        standard_type || ' (' || assay_type || ')' AS drug_pchembl_type
    FROM (
        SELECT
            chembl_id,
            uniprot_accession,
            standard_type,
            assay_type,
            median_pchembl,
            ROW_NUMBER() OVER (
                PARTITION BY chembl_id, uniprot_accession
                ORDER BY
                    CASE WHEN assay_type = 'B' THEN 0 ELSE 1 END ASC,
                    median_pchembl DESC,
                    CASE standard_type
                        WHEN 'Ki'   THEN 1
                        WHEN 'Kd'   THEN 2
                        WHEN 'IC50' THEN 3
                        WHEN 'EC50' THEN 4
                        ELSE 5
                    END ASC
            ) AS pot_rn
        FROM {{ ref('fact_bioactivity') }}
    )
    WHERE pot_rn = 1
),
sm_drugged_pairs AS (
    SELECT
        fdt.uniprot_accession,
        fdt.chembl_id,
        d.drug_name,
        d.max_phase,
        d.modality,
        MIN(fdt.mechanism_of_action) AS mechanism_of_action,
        MIN(fdt.action_type)         AS action_type,
        MAX(dtp.drug_pchembl)        AS drug_pchembl,
        MAX(dtp.drug_pchembl_type)   AS drug_pchembl_type
    FROM {{ ref('fact_drug_target_disease') }} fdt
    INNER JOIN {{ ref('dim_drug') }} d
        ON fdt.chembl_id = d.chembl_id
    LEFT JOIN drug_target_potency dtp
        ON fdt.chembl_id = dtp.chembl_id
       AND fdt.uniprot_accession = dtp.uniprot_accession
    WHERE d.modality = 'Small molecule'
      AND d.max_phase >= 3
      AND NOT COALESCE(d.has_been_withdrawn, FALSE)
    GROUP BY
        fdt.uniprot_accession,
        fdt.chembl_id,
        d.drug_name,
        d.max_phase,
        d.modality
),
sm_drugged_ranked AS (
    SELECT
        uniprot_accession,
        chembl_id,
        drug_name,
        max_phase,
        modality,
        mechanism_of_action,
        action_type,
        drug_pchembl,
        drug_pchembl_type,
        COUNT(*) OVER (PARTITION BY uniprot_accession) AS neighbor_drug_count,
        ROW_NUMBER() OVER (
            PARTITION BY uniprot_accession
            ORDER BY max_phase DESC, COALESCE(drug_pchembl, -1.0) DESC, chembl_id ASC
        ) AS rep_rn
    FROM sm_drugged_pairs
),
top_disease_per_protein AS (
    SELECT
        pd.uniprot_accession,
        pd.efo_id                                        AS top_efo_id,
        dd.disease_name                                  AS top_disease_name,
        dd.therapeutic_area                              AS top_therapeutic_area,
        CAST(pd.overall_score AS DOUBLE)                 AS max_overall_score,
        CAST(COALESCE(ev.genetic_score, 0.0) AS DOUBLE)  AS max_genetic_score,
        CAST(COALESCE(ev.somatic_score, 0.0) AS DOUBLE)  AS max_somatic_score,
        ROW_NUMBER() OVER (
            PARTITION BY pd.uniprot_accession
            ORDER BY
                (COALESCE(ev.genetic_score, 0.0) + COALESCE(ev.somatic_score, 0.0)) DESC,
                pd.overall_score DESC,
                pd.efo_id ASC
        ) AS disease_rn
    FROM {{ ref('fact_protein_disease') }} pd
    INNER JOIN {{ ref('dim_disease') }} dd
        ON pd.efo_id = dd.efo_id
    INNER JOIN {{ ref('fact_protein_disease_evidence') }} ev
        ON pd.uniprot_accession = ev.uniprot_accession
       AND pd.efo_id = ev.efo_id
    WHERE pd.overall_score >= 0.30
      AND (COALESCE(ev.genetic_score, 0.0) + COALESCE(ev.somatic_score, 0.0)) >= 0.10
),
uniprot_pfams AS (
    SELECT
        uniprot_accession,
        COALESCE(pfam_ids, CAST([] AS VARCHAR[])) AS pfam_ids
    FROM {{ ref('stg_uniprot') }}
),
emb_flags AS (
    SELECT
        uniprot_accession,
        COALESCE(was_truncated, FALSE) AS was_truncated
    FROM {{ source('ml', 'fact_embedding') }}
),
undrugged_candidates AS (
    SELECT
        p.uniprot_accession,
        p.gene_symbol,
        p.protein_name,
        p.family_group,
        p.pfam_id,
        up.pfam_ids,
        p.loeuf_score,
        p.pli_score,
        p.tissue_specificity_tau,
        p.top_tissue,
        p.sm_tractability_tier,
        p.subcellular_compartment,
        p.is_druggable_sm,
        p.is_druggable_ab,
        p.has_safety_liability,
        CASE
            WHEN cds.max_drug_phase IS NULL THEN 'Undrugged'
            ELSE 'Early Clinical (Ph1-2)'
        END AS candidate_clinical_status,
        COALESCE(ef.was_truncated, FALSE) AS candidate_was_truncated,
        td.top_efo_id,
        td.top_disease_name,
        td.top_therapeutic_area,
        td.max_overall_score,
        td.max_genetic_score,
        td.max_somatic_score
    FROM {{ ref('dim_protein') }} p
    INNER JOIN top_disease_per_protein td
        ON p.uniprot_accession = td.uniprot_accession
       AND td.disease_rn = 1
    LEFT JOIN candidate_drug_status cds
        ON p.uniprot_accession = cds.uniprot_accession
    LEFT JOIN uniprot_pfams up
        ON p.uniprot_accession = up.uniprot_accession
    LEFT JOIN emb_flags ef
        ON p.uniprot_accession = ef.uniprot_accession
    WHERE COALESCE(cds.total_drugs_phase3plus, 0) = 0
      AND COALESCE(cds.max_drug_phase, -1) < 3
),
drugged_neighbors AS (
    SELECT
        p.uniprot_accession,
        p.gene_symbol,
        p.protein_name,
        p.pfam_id,
        up.pfam_ids,
        COALESCE(ef.was_truncated, FALSE) AS neighbor_was_truncated,
        sdr.max_phase                     AS neighbor_max_phase,
        sdr.neighbor_drug_count,
        sdr.chembl_id                     AS neighbor_top_drug_chembl_id,
        sdr.drug_name                     AS neighbor_top_drug_name,
        sdr.modality                      AS neighbor_top_modality,
        sdr.mechanism_of_action           AS neighbor_top_moa,
        sdr.action_type                   AS neighbor_top_action_type,
        sdr.drug_pchembl                  AS neighbor_drug_pchembl,
        sdr.drug_pchembl_type             AS neighbor_drug_pchembl_type
    FROM {{ ref('dim_protein') }} p
    INNER JOIN sm_drugged_ranked sdr
        ON p.uniprot_accession = sdr.uniprot_accession
       AND sdr.rep_rn = 1
    LEFT JOIN uniprot_pfams up
        ON p.uniprot_accession = up.uniprot_accession
    LEFT JOIN emb_flags ef
        ON p.uniprot_accession = ef.uniprot_accession
),
scored_pairs AS (
    SELECT
        u.*,
        dn.uniprot_accession           AS drugged_neighbor_accession,
        dn.gene_symbol                 AS neighbor_gene_symbol,
        dn.protein_name                AS neighbor_protein_name,
        dn.pfam_id                     AS neighbor_pfam_id,
        dn.neighbor_was_truncated,
        dn.neighbor_max_phase,
        dn.neighbor_drug_count,
        dn.neighbor_top_drug_chembl_id,
        dn.neighbor_top_drug_name,
        dn.neighbor_top_modality,
        dn.neighbor_top_moa,
        dn.neighbor_top_action_type,
        dn.neighbor_drug_pchembl,
        dn.neighbor_drug_pchembl_type,
        n.similarity                   AS esm2_similarity,
        n.rank                         AS neighbor_rank,
        list_sort(
            list_distinct(
                list_intersect(
                    COALESCE(u.pfam_ids, CAST([] AS VARCHAR[])),
                    COALESCE(dn.pfam_ids, CAST([] AS VARCHAR[]))
                )
            )
        ) AS shared_pfam_ids
    FROM {{ source('ml', 'fact_protein_neighbor') }} n
    INNER JOIN undrugged_candidates u
        ON n.uniprot_accession = u.uniprot_accession
    INNER JOIN drugged_neighbors dn
        ON n.neighbor_accession = dn.uniprot_accession
    WHERE n.similarity >= 0.70
      AND u.uniprot_accession <> dn.uniprot_accession
)

SELECT
    CAST(uniprot_accession AS VARCHAR)           AS undrugged_accession,
    CAST(gene_symbol AS VARCHAR)                 AS gene_symbol,
    CAST(protein_name AS VARCHAR)                AS protein_name,
    CAST(family_group AS VARCHAR)                AS family_group,
    CAST(pfam_id AS VARCHAR)                     AS pfam_id,
    CAST(candidate_clinical_status AS VARCHAR)   AS candidate_clinical_status,
    CAST(sm_tractability_tier AS VARCHAR)        AS sm_tractability_tier,
    CAST(subcellular_compartment AS VARCHAR)     AS subcellular_compartment,
    CAST(candidate_was_truncated AS BOOLEAN)     AS candidate_was_truncated,
    CAST(loeuf_score AS DOUBLE)                  AS loeuf_score,
    CAST(pli_score AS DOUBLE)                    AS pli_score,
    CAST(tissue_specificity_tau AS DOUBLE)       AS tissue_specificity_tau,
    CAST(top_tissue AS VARCHAR)                  AS top_tissue,
    CAST(is_druggable_sm AS BOOLEAN)             AS is_druggable_sm,
    CAST(is_druggable_ab AS BOOLEAN)             AS is_druggable_ab,
    CAST(has_safety_liability AS BOOLEAN)        AS has_safety_liability,
    CAST(top_efo_id AS VARCHAR)                  AS top_efo_id,
    CAST(top_disease_name AS VARCHAR)            AS top_disease_name,
    CAST(top_therapeutic_area AS VARCHAR)        AS top_therapeutic_area,
    CAST(max_overall_score AS DOUBLE)            AS max_overall_score,
    CAST(max_genetic_score AS DOUBLE)            AS max_genetic_score,
    CAST(max_somatic_score AS DOUBLE)            AS max_somatic_score,
    CAST(drugged_neighbor_accession AS VARCHAR)  AS drugged_neighbor_accession,
    CAST(neighbor_gene_symbol AS VARCHAR)        AS neighbor_gene_symbol,
    CAST(neighbor_protein_name AS VARCHAR)       AS neighbor_protein_name,
    CAST(neighbor_pfam_id AS VARCHAR)            AS neighbor_pfam_id,
    CAST(neighbor_was_truncated AS BOOLEAN)      AS neighbor_was_truncated,
    CAST(neighbor_max_phase AS SMALLINT)         AS neighbor_max_phase,
    CAST(neighbor_drug_count AS INTEGER)         AS neighbor_drug_count,
    CAST(neighbor_top_drug_chembl_id AS VARCHAR) AS neighbor_top_drug_chembl_id,
    CAST(neighbor_top_drug_name AS VARCHAR)      AS neighbor_top_drug_name,
    CAST(neighbor_top_modality AS VARCHAR)       AS neighbor_top_modality,
    CAST(neighbor_top_moa AS VARCHAR)            AS neighbor_top_moa,
    CAST(neighbor_top_action_type AS VARCHAR)    AS neighbor_top_action_type,
    CAST(neighbor_drug_pchembl AS DOUBLE)        AS neighbor_drug_pchembl,
    CAST(neighbor_drug_pchembl_type AS VARCHAR)  AS neighbor_drug_pchembl_type,
    CAST(esm2_similarity AS DOUBLE)              AS esm2_similarity,
    CAST(neighbor_rank AS INTEGER)               AS neighbor_rank,
    shared_pfam_ids,
    CAST(len(shared_pfam_ids) > 0 AS BOOLEAN)    AS same_pfam_family
FROM scored_pairs
WHERE len(shared_pfam_ids) > 0
