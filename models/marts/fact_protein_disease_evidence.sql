{{ config(materialized='table') }}

-- Channel-decomposed Open Targets gene-disease evidence scores per (protein, disease).
-- Strictly separates human germline genetics, somatic cancer genetics, known drugs,
-- functional CRISPR screens, animal models (IMPC), bulk RNA expression, literature,
-- and curated Reactome pathways, pruned to pairs meeting the >= 0.1 overall_score floor.

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
qualified_pairs AS (
    SELECT uniprot_accession, efo_id
    FROM {{ ref('fact_protein_disease') }}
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
                    'gene2phenotype'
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
                WHEN a.datasource_id IN ('crispr', 'crispr_screen')
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS functional_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id = 'impc'
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS animal_model_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id = 'expression_atlas'
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS rna_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id IN ('europepmc', 'uniprot_literature')
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS literature_score,
    CAST(
        MAX(
            CASE
                WHEN a.datasource_id = 'reactome'
                THEN a.association_score
            END
        ) AS DECIMAL(10, 6)
    ) AS pathway_score
FROM {{ ref('stg_ot_associations_datasource') }} a
INNER JOIN targets t
    ON a.ensembl_gene_id = t.ensembl_gene_id
INNER JOIN qualified_pairs qp
    ON t.uniprot_accession = qp.uniprot_accession
   AND a.efo_id = qp.efo_id
GROUP BY t.uniprot_accession, a.efo_id
