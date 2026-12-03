-- gnomAD v4.1 human gene constraint metrics (LOEUF, pLI, mis_z).

SELECT
    ensembl_gene_id,
    gene_symbol,
    CAST(loeuf_score AS DOUBLE) AS loeuf_score,
    CAST(pli_score AS DOUBLE)   AS pli_score,
    CAST(mis_z_score AS DOUBLE) AS mis_z_score
FROM {{ source('bronze', 'gnomad') }}
WHERE ensembl_gene_id IS NOT NULL
