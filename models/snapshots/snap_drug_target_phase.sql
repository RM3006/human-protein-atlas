{% snapshot snap_drug_target_phase %}

{{
    config(
        target_schema='snapshots',
        unique_key='drug_target_key',
        strategy='check',
        check_cols=['max_phase'],
        invalidate_hard_deletes=True,
    )
}}

WITH targets AS (
    SELECT ensembl_gene_id, uniprot_accession
    FROM {{ ref('stg_ot_targets') }}
    WHERE uniprot_accession IS NOT NULL
)

SELECT
    h.schema_epoch || '::' || h.chembl_id || '::' || t.uniprot_accession AS drug_target_key,
    h.schema_epoch,
    h.chembl_id,
    t.uniprot_accession,
    MAX(h.max_phase)                                                     AS max_phase,
    h.release_version
FROM {{ ref('stg_ot_drug_phase_history') }} h
INNER JOIN targets t
    ON h.ensembl_gene_id = t.ensembl_gene_id
WHERE h.release_version = '{{ var("ot_snapshot_release", "26.03") }}'
GROUP BY h.schema_epoch, h.chembl_id, t.uniprot_accession, h.release_version

{% endsnapshot %}
