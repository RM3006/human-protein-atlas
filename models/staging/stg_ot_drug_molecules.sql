-- Open Targets drug molecule metadata (v26.03).
-- Provides preferred drug names, modality, withdrawal status, and black-box warning flags.
-- Source: bronze.ot_drug_molecules

SELECT
    id                                   AS chembl_id,
    name                                 AS drug_name,
    drugType                             AS modality,
    COALESCE(hasBeenWithdrawn, FALSE)    AS has_been_withdrawn,
    COALESCE(blackBoxWarning, FALSE)     AS has_black_box_warning
FROM {{ source('bronze', 'ot_drug_molecules') }}
WHERE id IS NOT NULL
