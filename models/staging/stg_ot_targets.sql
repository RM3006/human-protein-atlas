-- Open Targets target metadata (v26.03).
-- Extracts UniProt Swiss-Prot accession, SM/AB tractability flags, and safety liabilities.

SELECT
    id                                                                  AS ensembl_gene_id,
    approvedSymbol                                                      AS gene_symbol,
    approvedName                                                        AS gene_name,
    list_filter(proteinIds, x -> x.source = 'uniprot_swissprot')[1].id  AS uniprot_accession,
    COALESCE(len(list_filter(tractability, x -> x.modality = 'SM' AND x.value = TRUE)) > 0, FALSE) AS is_druggable_sm,
    COALESCE(len(list_filter(tractability, x -> x.modality = 'AB' AND x.value = TRUE)) > 0, FALSE) AS is_druggable_ab,
    COALESCE(len(safetyLiabilities) > 0, FALSE)                         AS has_safety_liability
FROM {{ source('bronze', 'ot_targets') }}
