"""Dagster asset: stratified 200-protein faithfulness & style eval for LLM rewrites.

Evaluates ``bronze.llm_rewrites`` against ``stg_uniprot.function_raw`` using:
1. Deterministic checks: null parity, tagline <= 20 words, zero em dashes,
   and zero UniProt evidence-tag leakage.
2. LLM-as-a-Judge entailment verification via Anthropic Batch API (forced Tool Use
   on ``claude-haiku-5-5``) confirming zero invented biological claims.

Produces: ``bronze.llm_rewrite_eval`` in R2 Iceberg and MotherDuck.
Depends on: ``stg_uniprot`` and ``stg_llm_rewrites``.
Lands at: ``bronze.llm_rewrite_eval``; consumed by ``stg_llm_rewrite_eval``.
"""

# 1. Omit 'from __future__ import annotations' to preserve Dagster runtime type hints.

import hashlib
import json
import os
import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anthropic
import duckdb
import polars as pl
from dagster import AssetExecutionContext, AssetKey, Config, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

EVAL_MODEL_ID = "claude-haiku-5-5"
EVAL_VERSION = "2026_12"
SAMPLE_SIZE = 200
POLL_INTERVAL_SECONDS = 15
EVAL_TOOL_NAME = "record_faithfulness_verdict"

_UNIPROT_LEAK_RE = re.compile(r"(PubMed:\s*\d+|ECO:\d+|\{ECO:|By similarity\b)", re.IGNORECASE)

EVAL_TOOL: dict[str, Any] = {
    "name": EVAL_TOOL_NAME,
    "description": "Record factual faithfulness and accessibility verdict for one protein rewrite.",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_faithful": {
                "type": "boolean",
                "description": (
                    "True if every biological claim in function_friendly and tagline is directly "
                    "entailed by the source UniProt function text, with no invented pathways, "
                    "diseases, drugs, or roles."
                ),
            },
            "unsupported_claims": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unsupported claims found, or empty list if faithful.",
            },
            "is_accessible": {
                "type": "boolean",
                "description": (
                    "True if the summary and tagline avoid unglossed biochemistry acronyms and "
                    "are understandable without a biology degree."
                ),
            },
            "rationale": {
                "type": "string",
                "description": "One concise sentence explaining the verdict.",
            },
        },
        "required": ["is_faithful", "unsupported_claims", "is_accessible", "rationale"],
        "additionalProperties": False,
    },
}

EVAL_SYSTEM_PROMPT = (
    "You are a strict scientific auditor checking whether a plain-English protein summary "
    "invents any biological claim not present in the source UniProt text.\n\n"
    "Rules:\n"
    "1. Plain-English analogies (like 'switch', 'sensor', 'repair crew') are faithful as long "
    "as they accurately represent the mechanism stated in the source text.\n"
    "2. Mark is_faithful=false ONLY if the rewrite states a concrete biological function, "
    "disease, drug, tissue, or binding partner that is absent from or contradicts the source.\n"
    "3. Mark is_accessible=true if technical acronyms are translated or omitted cleanly.\n"
    "4. Always submit your verdict via the record_faithfulness_verdict tool."
)

EVAL_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_accession": pl.String(),
    "gene_symbol": pl.String(),
    "length_bucket": pl.String(),
    "has_source_text": pl.Boolean(),
    "null_parity_ok": pl.Boolean(),
    "tagline_word_count": pl.Int32(),
    "tagline_length_ok": pl.Boolean(),
    "no_em_dash_ok": pl.Boolean(),
    "no_tag_leak_ok": pl.Boolean(),
    "deterministic_pass": pl.Boolean(),
    "is_faithful": pl.Boolean(),
    "is_accessible": pl.Boolean(),
    "unsupported_claims_json": pl.String(),
    "rationale": pl.String(),
    "eval_model_id": pl.String(),
    "evaluated_at": pl.Datetime(time_unit="us"),
}


class EvalRewritesConfig(Config):
    sample_size: int = SAMPLE_SIZE
    force: bool = False


def assign_length_bucket(function_raw: str | None) -> str:
    """Bucket UniProt function_raw length for stratified sampling."""
    if not function_raw or not function_raw.strip():
        return "missing"
    n = len(function_raw)
    if n < 250:
        return "short"
    if n <= 800:
        return "medium"
    return "long"


def select_stratified_eval_sample(
    df: pl.DataFrame,
    *,
    sample_size: int = SAMPLE_SIZE,
    seed: int = 42,
) -> pl.DataFrame:
    """Deterministically select a stratified sample across ``length_bucket`` strata."""
    if df.is_empty() or sample_size <= 0:
        return df.head(0)

    # 1. Assign bucket and deterministic SHA-256 hash order per accession.
    bucketed = df.with_columns(
        pl.col("function_raw")
        .map_elements(assign_length_bucket, return_dtype=pl.String, skip_nulls=False)
        .alias("length_bucket"),
        pl.col("uniprot_accession")
        .map_elements(
            lambda acc: hashlib.sha256(f"{seed}:{acc}".encode()).hexdigest(),
            return_dtype=pl.String,
        )
        .alias("_sample_hash"),
    ).sort("_sample_hash")

    if bucketed.height <= sample_size:
        return bucketed.drop("_sample_hash")

    # 2. Allocate target counts per stratum (reserve up to 10 missing rows if available).
    counts = {
        str(row["length_bucket"]): int(row["len"])
        for row in bucketed.group_by("length_bucket").len().to_dicts()
    }
    n_missing = min(counts.get("missing", 0), max(1, sample_size // 20))
    pop_total = sum(v for k, v in counts.items() if k != "missing")
    remaining = sample_size - n_missing

    allocations: dict[str, int] = {"missing": n_missing}
    pop_buckets = [b for b in ("short", "medium", "long") if counts.get(b, 0) > 0]
    assigned = 0
    for idx, bucket in enumerate(pop_buckets):
        if idx == len(pop_buckets) - 1:
            allocations[bucket] = min(counts[bucket], remaining - assigned)
        else:
            share = round(remaining * counts[bucket] / max(pop_total, 1))
            allocations[bucket] = min(counts[bucket], share)
            assigned += allocations[bucket]

    sampled_parts: list[pl.DataFrame] = []
    for bucket, target_n in allocations.items():
        if target_n > 0:
            sampled_parts.append(bucketed.filter(pl.col("length_bucket") == bucket).head(target_n))

    combined = pl.concat(sampled_parts, how="vertical") if sampled_parts else bucketed.head(0)
    if combined.height < sample_size:
        extra = bucketed.join(
            combined.select("uniprot_accession"), on="uniprot_accession", how="anti"
        ).head(sample_size - combined.height)
        combined = pl.concat([combined, extra], how="vertical")

    return combined.drop("_sample_hash").sort("uniprot_accession")


def run_deterministic_checks(
    function_raw: str | None,
    function_friendly: str | None,
    tagline: str | None,
) -> dict[str, Any]:
    """Compute deterministic format, null-parity, em-dash, and leak checks."""
    has_source = bool(function_raw and function_raw.strip())
    has_ff = bool(function_friendly and function_friendly.strip())
    has_tl = bool(tagline and tagline.strip())

    null_parity_ok = (has_ff and has_tl) if has_source else (not has_ff and not has_tl)
    word_count = len(tagline.split()) if tagline and has_tl else 0
    tagline_length_ok = (not has_tl) or (word_count <= 20)

    combined_text = f"{function_friendly or ''} {tagline or ''}"
    no_em_dash_ok = "\u2014" not in combined_text
    no_tag_leak_ok = _UNIPROT_LEAK_RE.search(combined_text) is None
    deterministic_pass = bool(
        null_parity_ok and tagline_length_ok and no_em_dash_ok and no_tag_leak_ok
    )
    return {
        "has_source_text": has_source,
        "null_parity_ok": null_parity_ok,
        "tagline_word_count": word_count,
        "tagline_length_ok": tagline_length_ok,
        "no_em_dash_ok": no_em_dash_ok,
        "no_tag_leak_ok": no_tag_leak_ok,
        "deterministic_pass": deterministic_pass,
    }


def parse_eval_verdict(content_blocks: Any) -> dict[str, Any]:
    """Parse ``record_faithfulness_verdict`` tool_use block into normalized fields."""
    default = {
        "is_faithful": False,
        "unsupported_claims_json": json.dumps(["missing_eval_verdict"]),
        "is_accessible": False,
        "rationale": "Judge returned no tool_use verdict.",
    }
    if not content_blocks:
        return default

    for block in content_blocks:
        if isinstance(block, dict):
            block_dict = cast(dict[str, Any], block)
            block_type: Any = block_dict.get("type")
            block_name: Any = block_dict.get("name")
            raw_input: Any = block_dict.get("input")
        else:
            block_type = getattr(block, "type", None)
            block_name = getattr(block, "name", None)
            raw_input = getattr(block, "input", None)
        if block_type != "tool_use" or block_name != EVAL_TOOL_NAME:
            continue
        if not isinstance(raw_input, dict):
            return default
        data = cast(dict[str, Any], raw_input)
        claims_raw = data.get("unsupported_claims")
        claims = (
            [str(c) for c in cast(list[Any], claims_raw)] if isinstance(claims_raw, list) else []
        )
        return {
            "is_faithful": bool(data.get("is_faithful", False)),
            "unsupported_claims_json": json.dumps(claims),
            "is_accessible": bool(data.get("is_accessible", False)),
            "rationale": str(data.get("rationale", "")),
        }
    return default


def _build_judge_prompt(row: dict[str, Any]) -> str:
    return (
        f"Gene: {row.get('gene_symbol') or 'Unknown'}\n"
        f"Source UniProt function_raw:\n{row.get('function_raw') or ''}\n\n"
        f"Generated tagline:\n{row.get('tagline') or ''}\n\n"
        f"Generated function_friendly:\n{row.get('function_friendly') or ''}"
    )


def _write_motherduck_eval(conn: duckdb.DuckDBPyConnection, df: pl.DataFrame) -> None:
    """Materialize ``bronze.llm_rewrite_eval`` in MotherDuck via staged Parquet."""
    fd, tmp_path = tempfile.mkstemp(suffix=".parquet")
    os.close(fd)
    parquet_file = Path(tmp_path)
    try:
        df.write_parquet(parquet_file)
        conn.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        existing = conn.execute(
            "SELECT table_type FROM information_schema.tables "
            "WHERE table_schema = 'bronze' AND table_name = 'llm_rewrite_eval'"
        ).fetchone()
        if existing is not None and str(existing[0]) == "VIEW":
            conn.execute("DROP VIEW IF EXISTS bronze.llm_rewrite_eval")
        conn.execute(
            f"CREATE OR REPLACE TABLE bronze.llm_rewrite_eval AS "
            f"SELECT * FROM read_parquet('{parquet_file.as_posix()}')"
        )
    finally:
        parquet_file.unlink(missing_ok=True)


@asset(
    deps=[AssetKey("stg_uniprot"), AssetKey("stg_llm_rewrites")],
    group_name="llm",
    compute_kind="anthropic",
)
def llm_rewrite_eval(
    context: AssetExecutionContext,
    config: EvalRewritesConfig,
    iceberg: IcebergResource,
) -> MaterializeResult[Any]:
    """Stratified 200-protein deterministic + entailment faithfulness evaluation.

    Produces: ``bronze.llm_rewrite_eval`` in R2 Iceberg and MotherDuck.
    Depends on: ``stg_uniprot`` and ``stg_llm_rewrites`` in MotherDuck.
    Lands at: ``bronze.llm_rewrite_eval``; consumed by ``stg_llm_rewrite_eval``.
    """
    token = os.environ["MOTHERDUCK_TOKEN"]
    if not config.force and iceberg.table_exists("llm_rewrite_eval"):
        existing = iceberg.read_table("llm_rewrite_eval")
        conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
        try:
            _write_motherduck_eval(conn, existing)
        finally:
            conn.close()
        return MaterializeResult(
            metadata={
                "num_evaluated": MetadataValue.int(existing.height),
                "skipped": MetadataValue.text("exists_in_iceberg"),
            }
        )

    # 1. Load source text joined to generated rewrites from MotherDuck.
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        joined = conn.execute(
            "SELECT u.uniprot_accession, u.gene_symbol, u.function_raw, "
            "       r.function_friendly, r.tagline "
            "FROM stg_uniprot u "
            "LEFT JOIN stg_llm_rewrites r ON u.uniprot_accession = r.uniprot_accession "
            "ORDER BY u.uniprot_accession"
        ).pl()
    finally:
        conn.close()

    sample_df = select_stratified_eval_sample(joined, sample_size=config.sample_size)
    sample_rows = sample_df.to_dicts()
    context.log.info("Selected %d stratified proteins for LLM rewrite audit", len(sample_rows))

    # 2. Run Layer 1 deterministic checks and prepare Layer 2 judge batch for populated rows.
    det_by_acc: dict[str, dict[str, Any]] = {}
    judge_requests: list[Any] = []
    for row in sample_rows:
        acc = str(row["uniprot_accession"])
        det = run_deterministic_checks(
            row.get("function_raw"),
            row.get("function_friendly"),
            row.get("tagline"),
        )
        det_by_acc[acc] = det
        if det["has_source_text"] and row.get("function_friendly") and row.get("tagline"):
            judge_requests.append(
                {
                    "custom_id": acc,
                    "params": {
                        "model": EVAL_MODEL_ID,
                        "max_tokens": 300,
                        "system": EVAL_SYSTEM_PROMPT,
                        "tools": [EVAL_TOOL],
                        "tool_choice": {"type": "tool", "name": EVAL_TOOL_NAME},
                        "messages": [{"role": "user", "content": _build_judge_prompt(row)}],
                    },
                }
            )

    judge_by_acc: dict[str, dict[str, Any]] = {}
    if judge_requests:
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
        batch = client.messages.batches.create(  # pyright: ignore[reportUnknownMemberType]
            requests=judge_requests
        )
        batch_id = str(batch.id)  # pyright: ignore[reportUnknownMemberType]
        context.log.info(
            "Submitted LLM eval judge batch %s (%d requests)", batch_id, len(judge_requests)
        )
        while True:
            status_obj: Any = client.messages.batches.retrieve(batch_id)  # pyright: ignore[reportUnknownMemberType]
            if status_obj.processing_status == "ended":
                break
            time.sleep(POLL_INTERVAL_SECONDS)

        for item in client.messages.batches.results(batch_id):  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            result: Any = item.result  # pyright: ignore[reportUnknownMemberType]
            acc_id: str = item.custom_id  # pyright: ignore[reportUnknownMemberType]
            if result.type == "succeeded":
                judge_by_acc[acc_id] = parse_eval_verdict(result.message.content)
            else:
                logger.warning("Eval judge item %s result type=%s", acc_id, result.type)

    # 3. Assemble final audit rows.
    evaluated_at = datetime.now(UTC)
    out_rows: list[dict[str, Any]] = []
    for row in sample_rows:
        acc = str(row["uniprot_accession"])
        det = det_by_acc[acc]
        if not det["has_source_text"]:
            verdict = {
                "is_faithful": bool(det["null_parity_ok"]),
                "is_accessible": bool(det["null_parity_ok"]),
                "unsupported_claims_json": "[]",
                "rationale": "Missing source text correctly preserved as NULL."
                if det["null_parity_ok"]
                else "Non-null rewrite emitted despite missing source text.",
            }
        else:
            verdict = judge_by_acc.get(
                acc,
                {
                    "is_faithful": False,
                    "is_accessible": False,
                    "unsupported_claims_json": json.dumps(["missing_rewrite_or_judge"]),
                    "rationale": "Missing rewrite output or judge result.",
                },
            )
        out_rows.append(
            {
                "uniprot_accession": acc,
                "gene_symbol": row.get("gene_symbol"),
                "length_bucket": str(row["length_bucket"]),
                **det,
                **verdict,
                "eval_model_id": EVAL_MODEL_ID,
                "evaluated_at": evaluated_at,
            }
        )

    out_df = pl.DataFrame(out_rows, schema=EVAL_SCHEMA)  # pyright: ignore[reportArgumentType]
    snapshot_id = iceberg.write_table(out_df, "llm_rewrite_eval", release=EVAL_VERSION)
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
    try:
        _write_motherduck_eval(conn, out_df)
    finally:
        conn.close()

    faithful_rate = float(out_df["is_faithful"].mean() or 0.0)  # type: ignore[arg-type]
    det_rate = float(out_df["deterministic_pass"].mean() or 0.0)  # type: ignore[arg-type]
    accessible_rate = float(out_df["is_accessible"].mean() or 0.0)  # type: ignore[arg-type]
    context.log.info(
        "LLM eval complete (%d rows): faithful=%.3f  accessible=%.3f  deterministic=%.3f",
        out_df.height,
        faithful_rate,
        accessible_rate,
        det_rate,
    )
    return MaterializeResult(
        metadata={
            "num_evaluated": MetadataValue.int(out_df.height),
            "faithful_rate": MetadataValue.float(round(faithful_rate, 4)),
            "accessible_rate": MetadataValue.float(round(accessible_rate, 4)),
            "deterministic_pass_rate": MetadataValue.float(round(det_rate, 4)),
            "snapshot_id": MetadataValue.int(snapshot_id),
        }
    )
