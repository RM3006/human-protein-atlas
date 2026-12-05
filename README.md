# Protein Atlas

[![CI](https://github.com/RM3006/human-protein-atlas/actions/workflows/ci.yml/badge.svg)](https://github.com/RM3006/human-protein-atlas/actions/workflows/ci.yml)
[![dbt docs](https://github.com/RM3006/human-protein-atlas/actions/workflows/dbt-docs.yml/badge.svg)](https://github.com/RM3006/human-protein-atlas/actions/workflows/dbt-docs.yml)

> A living atlas of every reviewed human protein: sequence embeddings, quantitative tissue expression, interactions, constraint, pathways, diseases, and drug bioactivity.

[Architecture](./ARCHITECTURE.md) · [v2 Plan](./docs/v2_revamp_plan.md) · [Setup](./SETUP.md) · [dbt docs](https://rm3006.github.io/human-protein-atlas/) · **Status**: v1 + v2 Phases 1–3 shipped (lakehouse + multi-omics + ClinVar/ESM-2 benchmark & Haiku 5.5 eval), Phases 4–5 planned

> **[Open the live dashboard →](https://human-protein-atlas-cqhrelt2uatfzhyt54udys.streamlit.app/)**
> Search any human protein to inspect its atlas position, interactome, sequence composition, and clinical profile.

---

## What this is

A multi-source human protein atlas built on an open lakehouse stack at \$0/month ongoing cost. Every reviewed human protein in UniProt (~20,429 live entries) is embedded with Meta's ESM-2 language model, projected to a 2D map with UMAP, and joined on `uniprot_accession` across eight public biological databases: UniProt, STRING-DB, Human Protein Atlas, Open Targets (plus 3-release historical SCD2 snapshots), ChEMBL 37, gnomAD v4.1, Reactome, and ClinVar (GRCh38 missense).

Bronze tables land as atomic Apache Iceberg snapshots on Cloudflare R2 Data Catalog (`PyIceberg`), sync via a local DuckDB bridge into MotherDuck where `dbt-duckdb` enforces Gold model contracts and SCD Type 2 history, and export to sorted ZSTD Parquet files on Cloudflare R2. The Streamlit app queries those Parquet files via an in-process read-only DuckDB engine capped at 400 MB RAM, keeping public serving at zero MotherDuck compute hours per month.

## What it does (shipped)

- Maps ~20,400 reviewed human proteins to a 2D atlas using precomputed ESM-2 `t33_650M` embeddings and UMAP.
- Renders a plain-English story card for any protein (`P01308`, `P14416`, `P02452`, etc.): summary, subcellular/tissue context, high-confidence STRING partners, Open Targets diseases, and clinical drugs targeting it (insulin links straight to its receptor INSR rather than synthesizing drug edges across undirected PPI links).
- Combines 100 hand-written narratives ([curation list](./docs/protein_atlas_curation_list.md)) with Claude Haiku batch rewrites across the remaining proteome, rendered identically.
- Explores sequence-similarity neighborhoods via each protein's precomputed top-20 exact ESM-2 cosine neighbors.
- Displays a per-protein amino acid composition tab (full sequence + 20 residues ranked by abundance and colored by side-chain chemistry, with essential amino acid markers).
- Includes a 90-second guided tour and deep links (`?accession=...`).
- Populates v2 warehouse marts in MotherDuck & `r2://atlas-serving/v2/` (`fact_protein_tissue`, `fact_bioactivity`, `fact_pathway_membership`, `fact_protein_disease_evidence`, `fact_variant`, `mart_target_prioritization`, `mart_atlas_points`, `mart_variant_benchmark`, `mart_druggability_transfer`, `mart_llm_eval_summary`, and 3-release `dbt snapshots`); multi-page UI views are tracked in [docs/v2_revamp_plan.md](./docs/v2_revamp_plan.md).

## Tech stack

| Layer | Tool |
|---|---|
| Language | Python 3.11+ |
| Package manager | `uv` |
| Linter / type checker | `ruff` / `pyright` (strict) |
| Orchestration | Dagster (`dagster-dbt`, sensors, `AssetChecks`) |
| Bronze Lakehouse | Apache Iceberg (`PyIceberg` on Cloudflare R2 Data Catalog) |
| Warehouse & Snapshots | MotherDuck (cloud DuckDB `1.5.2`) + `dbt-duckdb` |
| Public UI Serving | Cloudflare R2 Gold Parquet (`v2/`) + in-process DuckDB (`400MB` cap) |
| ML compute | Modal (serverless GPU, A10G) |
| Protein language model | ESM-2 `t33_650M` (Hugging Face) |
| UI | Streamlit (Community Cloud; `DATA_BACKEND=motherduck` dev toggle) |
| Infrastructure-as-Code | OpenTofu (`aws` + `cloudflare` providers) |
| LLM batch rewrites & eval | Claude Haiku 5.5 (`claude-haiku-5-5`, Anthropic Batch API + Tool Use) |

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Public data sources (8)"]
        UP[UniProt & HPA]
        ST[STRING-DB v12]
        OT[Open Targets 25.03–26.03]
        CH[ChEMBL 37]
        GN[gnomAD v4.1, Reactome & ClinVar]
    end
    subgraph Bronze["Bronze Lakehouse"]
        ICE[(Cloudflare R2 Data Catalog<br/>Apache Iceberg)]
    end
    subgraph Transform["Warehouse & Compute (Dagster + dbt)"]
        SYNC[Local DuckDB bridge<br/>bronze_sync]
        STG[dbt Staging Views]
        ESM[Modal ESM-2 + UMAP,<br/>Neighbors & ClinVar LLR]
        LLM[Claude Haiku 5.5 Batch<br/>+ 200-Protein Eval]
        MD[(MotherDuck Gold<br/>Star Schema & SCD2)]
    end
    subgraph Serve["$0 Public Serving"]
        R2S[(Cloudflare R2<br/>atlas-serving/v2 Parquet)]
        DUCK[In-Process DuckDB<br/>400 MB cap]
        UI[Streamlit UI]
    end

    Sources -->|PyIceberg| ICE --> SYNC --> MD
    MD --> STG
    STG --> ESM --> MD
    STG --> LLM --> MD
    STG --> MD
    MD -->|export_serving_marts| R2S --> DUCK --> UI
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for design decisions, trade-offs, and verified storage/row metrics.

## Data sources

All eight active sources are public, permissively licensed, and joined strictly on `uniprot_accession`.

| Source | Provides | License |
|---|---|---|
| [UniProt](https://www.uniprot.org/) (`2026_01`) | Reviewed human proteins, sequences, function text, cross-references | CC-BY 4.0 |
| [STRING-DB](https://string-db.org/) (`v12.0`) | High-confidence protein-protein interactions (`combined_score >= 700`) | CC-BY 4.0 |
| [Human Protein Atlas](https://www.proteinatlas.org/) (`v24`) | Subcellular localization, protein classes, consensus RNA expression (`nTPM` & Tau) | CC-BY-SA 3.0 |
| [Open Targets](https://platform.opentargets.org/) (`25.03`–`26.03`) | Disease EFO hierarchy, multi-channel evidence, clinical drugs, MoA, tractability, safety | CC0 |
| [ChEMBL](https://www.ebi.ac.uk/chembl/) (`v37`) | Quantitative human single-protein bioactivity (`pchembl_value`, `IC50`/`Ki`) & target IDs | CC-BY-SA 3.0 |
| [gnomAD](https://gnomad.broadinstitute.org/) (`v4.1`) | Gene constraint metrics (`LOEUF`, `pLI`, `mis_z`) preferring MANE Select transcripts | ODbL / CC-BY 4.0 |
| [Reactome](https://reactome.org/) | Human protein-to-pathway memberships (`UniProt2Reactome_All_Levels`) | CC0 |
| [ClinVar](https://www.ncbi.nlm.nih.gov/clinvar/) (`2026-11-30`) | Coordinate-verified GRCh38 missense pathogenic/benign variants (`201,916` rows) | Public domain |

See [docs/protein_atlas_data_source_manifest.md](./docs/protein_atlas_data_source_manifest.md) for schemas, join keys, gotchas, and refresh instructions, or the [dbt docs site](https://rm3006.github.io/human-protein-atlas/) for column-level lineage.

## Project structure

```
.
├── AGENTS.md                                # AI agent invariants and dev conventions
├── README.md                                # this file
├── ARCHITECTURE.md                          # technical design, ADRs, verified boundaries
├── SETUP.md                                 # prerequisites, accounts, env vars
├── LICENSE                                  # MIT (code)
├── docs/
│   ├── v2_revamp_plan.md                    # active v2 roadmap (Phases 1-3 complete, 4-5 next)
│   ├── protein_atlas_curation_list.md       # 100 hand-curated proteins
│   └── protein_atlas_data_source_manifest.md  # sources, fields, joins, schemas, refresh
├── infra/                                   # OpenTofu modules (R2 + R2 Data Catalog buckets)
├── pipelines/                               # Dagster project
│   └── atlas/                               # importable package (`import atlas`)
│       ├── definitions.py                   # Dagster Definitions (assets, checks, sensor)
│       ├── sensors.py                       # upstream UniProt + Open Targets release sensor
│       ├── logging.py                       # project logger
│       ├── assets/ingest/                   # Iceberg ingest modules (8 biological sources)
│       ├── assets/warehouse/                # bronze_sync.py, dbt_assets.py, serving_export.py
│       ├── assets/checks.py                 # Iceberg snapshot & Gold quality AssetChecks
│       ├── assets/llm/                      # Claude Haiku 5.5 batch rewrites & 200-protein eval
│       ├── assets/ml/                       # ESM-2 Modal inference, UMAP, neighbors, ClinVar LLR
│       ├── resources/                       # IcebergResource, R2Resource, IterBytesIO
│       └── tests/                           # 129-test unit/integration pytest suite across pipelines & UI
├── models/                                  # dbt project (sources, staging, snapshots, marts, tests)
├── apps/
│   └── ui/                                  # Streamlit app + R2 Parquet/MotherDuck serving adapter
├── scripts/                                 # check.py verification gate & Windows dbt_cli.cmd wrapper
├── .github/workflows/                       # CI, dbt-docs GitHub Pages, keep-alive, heartbeat
├── pyproject.toml
└── .env.example
```

## Quickstart

Prerequisites (accounts, tokens, local tools) are listed in [SETUP.md](./SETUP.md). Copy `.env.example` to `.env.local`, fill in your secrets, then:

```bash
uv sync                         # create the venv + install locked deps
uv run python scripts/check.py  # full gate: ruff, pyright, pytest (129 tests), dbt ci (274 checks)

# Provision R2 buckets and R2 Data Catalog (reads creds via TF_VAR_* / Cloudflare env)
tofu -chdir=infra init
tofu -chdir=infra apply

# Materialize an ingest + sync asset into R2 Iceberg & MotherDuck
uv run dagster asset materialize --select uniprot_human_reviewed_raw,bronze/uniprot -m atlas.definitions

# Launch the local Dagster UI
uv run dagster dev -m atlas.definitions
```

## Status

**v1 + v2 Phases 1–3 shipped** — [live demo](https://human-protein-atlas-cqhrelt2uatfzhyt54udys.streamlit.app/) · **20,429** live reviewed proteins · **2,027,554** ChEMBL bioactivity aggregates · **201,916** ClinVar missense variants (`0.9101` ESM-2 AUROC) · **871.7 MiB** MotherDuck + **80.78 MB** R2 serving (< 3 GB budget).

- [x] v1 Parts 1–9 — Foundation, core sources, dbt warehouse, ESM-2 + UMAP + neighbors, LLM rewrites, Streamlit UI, AA composition, deploy
- [x] v2 Phase 1 — DE Foundation: R2 Data Catalog (Apache Iceberg Bronze), unified `dagster-dbt`, `bronze_sync`, R2 Gold Parquet serving export + adapter
- [x] v2 Phase 2 — Life Science Expansion: HPA quantitative RNA tissues + Tau, gnomAD v4.1, Reactome, ChEMBL 37, Open Targets MoA/datasource/tractability/safety + 3-release SCD2 snapshots, `mart_target_prioritization`, `mart_atlas_points`
- [x] v2 Phase 3 — Applied AI & Bioinformatics (ClinVar missense + ESM-2 zero-shot `0.9101` ROC-AUC, `mart_druggability_transfer`, `claude-haiku-5-5` Tool Use + 200-protein eval)
- [ ] v2 Phase 4 — Streamlit Multi-Page Workbench Overhaul (`st.navigation`, 3D AlphaFold viewer, true PPI subnetwork, ChEMBL heatmap)
- [ ] v2 Phase 5 — Operational Polish & Portfolio Packaging (release workflow automation, cloud deploy verification, final docs refresh)

## License

Code: [MIT](./LICENSE).

Data attribution to UniProt, STRING-DB, Human Protein Atlas, Open Targets, ChEMBL, gnomAD, Reactome, and ClinVar under their respective licenses.
