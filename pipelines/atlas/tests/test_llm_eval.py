"""Correctness tests for LLM rewrite evaluation helpers."""

from types import SimpleNamespace

import polars as pl

from atlas.assets.llm.eval_rewrites import (
    EVAL_TOOL_NAME,
    assign_length_bucket,
    parse_eval_verdict,
    run_deterministic_checks,
    select_stratified_eval_sample,
)


def test_assign_length_bucket() -> None:
    assert assign_length_bucket(None) == "missing"
    assert assign_length_bucket("  ") == "missing"
    assert assign_length_bucket("Short description.") == "short"
    assert assign_length_bucket("x" * 300) == "medium"
    assert assign_length_bucket("x" * 900) == "long"


def test_select_stratified_eval_sample_deterministic_and_balanced() -> None:
    rows: list[dict[str, object]] = []
    for i in range(30):
        rows.append({"uniprot_accession": f"P{i:05d}", "function_raw": "a" * 100})
        rows.append({"uniprot_accession": f"Q{i:05d}", "function_raw": "b" * 400})
        rows.append({"uniprot_accession": f"R{i:05d}", "function_raw": "c" * 900})
    for i in range(10):
        rows.append({"uniprot_accession": f"M{i:05d}", "function_raw": None})

    df = pl.DataFrame(rows)
    s1 = select_stratified_eval_sample(df, sample_size=20, seed=42)
    s2 = select_stratified_eval_sample(df, sample_size=20, seed=42)
    assert s1.height == 20
    assert s1["uniprot_accession"].to_list() == s2["uniprot_accession"].to_list()
    assert set(s1["length_bucket"].to_list()) == {"short", "medium", "long", "missing"}


def test_run_deterministic_checks_passes_clean_and_flags_violations() -> None:
    clean = run_deterministic_checks(
        "Kinase involved in growth.",
        "EGFR is a growth switch on the surface of cells.",
        "EGFR tells cells when to grow and divide.",
    )
    assert clean["deterministic_pass"] is True
    assert clean["no_em_dash_ok"] is True
    assert clean["no_tag_leak_ok"] is True
    assert clean["tagline_length_ok"] is True

    # 1. Em dash and PubMed tag leak must both fail deterministic checks.
    bad = run_deterministic_checks(
        "Kinase involved in growth.",
        "EGFR — a switch (PubMed:12345).",
        "A " + ("word " * 22),
    )
    assert bad["no_em_dash_ok"] is False
    assert bad["no_tag_leak_ok"] is False
    assert bad["tagline_length_ok"] is False
    assert bad["deterministic_pass"] is False

    # 2. Missing source text must yield NULL rewrites.
    missing_ok = run_deterministic_checks(None, None, None)
    assert missing_ok["null_parity_ok"] is True
    assert missing_ok["deterministic_pass"] is True

    missing_bad = run_deterministic_checks(None, "Invented text.", "Invented tagline.")
    assert missing_bad["null_parity_ok"] is False
    assert missing_bad["deterministic_pass"] is False


def test_parse_eval_verdict_extracts_tool_block() -> None:
    blocks = [
        SimpleNamespace(
            type="tool_use",
            name=EVAL_TOOL_NAME,
            input={
                "is_faithful": True,
                "unsupported_claims": [],
                "is_accessible": True,
                "rationale": "All claims match source.",
            },
        )
    ]
    parsed = parse_eval_verdict(blocks)
    assert parsed["is_faithful"] is True
    assert parsed["is_accessible"] is True
    assert parsed["unsupported_claims_json"] == "[]"
