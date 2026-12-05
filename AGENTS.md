# AGENTS.md — Protein Atlas

A $0/month Therapeutic Target Intelligence and Druggability Workbench covering all ~20,431 reviewed human proteins across UniProt, STRING, HPA, Open Targets, ChEMBL, gnomAD, ClinVar, Reactome, and AlphaFold DB.

## Hard Invariants

1. **Budget ceiling**: $0/month ongoing. Keep total storage under 3 GB across R2 and MotherDuck, Modal within free credits, and public Streamlit serving at 0 MotherDuck compute hours.
2. **Join key**: Every cross-database join uses `uniprot_accession`. Never join across sources on gene symbol.
3. **Storage boundaries (v2)**:
   - **Bronze**: Apache Iceberg on Cloudflare R2 Data Catalog (`PyIceberg`, append/overwrite per release).
   - **Silver/Gold**: MotherDuck + `dbt-duckdb` (`dbt snapshots`, enforced contracts on Gold marts).
   - **UI Serving**: Sorted Gold Parquet on R2 (`atlas-serving/v2/`) queried via in-process read-only DuckDB (`memory_limit='400MB'`, per-query `conn.cursor()`, peak RSS < 500 MB; `DATA_BACKEND=motherduck` dev toggle).
4. **Acyclic DAG**: ML and LLM assets read `stg_uniprot` (never `dim_protein`), feeding downstream into Gold marts inside one unified `dagster-dbt` graph.
5. **Idempotent assets**: Every Dagster asset and dbt model is safe to rerun without manual cleanup.
6. **No invented data**: Missing source field → `NULL`. Never synthesize facts or infer drug-ligand links across undirected PPI edges.
7. **No secrets in code**: Env vars or gitignored `.env.local` only.
8. **No CSV in pipelines**: Use Parquet/Iceberg, warehouse tables, or typed clients (`models/seeds/` is the only exception).
9. **Dependencies**: Check `pyproject.toml` and `docs/v2_revamp_plan.md` first; ask before adding unplanned dependencies.

## Code Conventions

- Python 3.11+, `uv`, `polars` (not `pandas`), `pathlib.Path` (not `os.path`), strict type hints on every signature.
- Package import path is `atlas` (mapped from `pipelines/atlas/`). No `print` in production paths; use `from atlas.logging import logger`.
- Every Dagster asset has a fixture-based correctness test checking values (not just "runs without error") and a docstring stating (1) output, (2) dependencies, and (3) destination.
- Keep `apps/ui/requirements.txt` version-synced with `pyproject.toml` for the UI package subset.

## Verification Gate (Must Pass Before Merge)

```powershell
uv run python scripts/check.py          # full gate: ruff, pyright, pytest (incl. UI reqs sync), dbt ci
uv run python scripts/check.py --py     # Python checks only
uv run python scripts/check.py --dbt    # dbt CI checks only
```

Use `uv run --no-sync python scripts/check.py` inside offline environments.

## Non-Obvious Gotchas

- **Dagster assets**: Never use `from __future__ import annotations` in asset modules (Dagster's runtime type validator rejects stringized hints).
- **Streaming `.gz` with `httpx`**: Pass `Accept-Encoding: identity` so `httpx` does not pre-decompress before `gzip.open`.
- **MotherDuck R2 secret**: Persistent R2 secret requires `REGION 'auto'` (default `eu-central-1` fails against R2 with HTTP 400).
- **DuckDB version pin**: `duckdb==1.5.2` is pinned to MotherDuck's server extension cap; do not bump without verifying MotherDuck compatibility.
- **dbt real-data runs**: Always run `dbt build --target dev` (not `dbt run`), because marts `ref()` `models/seeds/`.
- **Zero-credential CI**: Staging models read `{{ source('bronze', ...) }}` via `on-run-start` passthrough views backed by `models/fixtures/bronze/` in `--target ci`.

## On-Demand Reference Docs

| Need | File |
|---|---|
| Active v2 architecture, phases, and acceptance criteria | `docs/v2_revamp_plan.md` |
| System topology and historical ADRs | `ARCHITECTURE.md` |
| Source schemas, join keys, and refresh cadence | `docs/protein_atlas_data_source_manifest.md` |
| Hand-curated 100-protein editorial list | `docs/protein_atlas_curation_list.md` |
| Locked v2 Streamlit UI design contract | `.agents/rules/ui-design.md` |

Update `README.md`, `ARCHITECTURE.md`, and `docs/protein_atlas_data_source_manifest.md` at **phase milestones**, not on every commit.

## When Unsure

Stop and ask. On unexpected upstream schemas or values, fail loudly with a clear error rather than silently coercing.
