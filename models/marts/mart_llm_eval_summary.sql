{{ config(materialized='table') }}

-- Stratified 200-protein LLM rewrite faithfulness and accessibility evaluation mart.
-- Grain: ONE row per audited protein in the stratified sample.

SELECT
    CAST(uniprot_accession AS VARCHAR)          AS uniprot_accession,
    CAST(gene_symbol AS VARCHAR)                AS gene_symbol,
    CAST(length_bucket AS VARCHAR)              AS length_bucket,
    CAST(has_source_text AS BOOLEAN)            AS has_source_text,
    CAST(null_parity_ok AS BOOLEAN)             AS null_parity_ok,
    CAST(tagline_word_count AS INTEGER)         AS tagline_word_count,
    CAST(tagline_length_ok AS BOOLEAN)          AS tagline_length_ok,
    CAST(no_em_dash_ok AS BOOLEAN)              AS no_em_dash_ok,
    CAST(no_tag_leak_ok AS BOOLEAN)             AS no_tag_leak_ok,
    CAST(deterministic_pass AS BOOLEAN)         AS deterministic_pass,
    CAST(is_faithful AS BOOLEAN)                AS is_faithful,
    CAST(is_accessible AS BOOLEAN)              AS is_accessible,
    CAST(unsupported_claims_json AS VARCHAR)    AS unsupported_claims_json,
    CAST(rationale AS VARCHAR)                  AS rationale,
    CAST(eval_model_id AS VARCHAR)              AS eval_model_id,
    CAST(evaluated_at AS TIMESTAMP WITH TIME ZONE) AS evaluated_at
FROM {{ ref('stg_llm_rewrite_eval') }}
