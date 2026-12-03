{{ config(materialized='table') }}

-- Disease dimension: one row per EFO disease term from Open Targets.
-- Derives therapeutic_area and ontology_depth via a recursive CTE over parents.

WITH RECURSIVE diseases AS (
    SELECT
        efo_id,
        disease_name,
        parents,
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
        e.child_id             AS efo_id,
        t.root_area_name,
        t.ontology_depth + 1   AS ontology_depth,
        list_append(t.visited, e.child_id) AS visited
    FROM edges e
    INNER JOIN tree t
        ON e.parent_id = t.efo_id
    WHERE t.ontology_depth < 12
      AND NOT list_contains(t.visited, e.child_id)
),
resolved AS (
    SELECT
        efo_id,
        MIN(ontology_depth)                     AS ontology_depth,
        ARG_MIN(root_area_name, ontology_depth) AS therapeutic_area
    FROM tree
    GROUP BY efo_id
)

SELECT
    d.efo_id,
    d.disease_name,
    r.therapeutic_area,
    CAST(r.ontology_depth AS INTEGER) AS ontology_depth
FROM diseases d
LEFT JOIN resolved r
    ON d.efo_id = r.efo_id
