-- Stratified 200-protein LLM rewrite faithfulness and style audit rows.

SELECT
    uniprot_accession,
    gene_symbol,
    length_bucket,
    has_source_text,
    null_parity_ok,
    tagline_word_count,
    tagline_length_ok,
    no_em_dash_ok,
    no_tag_leak_ok,
    deterministic_pass,
    is_faithful,
    is_accessible,
    unsupported_claims_json,
    rationale,
    eval_model_id,
    evaluated_at
FROM {{ source('bronze', 'llm_rewrite_eval') }}
