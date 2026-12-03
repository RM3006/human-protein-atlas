-- Open Targets EFO disease ontology (v26.03).

SELECT
    id                                              AS efo_id,
    name                                            AS disease_name,
    parents,
    therapeuticAreas                                AS therapeutic_areas,
    COALESCE(ontology.isTherapeuticArea, FALSE)     AS is_therapeutic_area
FROM {{ source('bronze', 'ot_diseases') }}
WHERE id IS NOT NULL
  AND name IS NOT NULL
