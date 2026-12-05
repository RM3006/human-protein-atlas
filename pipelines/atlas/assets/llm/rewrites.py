"""Dagster asset: Claude Haiku 5.5 batch rewrites of UniProt function text.

Reads every protein from MotherDuck ``stg_uniprot``, submits ``function_raw``
to the Anthropic Messages Batch API using forced Tool Use, and writes plain-text
mechanistic rewrites and taglines to Bronze Iceberg and MotherDuck. dbt's
``stg_llm_rewrites`` model then reads this table; ``dim_protein`` picks up
``function_friendly`` and ``tagline`` via ``COALESCE``, giving the hand-curated
editorial seed priority over these LLM outputs.

Produces: ``bronze.llm_rewrites`` in R2 Iceberg and MotherDuck.
Depends on: ``stg_uniprot`` in MotherDuck.
Lands at: ``bronze.llm_rewrites`` (R2 Iceberg + MotherDuck); read by ``stg_llm_rewrites``.
"""

# 1. Omit 'from __future__ import annotations' to preserve Dagster runtime type hints.

import os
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
from atlas.resources.r2 import R2Resource

MODEL_ID = "claude-haiku-5-5"
LLM_VERSION = "2026_12"
R2_KEY = f"llm/v{LLM_VERSION}/protein_rewrites.parquet"
MAX_BATCH_SIZE = 10_000
MAX_TOKENS_PER_REQUEST = 600
POLL_INTERVAL_SECONDS = 15

R2_KEY_TEST = f"llm/v{LLM_VERSION}/protein_rewrites_test.parquet"
R2_CHECKPOINT_KEY = f"llm/v{LLM_VERSION}/batch_checkpoint.json"
R2_CHECKPOINT_KEY_TEST = f"llm/v{LLM_VERSION}/batch_checkpoint_test.json"

REWRITE_TOOL_NAME = "record_protein_rewrite"

REWRITE_TOOL: dict[str, Any] = {
    "name": REWRITE_TOOL_NAME,
    "description": "Record the grounded mechanistic summary and tagline for one human protein.",
    "input_schema": {
        "type": "object",
        "properties": {
            "function_friendly": {
                "type": ["string", "null"],
                "description": (
                    "2-3 plain-English sentences for someone with no biology background, "
                    "starting with a complete sentence naming the gene or protein, or null if "
                    "source text is missing."
                ),
            },
            "tagline": {
                "type": ["string", "null"],
                "description": (
                    "One punchy, jargon-free sentence (<=20 words) explaining what this protein "
                    "does in everyday terms, or null if source text is missing."
                ),
            },
        },
        "required": ["function_friendly", "tagline"],
        "additionalProperties": False,
    },
}


class RewritesConfig(Config):
    limit: int | None = None  # if set, process only the first N proteins (smoke test)
    force: bool = False  # bypass idempotency check and regenerate even if table exists


SYSTEM_PROMPT = (
    "You explain what human proteins do for curious readers with NO biology background.\n\n"
    "Rules (follow every one without exception):\n"
    "1. Grounding: Only state biological facts present in the source text; never invent "
    "diseases, drugs, or roles. Strip UniProt tags like (PubMed:...) or {ECO:...}.\n"
    "2. Missing source: If the source text is missing or empty, call record_protein_rewrite "
    "with null for both fields.\n"
    "3. Zero unglossed jargon: Write in everyday English. Never list protein/pathway acronyms "
    "(like STAT5, PLCG2, BLNK, GRB2, H2BS6ADPr) or technical terms (like erythropoiesis, "
    "morphogenesis, phosphorylates, autophosphorylation) without immediately translating them "
    "into plain words (for example: 'red blood cell production', 'switches on by adding a "
    "chemical tag', 'cell growth signal'). Focus on the 1-2 main jobs in the body.\n"
    "4. function_friendly: Write 2-3 clear, complete sentences starting with the gene or "
    "protein name (for example: 'JAK2 is a relay switch inside cells that...'). Use simple "
    "analogies like switch, sensor, gate, scaffold, or repair crew when helpful.\n"
    "5. tagline: Write one memorable, jargon-free sentence (at most 20 words) that tells a "
    "non-scientist what this protein actually does for the body.\n"
    "6. Punctuation: Never use em dashes (the character '—') anywhere in function_friendly "
    "or tagline. Use commas, colons, semicolons, or parentheses instead.\n"
    "7. Output: Always submit your answer by calling the record_protein_rewrite tool."
)


def build_prompt(
    gene_symbol: str | None,
    protein_name: str | None,
    function_raw: str | None,
) -> str:
    """Assemble the user message for a single protein rewrite request."""
    parts: list[str] = []
    if gene_symbol:
        parts.append(f"Gene: {gene_symbol}")
    if protein_name:
        parts.append(f"Protein: {protein_name}")
    parts.append(
        f"UniProt function text:\n{function_raw}"
        if function_raw
        else "UniProt function text: (none available)"
    )
    return "\n".join(parts)


def parse_tool_rewrite(content_blocks: Any) -> tuple[str | None, str | None]:
    """Extract ``(function_friendly, tagline)`` from Anthropic ``tool_use`` content blocks.

    Accepts either SDK content objects or plain dictionaries; returns ``(None, None)``
    when no matching ``record_protein_rewrite`` tool block is present.
    """
    if not content_blocks:
        return None, None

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
        if block_type != "tool_use" or block_name != REWRITE_TOOL_NAME:
            continue
        if not isinstance(raw_input, dict):
            return None, None
        data = cast(dict[str, object], raw_input)
        ff = data.get("function_friendly")
        tl = data.get("tagline")
        return (
            ff if isinstance(ff, str) and ff.strip() else None,
            tl if isinstance(tl, str) and tl.strip() else None,
        )
    return None, None


def build_rewrite_df(
    accessions: list[str],
    function_friendlies: list[str | None],
    taglines: list[str | None],
    generated_at: datetime,
) -> pl.DataFrame:
    """Assemble the rewrite output DataFrame from collected arrays."""
    return pl.DataFrame(
        {
            "uniprot_accession": accessions,
            "function_friendly": pl.Series(function_friendlies, dtype=pl.String),
            "tagline": pl.Series(taglines, dtype=pl.String),
            "model_id": pl.Series([MODEL_ID] * len(accessions), dtype=pl.String),
            "generated_at": pl.Series(
                [generated_at] * len(accessions), dtype=pl.Datetime(time_unit="us")
            ),
        }
    )


def _submit_batch(
    client: anthropic.Anthropic,
    proteins: list[tuple[str, str | None, str | None, str | None]],
) -> str:
    """Submit one Anthropic batch (<=10k requests) with forced Tool Use. Returns batch ID."""
    requests: list[Any] = [
        {
            "custom_id": accession,
            "params": {
                "model": MODEL_ID,
                "max_tokens": MAX_TOKENS_PER_REQUEST,
                "system": SYSTEM_PROMPT,
                "tools": [REWRITE_TOOL],
                "tool_choice": {"type": "tool", "name": REWRITE_TOOL_NAME},
                "messages": [
                    {
                        "role": "user",
                        "content": build_prompt(gene_symbol, protein_name, function_raw),
                    }
                ],
            },
        }
        for accession, gene_symbol, protein_name, function_raw in proteins
    ]
    batch = client.messages.batches.create(  # pyright: ignore[reportUnknownMemberType]
        requests=requests
    )
    return str(batch.id)  # pyright: ignore[reportUnknownMemberType]


def _poll_until_done(
    client: anthropic.Anthropic,
    batch_id: str,
    context: AssetExecutionContext,
) -> None:
    """Block, polling every POLL_INTERVAL_SECONDS until the batch reaches 'ended'."""
    while True:
        batch: Any = client.messages.batches.retrieve(batch_id)  # pyright: ignore[reportUnknownMemberType]
        status: str = batch.processing_status
        counts: Any = batch.request_counts
        context.log.info(
            "Batch %s: status=%s  processing=%d  succeeded=%d  errored=%d",
            batch_id,
            status,
            counts.processing,
            counts.succeeded,
            counts.errored,
        )
        if status == "ended":
            return
        time.sleep(POLL_INTERVAL_SECONDS)


def _collect_results(
    client: anthropic.Anthropic,
    batch_id: str,
) -> dict[str, tuple[str | None, str | None]]:
    """Stream completed batch results. Returns {accession: (function_friendly, tagline)}."""
    results: dict[str, tuple[str | None, str | None]] = {}
    for item in client.messages.batches.results(batch_id):  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        result: Any = item.result  # pyright: ignore[reportUnknownMemberType]
        accession: str = item.custom_id  # pyright: ignore[reportUnknownMemberType]
        if result.type == "succeeded":
            results[accession] = parse_tool_rewrite(result.message.content)
        else:
            logger.warning("Batch item %s result type=%s", accession, result.type)
            results[accession] = (None, None)
    return results


def _write_motherduck_bronze_rewrites(conn: duckdb.DuckDBPyConnection, df: pl.DataFrame) -> None:
    """Materialize ``bronze.llm_rewrites`` in MotherDuck from a local Parquet staging file."""
    # 1. Stage the DataFrame to a temporary Parquet file for fast MotherDuck ingestion.
    fd, tmp_path = tempfile.mkstemp(suffix=".parquet")
    os.close(fd)
    parquet_file = Path(tmp_path)
    try:
        df.write_parquet(parquet_file)
        conn.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        existing_row = conn.execute(
            "SELECT table_type FROM information_schema.tables "
            "WHERE table_schema = 'bronze' AND table_name = 'llm_rewrites'"
        ).fetchone()
        if existing_row is not None and str(existing_row[0]) == "VIEW":
            conn.execute("DROP VIEW IF EXISTS bronze.llm_rewrites")
        conn.execute(
            f"CREATE OR REPLACE TABLE bronze.llm_rewrites AS "
            f"SELECT * FROM read_parquet('{parquet_file.as_posix()}')"
        )
    finally:
        parquet_file.unlink(missing_ok=True)


@asset(deps=[AssetKey("stg_uniprot")], group_name="llm", compute_kind="anthropic")
def protein_llm_rewrites(
    context: AssetExecutionContext,
    config: RewritesConfig,
    r2: R2Resource,
    iceberg: IcebergResource,
) -> MaterializeResult[Any]:
    """Mechanistic rewrites of UniProt function text for all stg_uniprot rows.

    Produces: ``bronze.llm_rewrites`` in R2 Iceberg and MotherDuck ``bronze.llm_rewrites``.
    Depends on: ``stg_uniprot`` in MotherDuck (must exist before this asset runs).
    Lands at: Bronze Iceberg ``bronze.llm_rewrites`` and MotherDuck; read by ``stg_llm_rewrites``.
    Set config.limit to a small number for smoke testing; set config.force=true to regenerate.
    """
    is_smoke_test = config.limit is not None
    out_key = R2_KEY if not is_smoke_test else R2_KEY_TEST

    if not config.force and not is_smoke_test and iceberg.table_exists("llm_rewrites"):
        context.log.info(
            "Iceberg table bronze.llm_rewrites already exists — skipping API call. "
            "Set force=true in run config to regenerate."
        )
        existing = iceberg.read_table("llm_rewrites")
        token = os.environ["MOTHERDUCK_TOKEN"]
        conn = duckdb.connect(f"md:atlas?motherduck_token={token}")
        try:
            _write_motherduck_bronze_rewrites(conn, existing)
        finally:
            conn.close()
        return MaterializeResult(
            metadata={
                "num_proteins": MetadataValue.int(existing.height),
                "skipped": MetadataValue.text("exists_in_iceberg"),
                "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.llm_rewrites"),
            }
        )

    if not config.force and is_smoke_test and r2.exists(out_key):
        context.log.info(
            "R2 key %s already exists — skipping API call. "
            "Set force=true in run config to regenerate.",
            out_key,
        )
        existing = r2.read_parquet(out_key)
        return MaterializeResult(
            metadata={
                "num_proteins": MetadataValue.int(existing.height),
                "skipped": MetadataValue.text("exists_in_r2"),
                "r2_key": MetadataValue.text(out_key),
            }
        )

    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")

    # 1. Read source descriptions from stg_uniprot so dim_protein can depend downstream.
    rows = conn.execute(
        "SELECT uniprot_accession, gene_symbol, protein_name, function_raw "
        "FROM stg_uniprot "
        "ORDER BY uniprot_accession"
    ).fetchall()
    context.log.info("Read %d proteins from stg_uniprot", len(rows))

    proteins: list[tuple[str, str | None, str | None, str | None]] = [
        (r[0], r[1], r[2], r[3]) for r in rows
    ]

    if config.limit is not None:
        # 2. In smoke-test mode, pick proteins with function_raw so all rows hit the LLM.
        populated = [p for p in proteins if p[3] is not None]
        proteins = populated[: config.limit]
        context.log.info("Smoke-test mode: limiting to %d proteins with function_raw", config.limit)

    # 3. Skip proteins with no function_raw so null outputs do not burn API quota.
    to_submit = [p for p in proteins if p[3] is not None]
    n_skipped = len(proteins) - len(to_submit)
    if n_skipped:
        context.log.info(
            "Skipping %d proteins with no function_raw (will be NULL in output)", n_skipped
        )

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    # 4. Submit batches of MAX_BATCH_SIZE (Anthropic limit: 10k per batch).
    chunks = [to_submit[i : i + MAX_BATCH_SIZE] for i in range(0, len(to_submit), MAX_BATCH_SIZE)]
    batch_ids: list[str] = []
    for chunk_idx, chunk in enumerate(chunks):
        batch_id = _submit_batch(client, chunk)
        context.log.info(
            "Submitted batch %d/%d: id=%s (%d requests)",
            chunk_idx + 1,
            len(chunks),
            batch_id,
            len(chunk),
        )
        batch_ids.append(batch_id)

    # 5. Persist batch IDs to R2 before polling so results remain recoverable for 29 days.
    checkpoint_key = R2_CHECKPOINT_KEY if config.limit is None else R2_CHECKPOINT_KEY_TEST
    r2.write_json(
        {"batch_ids": batch_ids, "submitted_at": datetime.now(UTC).isoformat()},
        checkpoint_key,
    )
    context.log.info("Batch checkpoint written to R2 key %s", checkpoint_key)

    # 6. Poll and collect results from all batches.
    for batch_id in batch_ids:
        _poll_until_done(client, batch_id, context)

    all_results: dict[str, tuple[str | None, str | None]] = {
        p[0]: (None, None) for p in proteins if p[3] is None
    }
    for batch_id in batch_ids:
        all_results.update(_collect_results(client, batch_id))

    accessions = [p[0] for p in proteins]
    function_friendlies = [all_results.get(acc, (None, None))[0] for acc in accessions]
    taglines = [all_results.get(acc, (None, None))[1] for acc in accessions]

    n_ff = sum(1 for x in function_friendlies if x is not None)
    n_tl = sum(1 for x in taglines if x is not None)
    context.log.info(
        "Rewrites complete: %d/%d function_friendly, %d/%d taglines",
        n_ff,
        len(accessions),
        n_tl,
        len(accessions),
    )

    df = build_rewrite_df(accessions, function_friendlies, taglines, datetime.now(UTC))
    if is_smoke_test:
        r2.write_parquet(df, out_key)
        context.log.info("Written %d smoke-test rows to R2 key %s", df.height, out_key)
        conn.close()
        return MaterializeResult(
            metadata={
                "num_proteins": MetadataValue.int(len(accessions)),
                "num_function_friendly": MetadataValue.int(n_ff),
                "num_taglines": MetadataValue.int(n_tl),
                "num_batches": MetadataValue.int(len(batch_ids)),
                "model_id": MetadataValue.text(MODEL_ID),
                "r2_key": MetadataValue.text(out_key),
            }
        )

    # 7. Commit full rewrites to Bronze Iceberg and sync into MotherDuck bronze.llm_rewrites.
    snapshot_id = iceberg.write_table(df, "llm_rewrites", release=LLM_VERSION)
    try:
        _write_motherduck_bronze_rewrites(conn, df)
    finally:
        conn.close()
    context.log.info(
        "Written %d rows to %s.llm_rewrites (snapshot %d) and MotherDuck",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )

    return MaterializeResult(
        metadata={
            "num_proteins": MetadataValue.int(len(accessions)),
            "num_function_friendly": MetadataValue.int(n_ff),
            "num_taglines": MetadataValue.int(n_tl),
            "num_batches": MetadataValue.int(len(batch_ids)),
            "model_id": MetadataValue.text(MODEL_ID),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.llm_rewrites"),
            "snapshot_id": MetadataValue.int(snapshot_id),
        }
    )
