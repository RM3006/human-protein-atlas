{{ config(materialized='table') }}

-- Channel-decomposed Open Targets gene-disease evidence scores per (protein, disease).
-- Splits genetic, somatic, known-drug, literature, and RNA/functional channels.

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
),
diseases AS (
    SELECT efo_id FROM {{ ref('dim_disease') }}
)

SELECT
    t.uniprot_accession,
    a.efo_id,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id IN (
                    'gwas_credible_sets', 'eva', 'clingen', 'gene_burden',
                    'genomics_england', 'orphanet', 'uniprot_variants',
                    'gene2phenotype', 'uniprot_literature', 'impc'
                ) THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS genetic_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id IN (
                    'eva_somatic', 'cancer_gene_census', 'intogen', 'cancer_biomarkers'
                ) THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS somatic_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id IN ('clinical_precedence', 'chembl')
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS known_drug_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id = 'europepmc'
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS literature_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id IN ('expression_atlas', 'crispr', 'crispr_screen')
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS rna_score
FROM {{ ref('stg_ot_associations_datasource') }} a
INNER JOIN targets t
    ON a.ensembl_gene_id = t.ensembl_gene_id
INNER JOIN proteins p
    ON t.uniprot_accession = p.uniprot_accession
INNER JOIN diseases d
    ON a.efo_id = d.efo_id
GROUP BY t.uniprot_accession, a.efo_id
