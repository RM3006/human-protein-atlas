-- Real-data quality gate: fact_variant grain uniqueness and residue parity check.
{{ config(tags=['real_data']) }}

SELECT
    v.uniprot_accession,
    v.protein_pos,
    v.ref_aa,
    v.alt_aa,
    COUNT(*) AS n_rows
FROM {{ ref('fact_variant') }} v
INNER JOIN {{ ref('dim_protein') }} p
    ON v.uniprot_accession = p.uniprot_accession
GROUP BY 1, 2, 3, 4, p.sequence
HAVING COUNT(*) > 1
    OR SUBSTRING(p.sequence, v.protein_pos, 1) <> v.ref_aa
