{{ config(materialized='table') }}

-- Release tracker mart comparing consecutive Open Targets releases:
--   1. disease_evidence_shift: consecutive release pairs where |score_new - score_old| >= 0.15
--   2. drug_phase_change: consecutive SAME-schema_epoch release pairs only (never diffing
--      known_drug 25.09 against clinical_target 26.03) where phase_new <> phase_old.

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
assoc_by_release AS (
    SELECT
        h.release_version,
        t.uniprot_accession,
        h.efo_id,
        CAST(MAX(h.overall_score) AS DOUBLE) AS overall_score
    FROM {{ ref('stg_ot_associations_history') }} h
    INNER JOIN targets t
        ON h.ensembl_gene_id = t.ensembl_gene_id
    INNER JOIN {{ ref('dim_protein') }} p
        ON t.uniprot_accession = p.uniprot_accession
    INNER JOIN {{ ref('dim_disease') }} d
        ON h.efo_id = d.efo_id
    GROUP BY h.release_version, t.uniprot_accession, h.efo_id
),
assoc_release_pairs AS (
    SELECT
        LAG(release_version) OVER (ORDER BY release_version ASC) AS release_from,
        release_version                                          AS release_to
    FROM (SELECT DISTINCT release_version FROM assoc_by_release)
),
disease_shifts AS (
    SELECT
        CAST('disease_evidence_shift' AS VARCHAR) AS diff_type,
        CAST(rp.release_from AS VARCHAR)          AS release_from,
        CAST(rp.release_to AS VARCHAR)            AS release_to,
        CAST('overall_direct' AS VARCHAR)         AS schema_epoch,
        CAST(a_new.uniprot_accession AS VARCHAR)  AS uniprot_accession,
        CAST(p.gene_symbol AS VARCHAR)            AS gene_symbol,
        CAST(a_new.efo_id AS VARCHAR)             AS efo_id,
        CAST(dd.disease_name AS VARCHAR)          AS disease_name,
        CAST(dd.therapeutic_area AS VARCHAR)      AS therapeutic_area,
        CAST(NULL AS VARCHAR)                     AS chembl_id,
        CAST(NULL AS VARCHAR)                     AS drug_name,
        CAST(a_old.overall_score AS DOUBLE)       AS score_old,
        CAST(a_new.overall_score AS DOUBLE)       AS score_new,
        CAST(a_new.overall_score - a_old.overall_score AS DOUBLE) AS score_delta,
        CAST(NULL AS SMALLINT)                    AS phase_old,
        CAST(NULL AS SMALLINT)                    AS phase_new,
        CAST(
            CASE
                WHEN a_new.overall_score > a_old.overall_score THEN 'Evidence Increased'
                ELSE 'Evidence Decreased'
            END AS VARCHAR
        )                                         AS change_label
    FROM assoc_release_pairs rp
    INNER JOIN assoc_by_release a_old
        ON a_old.release_version = rp.release_from
    INNER JOIN assoc_by_release a_new
        ON a_new.release_version = rp.release_to
       AND a_new.uniprot_accession = a_old.uniprot_accession
       AND a_new.efo_id = a_old.efo_id
    INNER JOIN {{ ref('dim_protein') }} p
        ON a_new.uniprot_accession = p.uniprot_accession
    INNER JOIN {{ ref('dim_disease') }} dd
        ON a_new.efo_id = dd.efo_id
    WHERE rp.release_from IS NOT NULL
      AND ABS(a_new.overall_score - a_old.overall_score) >= 0.15
),
drug_by_release AS (
    SELECT
        h.schema_epoch,
        h.release_version,
        h.chembl_id,
        t.uniprot_accession,
        CAST(MAX(h.max_phase) AS SMALLINT) AS max_phase
    FROM {{ ref('stg_ot_drug_phase_history') }} h
    INNER JOIN targets t
        ON h.ensembl_gene_id = t.ensembl_gene_id
    INNER JOIN {{ ref('dim_protein') }} p
        ON t.uniprot_accession = p.uniprot_accession
    WHERE h.max_phase IS NOT NULL
    GROUP BY h.schema_epoch, h.release_version, h.chembl_id, t.uniprot_accession
),
drug_release_pairs AS (
    SELECT
        schema_epoch,
        LAG(release_version) OVER (
            PARTITION BY schema_epoch
            ORDER BY release_version ASC
        )               AS release_from,
        release_version AS release_to
    FROM (SELECT DISTINCT schema_epoch, release_version FROM drug_by_release)
),
drug_changes AS (
    SELECT
        CAST('drug_phase_change' AS VARCHAR)      AS diff_type,
        CAST(rp.release_from AS VARCHAR)          AS release_from,
        CAST(rp.release_to AS VARCHAR)            AS release_to,
        CAST(rp.schema_epoch AS VARCHAR)          AS schema_epoch,
        CAST(d_new.uniprot_accession AS VARCHAR)  AS uniprot_accession,
        CAST(p.gene_symbol AS VARCHAR)            AS gene_symbol,
        CAST(NULL AS VARCHAR)                     AS efo_id,
        CAST(NULL AS VARCHAR)                     AS disease_name,
        CAST(NULL AS VARCHAR)                     AS therapeutic_area,
        CAST(d_new.chembl_id AS VARCHAR)          AS chembl_id,
        CAST(dm.drug_name AS VARCHAR)             AS drug_name,
        CAST(NULL AS DOUBLE)                      AS score_old,
        CAST(NULL AS DOUBLE)                      AS score_new,
        CAST(NULL AS DOUBLE)                      AS score_delta,
        CAST(d_old.max_phase AS SMALLINT)         AS phase_old,
        CAST(d_new.max_phase AS SMALLINT)         AS phase_new,
        CAST(
            CASE
                WHEN d_new.max_phase > d_old.max_phase THEN 'Phase Advanced'
                ELSE 'Phase Reduced'
            END AS VARCHAR
        )                                         AS change_label
    FROM drug_release_pairs rp
    INNER JOIN drug_by_release d_old
        ON d_old.schema_epoch = rp.schema_epoch
       AND d_old.release_version = rp.release_from
    INNER JOIN drug_by_release d_new
        ON d_new.schema_epoch = rp.schema_epoch
       AND d_new.release_version = rp.release_to
       AND d_new.chembl_id = d_old.chembl_id
       AND d_new.uniprot_accession = d_old.uniprot_accession
    INNER JOIN {{ ref('dim_protein') }} p
        ON d_new.uniprot_accession = p.uniprot_accession
    LEFT JOIN {{ ref('dim_drug') }} dm
        ON d_new.chembl_id = dm.chembl_id
    WHERE rp.release_from IS NOT NULL
      AND d_new.max_phase <> d_old.max_phase
)

SELECT * FROM disease_shifts
UNION ALL
SELECT * FROM drug_changes
