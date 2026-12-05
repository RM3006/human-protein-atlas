-- UniProt Swiss-Prot reviewed human proteins.
-- Exposes primary Pfam plus full pfam_ids array and experimental PDB structure count.
-- Source: bronze.uniprot (Iceberg / R2 Data Catalog)

SELECT
    primary_accession                      AS uniprot_accession,
    gene_symbol,
    protein_name,
    sequence_length,
    sequence,
    function_raw,
    pfam_ids[1]                            AS pfam_id,
    pfam_ids,
    ensembl_gene_ids[1]                    AS ensembl_gene_id,
    string_ids[1]                          AS string_protein_id,
    COALESCE(CAST(pdb_count AS INTEGER), 0) AS pdb_count
FROM {{ source('bronze', 'uniprot') }}
