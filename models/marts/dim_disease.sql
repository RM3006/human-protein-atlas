{{ config(materialized='table') }}

-- Disease dimension: one row per EFO disease term from Open Targets.
-- Resolves multi-label therapeutic_areas from Open Targets authoritative root IDs
-- and selects primary therapeutic_area by clinical priority (oncology > specific clinical
-- system > broad organ/integumentary > generic phenotype/measurement fallback).

WITH RECURSIVE diseases AS (
    SELECT
        efo_id,
        disease_name,
        parents,
        therapeutic_areas AS therapeutic_area_ids,
        is_therapeutic_area
    FROM {{ ref('stg_ot_diseases') }}
),
edges AS (
    SELECT
        UNNEST(parents) AS parent_id,
        efo_id          AS child_id
    FROM diseases
    WHERE parents IS NOT NULL
      AND len(parents) > 0
),
tree AS (
    SELECT
        efo_id,
        disease_name AS root_area_name,
        0            AS ontology_depth,
        [efo_id]     AS visited
    FROM diseases
    WHERE is_therapeutic_area = TRUE

    UNION ALL

    SELECT
        e.child_id                         AS efo_id,
        t.root_area_name,
        t.ontology_depth + 1               AS ontology_depth,
        list_append(t.visited, e.child_id) AS visited
    FROM edges e
    INNER JOIN tree t
        ON e.parent_id = t.efo_id
    WHERE t.ontology_depth < 12
      AND NOT list_contains(t.visited, e.child_id)
),
tree_depth AS (
    SELECT
        efo_id,
        MIN(ontology_depth)                     AS ontology_depth,
        ARG_MIN(root_area_name, ontology_depth) AS fallback_therapeutic_area
    FROM tree
    GROUP BY efo_id
),
area_links AS (
    SELECT
        d.efo_id,
        ta.disease_name AS area_name,
        CASE ta.disease_name
            WHEN 'cancer or benign tumor' THEN 1
            WHEN 'infectious disease' THEN 2
            WHEN 'immune system disease' THEN 2
            WHEN 'nervous system disease' THEN 2
            WHEN 'cardiovascular disease' THEN 2
            WHEN 'endocrine system disease' THEN 2
            WHEN 'nutritional or metabolic disease' THEN 2
            WHEN 'hematologic disease' THEN 2
            WHEN 'respiratory or thoracic disease' THEN 2
            WHEN 'gastrointestinal disease' THEN 2
            WHEN 'urinary system disease' THEN 2
            WHEN 'musculoskeletal or connective tissue disease' THEN 2
            WHEN 'psychiatric disorder' THEN 2
            WHEN 'visual system disease' THEN 2
            WHEN 'disorder of visual system' THEN 2
            WHEN 'disorder of ear' THEN 2
            WHEN 'reproductive system or breast disease' THEN 2
            WHEN 'pregnancy or perinatal disease' THEN 2
            WHEN 'genetic, familial or congenital disease' THEN 2
            WHEN 'integumentary system disease' THEN 3
            WHEN 'pancreas disease' THEN 3
            WHEN 'cell proliferation disorder' THEN 3
            WHEN 'organ or system disease' THEN 3
            WHEN 'phenotype' THEN 4
            WHEN 'measurement' THEN 4
            WHEN 'biological process' THEN 4
            WHEN 'biological_process' THEN 4
            WHEN 'injury, poisoning or other complication' THEN 4
            WHEN 'medical procedure' THEN 4
            WHEN 'animal disease' THEN 4
            ELSE 3
        END AS area_priority
    FROM (
        SELECT
            efo_id,
            UNNEST(therapeutic_area_ids) AS area_id
        FROM diseases
        WHERE therapeutic_area_ids IS NOT NULL
          AND len(therapeutic_area_ids) > 0
    ) d
    INNER JOIN diseases ta
        ON d.area_id = ta.efo_id
),
area_ranked AS (
    SELECT
        efo_id,
        area_name,
        ROW_NUMBER() OVER (
            PARTITION BY efo_id
            ORDER BY area_priority ASC, area_name ASC
        ) AS rn
    FROM (
        SELECT DISTINCT efo_id, area_name, area_priority
        FROM area_links
    )
),
area_agg AS (
    SELECT
        efo_id,
        LIST(area_name ORDER BY area_name) AS therapeutic_areas,
        MAX(CASE WHEN rn = 1 THEN area_name END) AS primary_therapeutic_area
    FROM area_ranked
    GROUP BY efo_id
)

SELECT
    d.efo_id,
    d.disease_name,
    COALESCE(a.primary_therapeutic_area, r.fallback_therapeutic_area) AS therapeutic_area,
    COALESCE(
        a.therapeutic_areas,
        CASE
            WHEN r.fallback_therapeutic_area IS NOT NULL THEN [r.fallback_therapeutic_area]
            ELSE CAST([] AS VARCHAR[])
        END
    ) AS therapeutic_areas,
    CAST(r.ontology_depth AS INTEGER) AS ontology_depth
FROM diseases d
LEFT JOIN area_agg a
    ON d.efo_id = a.efo_id
LEFT JOIN tree_depth r
    ON d.efo_id = r.efo_id
