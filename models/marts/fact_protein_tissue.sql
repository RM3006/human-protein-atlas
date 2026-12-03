{{ config(materialized='table') }}

-- Quantitative organ RNA expression (nTPM) per (protein, tissue) from HPA consensus.
-- Grain: ONE row per (uniprot_accession, tissue_name).

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
),
proteins AS (
    SELECT uniprot_accession FROM {{ ref('dim_protein') }}
),
agg AS (
    SELECT
        t.uniprot_accession,
        ht.tissue_name,
        MAX(ht.ntpm) AS ntpm
    FROM {{ ref('stg_hpa_tissue') }} ht
    INNER JOIN targets t
        ON ht.ensembl_gene_id = t.ensembl_gene_id
    INNER JOIN proteins p
        ON t.uniprot_accession = p.uniprot_accession
    GROUP BY t.uniprot_accession, ht.tissue_name
)

SELECT
    uniprot_accession,
    tissue_name,
    ntpm,
    CAST(
        ROW_NUMBER() OVER (
            PARTITION BY uniprot_accession
            ORDER BY ntpm DESC, tissue_name ASC
        ) AS INTEGER
    ) AS tissue_rank
FROM agg
