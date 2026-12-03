{{ config(materialized='table') }}

-- Drug-target-disease triples from Open Targets clinical_target (v26.03),
-- enriched with mechanism_of_action and action_type from drug_mechanism_of_action.

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
),
drugs_known AS (
    SELECT chembl_id FROM {{ ref('dim_drug') }}
),
moa_agg AS (
    SELECT
        chembl_id,
        ensembl_gene_id,
        ARG_MIN(mechanism_of_action, mechanism_of_action) AS mechanism_of_action,
        ARG_MIN(action_type, action_type)                 AS action_type
    FROM {{ ref('stg_ot_drug_moa') }}
    GROUP BY chembl_id, ensembl_gene_id
),
drugs_exploded AS (
    SELECT
        chembl_id,
        ensembl_gene_id,
        UNNEST(disease_ids).diseaseId AS efo_id
    FROM {{ ref('stg_ot_drugs') }}
    WHERE disease_ids IS NOT NULL
),
joined AS (
    SELECT
        de.chembl_id,
        t.uniprot_accession,
        de.efo_id,
        ARG_MIN(m.mechanism_of_action, m.mechanism_of_action) AS mechanism_of_action,
        ARG_MIN(m.action_type, m.action_type)                 AS action_type
    FROM drugs_exploded de
    INNER JOIN targets t
        ON de.ensembl_gene_id = t.ensembl_gene_id
    INNER JOIN proteins p
        ON t.uniprot_accession = p.uniprot_accession
    INNER JOIN drugs_known dk
        ON de.chembl_id = dk.chembl_id
    LEFT JOIN moa_agg m
        ON de.chembl_id = m.chembl_id
       AND de.ensembl_gene_id = m.ensembl_gene_id
    GROUP BY de.chembl_id, t.uniprot_accession, de.efo_id
)

SELECT
    chembl_id,
    uniprot_accession,
    efo_id,
    mechanism_of_action,
    action_type
FROM joined
