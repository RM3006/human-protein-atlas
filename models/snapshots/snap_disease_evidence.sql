{% snapshot snap_disease_evidence %}

{{
    config(
        target_schema='snapshots',
        unique_key='protein_disease_key',
        strategy='check',
        check_cols=['score_bucket'],
        invalidate_hard_deletes=True,
    )
}}

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
)

SELECT
    t.uniprot_accession || '::' || h.efo_id                       AS protein_disease_key,
    t.uniprot_accession,
    h.efo_id,
    CAST(MAX(h.overall_score) AS DECIMAL(10, 6))                  AS overall_score,
    CAST(ROUND(MAX(h.overall_score) * 20.0) / 20.0 AS DECIMAL(4, 2)) AS score_bucket,
    h.release_version
FROM {{ ref('stg_ot_associations_history') }} h
INNER JOIN targets t
    ON h.ensembl_gene_id = t.ensembl_gene_id
WHERE h.release_version = '{{ var("ot_snapshot_release", "26.03") }}'
GROUP BY t.uniprot_accession, h.efo_id, h.release_version

{% endsnapshot %}
