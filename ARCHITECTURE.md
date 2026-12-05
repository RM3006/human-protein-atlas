# ARCHITECTURE.md — Protein Atlas

This document explains **how** the atlas is built and **why** it's built that way. For
**what** it does, see [README.md](./README.md); for the active v2 revamp plan, see
[docs/v2_revamp_plan.md](./docs/v2_revamp_plan.md).

> **On stack size**: this dataset stays compact (~20k proteins, multi-million-row bioactivity and evidence facts under 1 GB total).
> The multi-cloud stack — Modal, MotherDuck, Cloudflare R2 + R2 Data Catalog (Iceberg), Dagster, dbt — was chosen as a
> deliberate data-engineering architecture exercise, while keeping ongoing hosting at **\$0/month**.
> (Qdrant Cloud was dropped in Part 9 in favor of a precomputed neighbor table; live UI reads were moved off MotherDuck onto R2 Gold Parquet + in-process DuckDB in v2 Phase 1.)

---

## 1. System topology — end-to-end data lifecycle

The atlas is a unified batch lakehouse (`ingest → Iceberg Bronze → MotherDuck Silver/Gold → R2 Serving Parquet`). There is no live request path from a public source or from the public Streamlit UI to MotherDuck — every hop up to serving export runs offline, and public visitors query pre-sorted Parquet files loaded into an in-process read-only DuckDB engine.

```
Public sources                Bronze (R2 Iceberg)         Warehouse (MotherDuck)
──────────────                ───────────────────         ──────────────────────
UniProt REST API  ─HTTPS→     atlas-bronze-iceberg        bronze_sync (local DuckDB 1.5.2 bridge)
STRING TSV.gz     ─HTTPS→     (PyIceberg REST Catalog, ─→ bronze.* tables (dev) / fixtures (ci)
HPA proteome/RNA  ─HTTPS→      atomic snapshots)          ──dbt-duckdb staging (stg_*)──→
gnomAD / Reactome ─HTTPS→                                 Gold star schema + SCD2 snapshots
Open Targets (x7) ─HTTPS→                                 (dim_*, fact_*, mart_*, snapshots.*)
ChEMBL 37 SQLite  ─DuckDB filter→
ClinVar GRCh38    ─HTTPS/IDmap→

ML & LLM branch (acyclic, reads stg_uniprot — never dim_protein)
────────────────────────────────────────────────────────────────
stg_uniprot.sequence ─→ protein_embeddings (Modal A10G ESM-2 t33_650M + local UMAP)
                       ─→ ml.fact_embedding ─→ protein_neighbors ─→ ml.fact_protein_neighbor ─→ Gold marts
stg_clinvar + stg_uniprot ─→ clinvar_esm2_scores (Modal A10G EsmForMaskedLM, 28k cohort)
                       ─→ ml.fact_variant_esm2_score ─→ fact_variant ─→ mart_variant_benchmark*
stg_uniprot.function_raw ─→ protein_llm_rewrites (Claude Haiku 5.5 Batch + Tool Use)
                       ─→ bronze.llm_rewrites ─→ stg_llm_rewrites ─→ dim_protein
stg_uniprot + stg_llm_rewrites ─→ llm_rewrite_eval (200-protein audit) ─→ mart_llm_eval_summary

Serving (0 MotherDuck compute hours/month for public traffic)
─────────────────────────────────────────────────────────────
MotherDuck Gold marts (21 tables) ─export_serving_marts→ r2://atlas-serving/v2/*.parquet (~80.8 MB)
  ─connect_serving (in-process DuckDB, 400 MB cap, conn.cursor())→ Streamlit UI
  (dev toggle: DATA_BACKEND=motherduck connects apps/ui/data.py directly to md:atlas)
```

**Protocols at each boundary**:

| Boundary | Protocol / mechanism |
|---|---|
| Public sources → ingest assets | Paginated HTTPS REST (UniProt), streaming `tar.gz`/`.gz`/`.zip` with `Accept-Encoding: identity` (STRING, HPA, gnomAD, Reactome, ChEMBL), or Parquet reads (Open Targets) |
| ChEMBL 37 SQLite → Bronze | Streaming extract of `chembl_37.db` (`30.48 GB`) into temporary local storage, filtered in ~5.6 s via DuckDB `ATTACH ... (TYPE SQLITE, READ_ONLY)` hash joins to 2,597,207 human single-protein `pchembl_value` rows, then immediate temp deletion |
| Ingest assets → Bronze Iceberg | `IcebergResource` (`PyIceberg` `RestCatalog` against Cloudflare Basin Catalog / R2 Data Catalog) writing atomic snapshots with `source_release` metadata into `bronze.*` |
| Iceberg Bronze → MotherDuck (`bronze_sync`) | Local DuckDB `1.5.2` bridge (`iceberg_scan` with `PyIceberg` metadata lookup) copying each Bronze table into MotherDuck `bronze.<table>` |
| Bronze → Silver/Gold (`dagster-dbt`) | `dbt-duckdb` targeting MotherDuck (`md:atlas` in `dev`, `:memory:` + zero-row Parquet stubs in `ci` via `on-run-start` passthrough views in `models/macros/bronze_views.sql`). Windows Dagster subprocesses invoke dbt via `scripts/dbt_cli.cmd` (`python -W ignore::RuntimeWarning:runpy -m dbt.cli.main`) to avoid `uv` script-trampoline failures |
| Embeddings asset ↔ Modal | `modal.Function.from_name("atlas-esm2", "embed_batch")` + `.map()` — RPC interface keeping `torch`/`transformers` out of local environments |
| Warehouse → Serving R2 | `export_serving_marts` writes 16 pre-sorted ZSTD Parquet files plus `manifest.json` (`total_bytes`, per-table SHA-256) via `R2Resource` (`boto3`, `region="auto"`) to `r2://atlas-serving/v2/`, dropping the 1280-dim `embedding[]` array from `v2/fact_embedding.parquet` |
| Streamlit UI → Serving / Dev | `apps/ui/data.py:connect_serving` downloads `v2/*.parquet` to an ephemeral local cache (`download_serving_parquets`) and registers read-only views in in-process DuckDB (`memory_limit='400MB'`, `threads=2`) queried via per-call `conn.cursor()` — or switches to MotherDuck when `DATA_BACKEND=motherduck` |

**Orchestration**: Self-hosted OSS Dagster (`pipelines/atlas/definitions.py`) binds `R2Resource` (`r2`, `r2_serving`), `IcebergResource` (`iceberg`), and `DbtCliResource` (`dbt`), wiring all `ingest`, `bronze_sync`, `@dbt_assets`, `ml`, `llm`, and `export_serving_marts` assets into one acyclic graph alongside `AssetChecks` (`pipelines/atlas/assets/checks.py`) and `upstream_release_sensor` (`pipelines/atlas/sensors.py`).

---

## 2. Codebase directory tour

| Path | Domain |
|---|---|
| `infra/` | OpenTofu (`main.tf`/`providers.tf`/`variables.tf`/`outputs.tf`). Provisions `atlas-raw` (AWS S3-compatible provider) plus Cloudflare-provider `atlas-bronze-iceberg` (default jurisdiction + Basin Catalog + 7-day multipart cleanup) and `atlas-serving`. |
| `pipelines/atlas/assets/ingest/` | 1 asset per dataset: `uniprot.py`, `string.py`, `hpa.py` (`hpa_proteome_raw`, `hpa_tissue_consensus_raw`), `gnomad.py`, `reactome.py`, `clinvar.py` (`clinvar_variants_raw`), `chembl.py` (`chembl_targets_raw`, `chembl_bioactivity_raw`), `opentargets.py` (`ot_targets_raw`, `ot_diseases_raw`, `ot_associations_raw`, `ot_associations_datasource_raw`, `ot_drugs_raw`, `ot_drug_molecules_raw`, `ot_drug_moa_raw`, `ot_associations_history_raw`, `ot_drug_phase_history_raw`). |
| `pipelines/atlas/assets/warehouse/` | `bronze_sync.py` (17 Iceberg → MotherDuck bridge assets), `dbt_assets.py` (`@dbt_assets` + `AtlasDbtTranslator` connecting `bronze.llm_rewrites`, `bronze.llm_rewrite_eval`, and `ml.*`), `serving_export.py` (`export_serving_marts`). |
| `pipelines/atlas/assets/checks.py` | Dagster `AssetChecks`: 19 Iceberg snapshot checks plus `check_dim_protein_quality_gate`, `check_fact_protein_disease_mapping_coverage`, and `check_esm2_clinvar_benchmark_auroc`. |
| `pipelines/atlas/assets/ml/` | `embeddings.py` (ESM-2 `t33_650M` + UMAP → `ml.fact_embedding`), `neighbors.py` (top-20 exact cosine neighbors → `ml.fact_protein_neighbor`), `clinvar_scoring.py` (28k stratified ClinVar cohort → `ml.fact_variant_esm2_score`), `modal_esm2.py` (GPU container app with `embed_batch` + `score_variants_batch`, excluded from local Pyright). |
| `pipelines/atlas/assets/llm/` | `rewrites.py` (`claude-haiku-5-5` Batch API + forced Tool Use → `bronze.llm_rewrites`), `eval_rewrites.py` (200-protein deterministic + entailment audit → `bronze.llm_rewrite_eval`). |
| `pipelines/atlas/resources/` | `iceberg.py` (`IcebergResource` PyIceberg `RestCatalog` wrapper), `r2.py` (`R2Resource` boto3 wrapper), `http.py` (shared streaming `IterBytesIO`). |
| `pipelines/atlas/sensors.py` | `upstream_release_sensor` monitoring UniProt `x-uniprot-release` header and Open Targets EBI FTP directory releases. |
| `models/staging/` | 20 Silver views (`stg_*`), each reading `{{ source('bronze', ...) }}` and backed by MotherDuck tables in `dev` or zero-row Parquet fixtures in `ci`/`docs` (`on-run-start` views). |
| `models/snapshots/` | SCD Type 2 snapshots tracking changes across historical Open Targets releases (`25.03` → `25.09` → `26.03`): `snap_drug_target_phase.sql` and `snap_disease_evidence.sql`. |
| `models/marts/` | 18 contract-enforced (`contract: enforced: true`) Gold tables: dimensions (`dim_protein`, `dim_disease`, `dim_drug`), facts (`fact_protein_tissue`, `fact_interaction`, `fact_protein_disease`, `fact_protein_disease_evidence`, `fact_protein_aa_composition`, `fact_drug_target_disease`, `fact_bioactivity`, `fact_pathway_membership`, `fact_variant`), and pre-joined serving marts (`mart_target_prioritization`, `mart_atlas_points`, `mart_variant_benchmark`, `mart_variant_benchmark_curves`, `mart_druggability_transfer`, `mart_llm_eval_summary`). All cross-source joins use `uniprot_accession`. |
| `models/seeds/` | `seed_amino_acids.csv` (20-row glossary), `dim_protein_editorial.csv` (100 curated narratives), `family_group_map.csv` (protein-family buckets for UMAP coloring). |
| `models/analyses/protein_story_card.sql` | Canonical single-protein story-card query (`LIST(STRUCT(...))` nesting), compiled/validated in dbt without materialization; `apps/ui/data.py`'s `STORY_CARD_SQL` mirrors this shape. |
| `models/tests/` & `_unit_tests.yml` | Singular real-data assertions and dbt unit tests covering grain, range, uniqueness, Tau specificity, recursive EFO lineage, and evidence joins. |
| `apps/ui/` | `data.py` (R2 Parquet + in-process DuckDB serving adapter with `DATA_BACKEND=motherduck` dev toggle), `app.py` (Streamlit UI), `render.py` (formatting helpers), `tour.py` (90s guided tour), `requirements.txt` (8 pinned deploy packages for Streamlit Community Cloud). |
| `scripts/` | `check.py` (unified verification gate: `ruff`, `pyright`, `pytest`, `dbt parse (ci)`, `dbt build (ci)`), `dbt_cli.cmd` (Windows dbt entrypoint for Dagster subprocesses). |
| `.github/workflows/` | `ci.yml` (`scripts/check.py --py`, `scripts/check.py --dbt`, OpenTofu fmt/validate), `dbt-docs.yml` (GitHub Pages deploy from `docs` fixtures), `keep-app-alive.yml` (Chromium session every 10h), `repo-heartbeat.yml` (59-day empty commit guard). |

---

## 3. Core architectural decisions — used / considered / why

### Bronze as Apache Iceberg (R2 Data Catalog), synced to MotherDuck via local DuckDB bridge
- **Used**: Bronze tables (`bronze.*`) are written as atomic Apache Iceberg snapshots into Cloudflare R2 Data Catalog (`atlas-bronze-iceberg`) via `IcebergResource`, then synced into MotherDuck `bronze.*` tables by `bronze_sync` using local DuckDB `1.5.2` (`iceberg_scan`).
- **Considered**: (1) Keeping plain overwritten Parquet files in `r2://atlas-raw/`; (2) having MotherDuck attach Basin Catalog directly via `ATTACH ... TYPE ICEBERG`; (3) keeping Silver/Gold/snapshots in Iceberg instead of MotherDuck.
- **Why**: Iceberg adds release snapshots, field-ID schema evolution, and time travel (`ot_associations_history` / `ot_drug_phase_history`) on Bronze without vendor lock-in. Live testing showed MotherDuck's server-side `ATTACH ... TYPE ICEBERG` fails against Basin Catalog (`No version was provided and no version-hint could be found`), so `bronze_sync` bridges via local DuckDB (`Option A`) into MotherDuck `bronze.*` tables rather than abandoning Iceberg on Bronze. Silver/Gold tables and `dbt snapshots` remain in MotherDuck because DuckDB Iceberg does not support `MERGE INTO` or `ALTER TABLE`.

### Separating analytical warehouse (MotherDuck) from public serving (R2 Parquet + in-process DuckDB)
- **Used**: MotherDuck runs dbt builds and snapshots; `export_serving_marts` writes 16 sorted ZSTD Parquet tables (`74.94 MB`) + `manifest.json` to `r2://atlas-serving/v2/`. Streamlit (`apps/ui/data.py`) caches them locally and queries an in-process read-only DuckDB connection (`memory_limit='400MB'`, `threads=2`, per-query `conn.cursor()`). `DATA_BACKEND=motherduck` remains available for local warehouse debugging.
- **Considered**: Continuing v1's direct `duckdb.connect("md:atlas?...")` behind a process-wide `threading.Lock` on every public Streamlit session.
- **Why**: Eliminates MotherDuck cold-start wake-up failures and keeps public visitor compute at **0 MotherDuck hours/month** while staying safely under Streamlit Cloud's 1 GB RAM limit. Projecting `fact_embedding` in `v2/fact_embedding.parquet` to `(uniprot_accession, umap_x, umap_y)` drops the 92 MB 1280-dim float vector from the UI download because nearest neighbors are precomputed in `fact_protein_neighbor`.

### Acyclic `dagster-dbt` graph (`stg_uniprot` → ML/LLM → Gold marts)
- **Used**: `protein_embeddings`, `protein_neighbors`, and `protein_llm_rewrites` sit downstream of `stg_uniprot` (and `AtlasDbtTranslator` routes `bronze.llm_rewrites`, `ml.fact_embedding`, and `ml.fact_protein_neighbor` back into `atlas_dbt_assets`), feeding Gold models (`dim_protein`, `mart_target_prioritization`, `mart_atlas_points`) inside one unified graph.
- **Considered**: Keeping ML/LLM reading Gold `dim_protein` and executing dbt outside Dagster.
- **Why**: Reading `dim_protein` created a cycle because `dim_protein` itself consumes LLM rewrites (`function_friendly`, `tagline`) and Gold marts consume `ml.fact_embedding` / `ml.fact_protein_neighbor`. Moving ML/LLM inputs upstream to `stg_uniprot` keeps the entire build reproducible in a single Dagster run.

### `uniprot_accession` as the only cross-database join key
- **Used**: Every cross-source mart joins on `uniprot_accession`; `amino_acid_code` (`seed_amino_acids`) is an intra-protein glossary lookup key only.
- **Considered**: Gene symbol.
- **Why**: Gene symbols are many-to-many with UniProt entries and drift across releases. Non-UniProt sources resolve deterministically in ingest/staging: STRING ENSP via 4-tier alias resolution (`~99.78%`), Open Targets `ENSG*` via `proteinIds[type=uniprot_swissprot]`, gnomAD `ENSG*` (preferring MANE Select, then canonical) and HPA `rna_tissue_consensus` `ENSG*` via `stg_uniprot.ensembl_gene_id`, and ChEMBL via `component_sequences.accession`.

### ChEMBL 37 quantitative bioactivity ingested via local DuckDB SQLite scan (reversed v1 deferral)
- **Used (Phase 2)**: `chembl_targets_raw` ingests `chembl_uniprot_mapping.txt` (preferring `SINGLE PROTEIN` targets); `chembl_bioactivity_raw` extracts `chembl_37.db` (`30.48 GB`) into temporary local space, filters via DuckDB hash joins (`_filter_via_duckdb`: `Homo sapiens`, `SINGLE PROTEIN`, `pchembl_value IS NOT NULL`, `cs.accession IS NOT NULL`) to **2,597,207** Bronze rows in ~5.6 s, deletes the temporary SQLite DB immediately, and aggregates in `fact_bioactivity` (`2,027,554` rows, `MEDIAN(pchembl_value)`, `assay_count`, `min_ic50_nm`).
- **Considered**: Running the 6-way bioactivity join in Python `sqlite3` (stalled 35+ minutes on an `td` × `cs` nested-loop scan and random disk seeks), fetching REST slices for only 100 proteins, or paying external batch compute.
- **Why**: DuckDB's vectorized hash joins over local SSD scan the 30.48 GB SQLite file in ~5.6 s at \$0 compute and capture full proteome potency across `4,717` human proteins rather than capping at 100 curated proteins.

### MotherDuck + dbt-duckdb warehouse & `dbt snapshots` for quarterly OT history
- **Used**: `dbt-duckdb` builds `md:atlas` with `duckdb==1.5.2` (pinned to MotherDuck's server extension cap) and `contract: enforced: true` on all 13 Gold tables. `snap_drug_target_phase` and `snap_disease_evidence` step sequentially across Open Targets releases (`25.03` → `25.09` → `26.03`) using `ot_associations_history` and `ot_drug_phase_history`.
- **Considered**: Overwriting Open Targets tables cleanly with zero history or using heavier cloud warehouses.
- **Why**: Stepping `dbt snapshots` against normalized historical Open Targets schemas (`output/known_drug/` in `25.03`/`25.09` vs `output/clinical_target/` in `26.03`) captures clinical phase transitions and evidence-score shifts while fitting inside MotherDuck's free tier.

### Zero-credential CI and public dbt docs from Bronze fixture stubs
- **Used**: CI (`--target ci` in-memory DuckDB) and `.github/workflows/dbt-docs.yml` (`--target docs` file-based DuckDB) build all staging views, snapshots, unit tests, and Gold marts against zero-row Parquet stubs generated by `models/fixtures/build_bronze_stubs.py`.
- **Considered**: Connecting public CI or docs builds to MotherDuck.
- **Why**: Exposes zero warehouse credentials while preserving full schema contract validation, unit tests, and column-level lineage in published dbt docs (`models/tests/` uses `--exclude tag:real_data` in CI only for production volume/cardinality assertions).

### Remaining v1 architectural invariants preserved in v2 Phases 1–2
- **Precomputed ESM-2 embeddings & top-20 neighbors**: `modal_esm2.py` (`facebook/esm2_t33_650M_UR50D`, fp16, A10G GPU, 1022-residue context cap) + CPU UMAP + exact brute-force numpy cosine top-20 (`fact_protein_neighbor`) — zero live ML inference or vector DB dependencies in UI reads.
- **No API tier between Streamlit and data stores**: `apps/ui/data.py` reads directly from local R2 Parquet views (or MotherDuck dev toggle), keeping `models/analyses/protein_story_card.sql` as the canonical SQL specification and `apps/ui/requirements.txt` as an 8-package deploy subset.
- **Ligand → receptor → drug navigation**: Drugs attach strictly to molecular targets (`fact_drug_target_disease`), never synthesized across undirected STRING PPI edges.
- **Two-tier editorial content, one UI**: `dim_protein.is_curated` distinguishes the 100 hand-written narratives (`dim_protein_editorial.csv`) from Claude Haiku batch rewrites (`bronze.llm_rewrites`), rendered identically.

---

## 4. Technical constraints and boundaries

- **Dataset ceiling**: UniProt ingest is filtered to `reviewed:true AND organism_id:9606` (**20,429** live rows in `dim_protein` as of `2026_01` after `20,431` in initial v1 load; **20,428** rows in `mart_atlas_points` joined to `ml.fact_embedding`). Downstream joins remain bounded by reviewed human UniProt accessions.
- **Verified Phase 2–3 volumes & benchmarks**:
  - `dim_protein`: `20,429` (`chembl_target_id`: `6,244`, `loeuf_score`/`pli_score`: `17,608`, `tissue_specificity_tau`: `18,970`, `top_tissue`: `19,247` non-null)
  - `dim_disease`: `47,030` (`47,030` non-null `therapeutic_area` and `ontology_depth`)
  - `dim_drug`: `4,704`
  - `fact_protein_tissue`: `981,037` rows (`ntpm`, `tissue_rank`)
  - `fact_interaction`: `226,495` rows (`combined_score >= 700`, unordered canonical pairs)
  - `fact_protein_disease`: `697,330` rows (`overall_score >= 0.1`); `fact_protein_disease_evidence`: `4,346,458` rows (`1,799,500` non-null `genetic_score`)
  - `fact_drug_target_disease`: `119,762` rows (`119,762` non-null `mechanism_of_action` and `action_type`)
  - `fact_bioactivity`: `2,027,554` rows across `4,717` proteins (from `2,597,207` Bronze ChEMBL 37 rows)
  - `fact_pathway_membership`: `136,563` rows across `11,376` proteins (`144,589` Bronze Reactome rows)
  - `fact_variant`: `201,916` coordinate-verified ClinVar GRCh38 missense variants across `15,002` proteins (from `218,678` Bronze rows)
  - `mart_variant_benchmark` (`142` rows): `28,000`-variant ESM-2 zero-shot benchmark (`15,376` pathogenic, `12,624` benign) achieves global **ROC-AUC = `0.9101`**, **PR-AUC = `0.9343`** (median LLR `-8.033` pathogenic vs `-0.867` benign), and **macro-average ROC-AUC = `0.9171`** across `140` balanced genes; `mart_variant_benchmark_curves` (`202` rows)
  - `mart_druggability_transfer`: `15,923` `(undrugged, drugged_neighbor)` pairs (`>= 0.85` ESM-2 similarity) across `6,878` undrugged disease targets (`2,948` same-Pfam, `12,975` cross-Pfam)
  - `mart_llm_eval_summary` (`200` stratified proteins audited on `claude-haiku-5-5`): `faithful = 0.930`, `accessible = 0.855`, `deterministic_pass = 0.980` (`no_em_dash = 1.000`, `no_tag_leak = 1.000`, `tagline <= 20 words = 0.980`)
  - `mart_target_prioritization`: `697,330` rows with uncapped KPIs (`DRD2` / `P14416` shows `total_drugs_phase3plus = 97`, `total_diseases = 202`)
  - `snapshots.snap_drug_target_phase` (`25.03`: `10,599` / `1,733` closed; `26.03`: `4,514` open) and `snapshots.snap_disease_evidence` (`25.03`: `445,475` closed; `25.09`: `394,897` / `394,885` closed; `26.03`: `697,352` open)
- **Storage footprint (< 3 GB budget ceiling)**: MotherDuck `atlas` = **871.7 MiB**; Cloudflare R2 serving (`atlas-serving/v2/`, 21 tables) = **80.78 MB**. Combined storage stays well under the 3 GB ceiling.
- **DuckDB pin & serving cap**: `duckdb==1.5.2` is pinned to MotherDuck's server extension cap. Streamlit serving sets `memory_limit='400MB'`, `threads=2`, and uses per-call `conn.cursor()` for concurrency without a global lock.
- **Modal & ESM-2 window**: A10G GPU (`max_containers=5`, `timeout=3600`s, batches of 128 in fp16), 1022-residue truncation for `embed_batch` and variant-centered 1022-residue windowing (`extract_centered_window`) for `score_variants_batch`.
- **Streamlit Community Cloud**: Keep-alive relies on `.github/workflows/keep-app-alive.yml` (Playwright WebSocket open every 10h) and `.github/workflows/repo-heartbeat.yml` (59-day guard). `apps/ui/requirements.txt` must stay version-synced with `pyproject.toml` / `uv.lock` (checked automatically by `apps/ui/tests/test_requirements_sync.py`).
- **Verification gate**: `uv run python scripts/check.py` (`ruff check`, `ruff format --check`, `pyright --strict`, `129` pytest tests, `dbt parse (ci)`, `dbt build (ci)` `274` checks) must pass cleanly before merge.
