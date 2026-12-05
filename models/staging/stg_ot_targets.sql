-- Open Targets target metadata (v26.03).
-- Extracts UniProt Swiss-Prot accession (canonical first match; multi-paralog Ensembl genes
-- map to their first Swiss-Prot entry), tiered SM/AB/PR/OC tractability, and safety liabilities.

WITH tiered AS (
    SELECT
        id                                                                  AS ensembl_gene_id,
        approvedSymbol                                                      AS gene_symbol,
        approvedName                                                        AS gene_name,
        list_filter(proteinIds, x -> x.source = 'uniprot_swissprot')[1].id  AS uniprot_accession,
        CASE
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'SM' AND x.value = TRUE AND x.id IN ('Approved Drug', 'Advanced Clinical', 'Phase 1 Clinical'))) > 0, FALSE)
                THEN 'Clinical Precedence'
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'SM' AND x.value = TRUE AND x.id IN ('Structure with Ligand', 'High-Quality Ligand'))) > 0, FALSE)
                THEN 'Discovery Precedence'
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'SM' AND x.value = TRUE AND x.id IN ('High-Quality Pocket', 'Med-Quality Pocket', 'Druggable Family'))) > 0, FALSE)
                THEN 'Predicted Tractable'
            ELSE 'None'
        END                                                                 AS sm_tractability_tier,
        CASE
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'AB' AND x.value = TRUE AND x.id IN ('Approved Drug', 'Advanced Clinical', 'Phase 1 Clinical'))) > 0, FALSE)
                THEN 'Clinical Precedence'
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'AB' AND x.value = TRUE AND x.id = 'UniProt loc high conf')) > 0, FALSE)
             AND COALESCE(len(list_filter(tractability, x -> x.modality = 'AB' AND x.value = TRUE AND x.id = 'UniProt SigP or TMHMM')) > 0, FALSE)
                THEN 'Predicted High-Conf Surface/Secreted'
            WHEN COALESCE(len(list_filter(tractability, x -> x.modality = 'AB' AND x.value = TRUE AND x.id IN ('UniProt loc high conf', 'UniProt loc med conf', 'UniProt SigP or TMHMM', 'GO CC high conf', 'GO CC med conf', 'Human Protein Atlas loc'))) > 0, FALSE)
                THEN 'Predicted Med/Low-Conf'
            ELSE 'None'
        END                                                                 AS ab_tractability_tier,
        COALESCE(len(list_filter(tractability, x -> x.modality = 'PR' AND x.value = TRUE)) > 0, FALSE)
                                                                            AS has_protac_tractability,
        COALESCE(len(list_filter(tractability, x -> x.modality = 'OC' AND x.value = TRUE)) > 0, FALSE)
                                                                            AS has_other_clinical_modality,
        COALESCE(len(safetyLiabilities) > 0, FALSE)                         AS has_safety_liability,
        safetyLiabilities                                                   AS safety_liabilities
    FROM {{ source('bronze', 'ot_targets') }}
)

SELECT
    ensembl_gene_id,
    gene_symbol,
    gene_name,
    uniprot_accession,
    sm_tractability_tier,
    ab_tractability_tier,
    has_protac_tractability,
    has_other_clinical_modality,
    sm_tractability_tier IN ('Clinical Precedence', 'Discovery Precedence', 'Predicted Tractable')
        AS is_druggable_sm,
    ab_tractability_tier IN ('Clinical Precedence', 'Predicted High-Conf Surface/Secreted')
        AS is_druggable_ab,
    has_safety_liability,
    safety_liabilities
FROM tiered
