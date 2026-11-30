# Protein Atlas

[![CI](https://github.com/RM3006/human-protein-atlas/actions/workflows/ci.yml/badge.svg)](https://github.com/RM3006/human-protein-atlas/actions/workflows/ci.yml)
[![dbt docs](https://github.com/RM3006/human-protein-atlas/actions/workflows/dbt-docs.yml/badge.svg)](https://github.com/RM3006/human-protein-atlas/actions/workflows/dbt-docs.yml)

> A living atlas of every human protein: what it does, who it talks to, what goes wrong when it breaks. Navigated by an AI that taught itself biology from sequence alone.

[Architecture](./ARCHITECTURE.md) · [v2 Plan](./docs/v2_revamp_plan.md) · [Setup](./SETUP.md) · [dbt docs](https://rm3006.github.io/human-protein-atlas/) · **Status**: v1 shipped, v2 revamp planned

> **[Open the live dashboard →](https://human-protein-atlas-cqhrelt2uatfzhyt54udys.streamlit.app/)**
> Search any human protein to see its atlas position, interactome, and clinical profile.

---

## What this is

A multi-source human protein atlas, built on a serverless data platform. Every reviewed human protein in UniProt — about 20,000 of them — gets embedded with Meta's ESM-2 language model, projected down to a 2D map, and joined with interaction, tissue, disease, and drug data from four other public databases. It's all served through a Streamlit UI that queries the warehouse directly, no separate API tier in between. Story cards read in plain English: the 100 most culturally recognizable proteins get hand-written narratives, everything else gets an LLM-generated version, and both look identical in the UI.

Underneath the UI, it's really an exercise in doing data engineering properly on a domain that matters: five public biology databases joined on one shared identifier, strictly typed Python enforced in CI, idempotent pipeline assets, no secrets checked into the repo, schema tests on every join, and an editorial layer the reader never notices.

## What it does

- Maps ~20,000 human proteins to a 2D atlas using ESM-2 `t33_650M` embeddings and UMAP.
- Renders a plain-English story card for any protein: what it does, where in the body, who it talks to, what goes wrong when broken, which drugs target it.
- Cross-references inside story cards are clickable — jump straight from a protein to its interaction partners or drug targets. (Insulin links to its receptor INSR, for instance, because drugs target the receptor, not the hormone itself.)
- Hand-written narratives for the top 100 culturally famous proteins (insulin, hemoglobin, EGFR, TP53, BRCA1, CFTR, etc.); LLM-generated rewrites for the remaining ~20,000.
- Sequence-similarity neighborhood — inspect each protein's top-20 closest neighbors across the human proteome by precomputed ESM-2 cosine similarity.
- Searchable by gene symbol, UniProt accession, or protein name.
- Per-protein amino acid composition tab: full sequence, plus its 20 amino acids ranked by abundance and colored by side-chain chemistry, with essential-amino-acid markers and tooltips.
- 90-second guided tour for first-time visitors.

## Tech stack

| Layer | Tool |
|---|---|
| Language | Python 3.11+ |
| Package manager | `uv` |
| Linter / type checker | `ruff` / `pyright` (strict) |
| Orchestration | Dagster (OSS, self-hosted) |
| Object storage | Cloudflare R2 |
| Storage format | Parquet |
| Warehouse | MotherDuck (cloud DuckDB) |
| Modeling | `dbt-core` + `dbt-duckdb` |
| ML compute | Modal (serverless GPU, A10G) |
| Protein language model | ESM-2 `t33_650M` (Hugging Face) |
| UI | Streamlit (Community Cloud) — queries MotherDuck directly |
| Infrastructure-as-Code | OpenTofu |
| LLM batch rewrites | Claude Haiku (Anthropic API) |

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Public data sources"]
        UP[UniProt]
        ST[STRING-DB]
        HPA[Human Protein Atlas]
        OT[Open Targets]
    end
    subgraph Bronze["Bronze layer"]
        R2[(Cloudflare R2<br/>Parquet)]
    end
    subgraph ML["ML compute"]
        ESM[Modal<br/>ESM-2 t33_650M]
        UMAP[UMAP projection]
    end
    subgraph Stores["Modeled stores"]
        MD[(MotherDuck<br/>star schema)]
    end
    subgraph Serve["Serving"]
        UI[Streamlit UI]
    end

    UP --> R2
    ST --> R2
    HPA --> R2
    OT --> R2
    R2 -->|dbt| MD
    R2 --> ESM
    ESM --> UMAP
    UMAP --> MD
    MD --> UI
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for design decisions and tradeoffs.

## Data sources

All sources are public and permissively licensed. Joined on UniProt accession.

| Source | Provides | License |
|---|---|---|
| [UniProt](https://www.uniprot.org/) | reviewed human proteins, sequences, function text | CC-BY 4.0 |
| [STRING-DB](https://string-db.org/) | protein-protein interactions | CC-BY 4.0 |
| [Human Protein Atlas](https://www.proteinatlas.org/) | tissue and subcellular localization | CC-BY-SA 3.0 |
| [Open Targets](https://platform.opentargets.org/) | diseases + drug-target associations | CC0 |
| [ChEMBL](https://www.ebi.ac.uk/chembl/) (v2) | quantitative drug bioactivity | CC-BY-SA 3.0 |

See [docs/protein_atlas_data_source_manifest.md](./docs/protein_atlas_data_source_manifest.md) for fields, join keys, and refresh cadence, or the [dbt docs site](https://rm3006.github.io/human-protein-atlas/) for column-level definitions and lineage across every model.

## Project structure

```
.
├── AGENTS.md                                # AI agent rules (CLAUDE.md points here)
├── README.md                                # this file
├── ARCHITECTURE.md                          # technical design + decisions
├── SETUP.md                                 # prerequisites and account setup
├── LICENSE                                  # MIT (code)
├── docs/
│   ├── v2_revamp_plan.md                    # active v2 architecture and roadmap
│   ├── protein_atlas_curation_list.md       # 100 hand-curated proteins
│   └── protein_atlas_data_source_manifest.md  # data sources, fields, joins, schema
├── infra/                                   # OpenTofu modules (R2 bucket)
├── pipelines/                               # Dagster project
│   └── atlas/                               # importable package (`import atlas`)
│       ├── definitions.py                   # Dagster code location
│       ├── logging.py                       # project logger
│       ├── assets/ingest/                   # one module per source (uniprot.py)
│       ├── assets/llm/                      # Claude Haiku batch rewrites (rewrites.py)
│       ├── assets/ml/                       # ESM-2 inference (Modal) + embeddings asset
│       ├── resources/                       # shared resources (r2.py)
│       └── tests/                           # fixture-based correctness tests
├── models/                                  # dbt project (sources, staging, marts)
├── apps/
│   └── ui/                                  # Streamlit; queries MotherDuck directly
├── scripts/                                 # verification gate and one-off ops helpers
├── .github/workflows/ci.yml                 # ruff + pyright + pytest + dbt + tofu on every PR
├── .github/workflows/dbt-docs.yml           # publishes dbt docs to GitHub Pages on push to main
├── pyproject.toml
└── .env.example
```

## Quickstart

Prerequisites (accounts, tokens, local tools) are listed in
[SETUP.md](./SETUP.md). Copy `.env.example` to `.env.local`, fill in your
secrets, then:

```bash
uv sync                         # create the venv + install locked deps
uv run python scripts/check.py  # full gate: ruff, pyright, pytest, dbt ci

# Provision the R2 bucket (reads R2 keys from .env.local via TF_VAR_*)
tofu -chdir=infra init
tofu -chdir=infra apply

# Ingest reviewed human UniProt into R2 (~20k rows)
uv run dagster asset materialize --select uniprot_human_reviewed_raw -m atlas.definitions

# Or explore in the Dagster UI
uv run dagster dev -m atlas.definitions
```

## Status

**v1 complete** — [live demo](https://human-protein-atlas-cqhrelt2uatfzhyt54udys.streamlit.app/) · 20,431 proteins · 100 hand-authored narratives · 17,073 LLM rewrites. See [docs/v2_revamp_plan.md](./docs/v2_revamp_plan.md) for the upcoming v2 revamp.

- [x] Part 1 — Foundation + UniProt ingest
- [x] Part 2 — Remaining data sources
- [x] Part 3 — dbt modeling
- [x] Part 4 — ESM-2 inference + UMAP + nearest-neighbor index
- [x] Part 5 — LLM rewrites + curation
- [x] Part 6 — Streamlit UI vertical slice
- [x] Part 7 — Polish: tour and design pass
- [x] Part 8 — Amino acid composition atlas
- [x] Part 9 — Documentation + deploy

## License

Code: [MIT](./LICENSE).

Data attribution to UniProt, STRING-DB, Human Protein Atlas, Open Targets, and ChEMBL under their respective licenses (see Data sources above).
