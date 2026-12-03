-- HPA consensus RNA tissue expression (nTPM across organs).

SELECT
    ensembl_gene_id,
    gene_symbol,
    tissue_name,
    CAST(ntpm AS DOUBLE) AS ntpm
FROM {{ source('bronze', 'hpa_tissue_consensus') }}
WHERE ensembl_gene_id IS NOT NULL
  AND tissue_name IS NOT NULL
