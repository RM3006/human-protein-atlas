{{ config(materialized='table') }}

-- Structured Open Targets target safety liabilities unnested per protein.
-- Preserves safety event, event ontology ID, datasource, pharmacological effect direction,
-- and affected organ/cell biosystems for translational safety review.

WITH targets AS (
    SELECT
        t.uniprot_accession,
        UNNEST(t.safety_liabilities) AS s
    FROM {{ ref('stg_ot_targets') }} t
    INNER JOIN {{ ref('dim_protein') }} p
        ON t.uniprot_accession = p.uniprot_accession
    WHERE t.safety_liabilities IS NOT NULL
      AND len(t.safety_liabilities) > 0
),
extracted AS (
    SELECT
        uniprot_accession,
        NULLIF(TRIM(s.event), '')      AS safety_event,
        NULLIF(TRIM(s.eventId), '')    AS event_id,
        NULLIF(TRIM(s.datasource), '') AS datasource,
        CASE
            WHEN s.effects IS NOT NULL AND len(s.effects) > 0
            THEN NULLIF(
                array_to_string(
                    list_sort(
                        list_distinct(
                            list_filter(
                                list_transform(
                                    s.effects,
                                    e -> CASE
                                        WHEN e.direction IS NOT NULL AND e.dosing IS NOT NULL
                                            THEN e.direction || ' (' || e.dosing || ')'
                                        ELSE COALESCE(e.direction, e.dosing)
                                    END
                                ),
                                x -> x IS NOT NULL AND TRIM(x) <> ''
                            )
                        )
                    ),
                    '; '
                ),
                ''
            )
            ELSE NULL
        END AS effect_direction,
        CASE
            WHEN s.biosamples IS NOT NULL AND len(s.biosamples) > 0
            THEN NULLIF(
                array_to_string(
                    list_sort(
                        list_distinct(
                            list_filter(
                                list_transform(
                                    s.biosamples,
                                    b -> COALESCE(
                                        NULLIF(TRIM(b.tissueLabel), ''),
                                        NULLIF(TRIM(b.cellLabel), '')
                                    )
                                ),
                                x -> x IS NOT NULL AND TRIM(x) <> ''
                            )
                        )
                    ),
                    ', '
                ),
                ''
            )
            ELSE NULL
        END AS affected_biosystems
    FROM targets
    WHERE s.event IS NOT NULL
      AND TRIM(s.event) <> ''
)

SELECT
    uniprot_accession,
    safety_event,
    MIN(event_id)            AS event_id,
    datasource,
    effect_direction,
    MIN(affected_biosystems) AS affected_biosystems
FROM extracted
GROUP BY uniprot_accession, safety_event, datasource, effect_direction
