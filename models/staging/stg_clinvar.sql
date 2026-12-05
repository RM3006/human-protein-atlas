-- ClinVar GRCh38 missense SNVs validated against canonical UniProt reference residues.
-- Deduplicates to one canonical row per (uniprot_accession, protein_pos, ref_aa, alt_aa).

WITH matched AS (
    SELECT
        c.variation_id,
        c.rs_id,
        c.uniprot_accession,
        c.protein_pos,
        c.ref_aa,
        c.alt_aa,
        c.clinical_label,
        c.clinical_significance_raw,
        c.review_stars,
        c.review_status,
        c.phenotype_list,
        c.refseq_transcript,
        c.hgvs_p,
        c.mapping_source,
        COUNT(DISTINCT c.clinical_label) OVER (
            PARTITION BY c.uniprot_accession, c.protein_pos, c.ref_aa, c.alt_aa
        ) AS label_count
    FROM {{ source('bronze', 'clinvar') }} c
    INNER JOIN {{ ref('stg_uniprot') }} u
        ON c.uniprot_accession = u.uniprot_accession
    WHERE c.protein_pos >= 1
      AND c.protein_pos <= u.sequence_length
      AND SUBSTRING(u.sequence, c.protein_pos, 1) = c.ref_aa
),
ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY uniprot_accession, protein_pos, ref_aa, alt_aa
            ORDER BY review_stars DESC, variation_id ASC
        ) AS rn
    FROM matched
    WHERE label_count = 1
)

SELECT
    variation_id,
    rs_id,
    uniprot_accession,
    protein_pos,
    ref_aa,
    alt_aa,
    clinical_label,
    clinical_significance_raw,
    review_stars,
    review_status,
    phenotype_list,
    refseq_transcript,
    hgvs_p,
    mapping_source
FROM ranked
WHERE rn = 1
