# Protein Atlas v2 — Finalized Revamp Plan (Option A: Optimized Streamlit Workbench)

## 0. Locked Architecture Decisions

| Decision | Choice | Rationale & Guardrail |
|---|---|---|
| **UI Serving Layer** | **R2 Gold Parquet + In-Process DuckDB** in Streamlit | Sub-20 ms local queries, zero MotherDuck wake-up errors, **0 MotherDuck compute hours/month** burned by public visitors, no `_query_lock`. Guardrail: `memory_limit='400MB'`, pre-aggregated sorted serving marts, peak-RAM pytest check < 500 MB, `ttl="6h"` cache refresh, `DATA_BACKEND=motherduck` dev toggle. |
| **Bronze Storage Format** | **Apache Iceberg on Cloudflare R2 Data Catalog** (`PyIceberg`) | Atomic release snapshots, schema evolution by field ID, native time travel (`AT (VERSION => ...)`), high Big Tech DE signal. Guardrail: Iceberg strictly on **Bronze** (append/overwrite per release via `PyIceberg`); **Silver/Gold + `dbt snapshots` stay in MotherDuck** (DuckDB Iceberg does not support `MERGE INTO`). Requires default-jurisdiction R2 bucket + preflight MotherDuck/DuckDB read smoke test in Phase 1. |
| **Live ESM-2 Sequence Input** | **On hold (v3)** | Avoids live GPU cold-start UX friction; ESM-2 stays offline/precomputed (druggability transfer + ClinVar AUROC benchmark). Remove inaccurate claim from [README.md](../README.md#L29) in Phase 1. |

---

## 1. Objective & Repositioning

Transform the project from a **single-protein encyclopedia** into a **\$0/month Therapeutic Target Intelligence & Druggability Workbench** demonstrating Senior/Staff-level Data Engineering, Analytics Engineering, and Applied AI Engineering in life sciences.

- **From:** Static lookup of one protein at a time, written for laypeople, backed by disconnected manual scripts, placeholder `NULL` columns, and capped KPIs.
- **To:** A hypothesis-driven discovery workbench where users start from a **Disease, Therapeutic Area, Tissue, or Druggability Gap**, rank all ~20,431 human proteins on transparent multi-omics evidence, and drill into **3D AlphaFold structures, quantitative organ expression, true PPI networks, ChEMBL pharmacology, and ESM-2 variant/repurposing signals**.
- **Hard budget constraint:** **\$0/month ongoing** (R2 < 3 GB / 10 GB free; R2 Data Catalog < 1M ops/mo free; MotherDuck < 3 GB / 10 GB free & 0 public serving compute hours; Modal < \$3 of \$30/mo free credits; Streamlit Community Cloud free; GitHub Actions free on public repo).

---

## 2. Target Architecture

```mermaid
flowchart LR
    subgraph Sources["Public Bio Sources"]
        UP["UniProt & gnomAD"]
        HPA["HPA Consensus Tissue"]
        OT["Open Targets (Multi-Release)"]
        CH["ChEMBL (Filtered Human)"]
        CV["ClinVar & Reactome"]
        ST["STRING-DB v12"]
    end

    subgraph Lakehouse["Unified Dagster + dagster-dbt + Sensors"]
        ING["Ingest Assets (PyIceberg) + Release Sensor"]
        BRONZE[("Cloudflare R2 Data Catalog (Apache Iceberg Bronze)")]
        STG["dbt Staging Views (Passthrough) & SCD2 Snapshots"]
        ML["Modal GPU: ESM-2 Embeddings + ClinVar Zero-Shot"]
        LLM["LLM Structured Rewrites + Faithfulness Eval"]
        GOLD[("MotherDuck Cloud Warehouse (Gold Star Schema)")]
        EXPORT["export_serving_marts Asset (~80-150 MB Sorted Parquet)"]
    end

    subgraph Serve["Optimized Streamlit Cloud App ($0)"]
        R2S[("Cloudflare R2 Serving Bucket (Gold Parquet)")]
        DUCK["In-Process Read-Only DuckDB (400 MB Cap, Per-Query Cursor)"]
        UI["Multi-Page Streamlit (st.navigation + st.fragment)"]
        AF["AlphaFold DB CIF (Client-Side Fetch)"]
    end

    Sources --> ING --> BRONZE --> STG
    STG --> ML --> GOLD
    STG --> LLM --> GOLD
    STG --> GOLD
    GOLD --> EXPORT --> R2S --> DUCK --> UI
    AF --> UI
```

### Core Architectural Fixes
1. **Break the circular DAG**: `protein_llm_rewrites` and `protein_embeddings` move upstream to read from **`stg_uniprot`** (never `dim_protein`), feeding downstream into Gold `dim_protein` and `mart_*` inside one unified `dagster-dbt` asset graph (`@dbt_assets` + explicit `deps`).
2. **Separate analytical warehouse from edge serving**: MotherDuck executes dbt transformations, `dbt snapshots`, and ad-hoc analytics; `export_serving_marts` writes compact, sorted Parquet snapshots to R2 (`atlas-serving/v2/`); Streamlit downloads them once on container boot (`@st.cache_resource`, `ttl="6h"`) and queries via in-process read-only DuckDB using thread-safe `conn.cursor()` calls.
3. **Preserve zero-credential CI**: `on-run-start` passthrough views (`bronze.<name>`) resolve to Iceberg Bronze tables in `dev`/prod and to local Parquet fixtures (`models/fixtures/bronze`) in `--target ci`.
4. **Eliminate full-page Streamlit reruns**: Refactor into 4 `st.navigation` pages with `@st.fragment` around filters, tables, UMAP controls, and 3D viewer toggles.

---

## 3. Data Sources & Storage Budget (<3 GB Total)

| Source | New Datasets to Ingest | Join Key | Approx. Size | Value Unlocked |
|---|---|---|---|---|
| **HPA** | `rna_tissue_consensus.tsv` (~1M rows, 50+ organs in nTPM) | `Uniprot` | ~15 MB | Replaces fake 1:1 `fact_protein_tissue` with quantitative organ expression + Tau tissue-specificity index. |
| **Open Targets** | `association_by_datasource_direct`, `drug_mechanism_of_action`, `target` (`tractability`, `safetyLiabilities`), `disease` (`parents`), plus **2–3 prior releases** (`25.03`, `25.09`, `26.03`) | `ENSG` → `uniprot_accession` | ~600–900 MB | Populates `therapeutic_area` (recursive CTE), `mechanism_of_action`, genetic-vs-literature evidence split, druggability tiers, and **multi-release SCD Type 2 history**. |
| **ChEMBL** | Human single-protein targets with `pchembl_value IS NOT NULL` (filtered locally before R2 upload; never upload 25 GB dump) | `component_sequences.accession` | ~150–300 MB (~1.5M–3M rows) | Quantitative IC50/Ki/Kd (`MEDIAN(pchembl_value)`), drug selectivity heatmaps, populates `dim_protein.chembl_target_id`. |
| **gnomAD v4** | Gene constraint TSV (`LOEUF`, `pLI`, `mis_z`) | `ENSG` → `uniprot_accession` | ~2 MB | Essentiality / loss-of-function intolerance — key safety signal in target prioritization. |
| **ClinVar** | `variant_summary.txt.gz` filtered to human GRCh38 missense (`Pathogenic`, `Likely pathogenic`, `Benign`, `Likely benign`) | RefSeq / HGNC → `uniprot_accession` | ~60–100 MB | Pathogenic mutation hotspots on 3D structures + ground truth for ESM-2 zero-shot benchmark. |
| **Reactome** | `UniProt2Reactome_All_Levels.txt` (human) | `uniprot_accession` | ~5 MB | Biological pathway overlays on UMAP and cluster enrichment. |
| **AlphaFold DB** | **None stored** — client-side fetch from `alphafold.ebi.ac.uk` | `uniprot_accession` | **0 MB** | Interactive 3D structure viewer colored by pLDDT and ClinVar hotspots. |

**Total storage footprint:** ~1.5–2.5 GB across R2 Iceberg Bronze, MotherDuck Gold, and R2 Serving Parquet (<25% of free limits).

---

## 4. Data Engineering & Analytics Engineering Overhaul

### 4.1 Bronze Lakehouse (Apache Iceberg on R2 Data Catalog)
- **Preflight gate (first task of Phase 1)**:
  1. Confirm default-jurisdiction R2 bucket for R2 Data Catalog (`atlas-bronze-iceberg` or existing `atlas-raw` if default jurisdiction).
  2. Provision R2 API token with both **R2 Storage** + **R2 Data Catalog** scopes.
  3. Run a minimal smoke test verifying `PyIceberg` writes to R2 Data Catalog and both **local DuckDB 1.5.2** and **MotherDuck** can read the Iceberg table via `ATTACH ... TYPE ICEBERG`. *(Fallback if MotherDuck's server-side Iceberg REST attach has restrictions: Dagster dbt step reads R2 Iceberg via local DuckDB into MotherDuck or reads Iceberg Parquet data files cleanly without losing Iceberg cataloging on Bronze.)*
- Replace raw `r2.write_parquet(...)` overwrites in `pipelines/atlas/assets/ingest/` with an `IcebergResource` (`PyIceberg` REST catalog wrapper) writing atomic snapshots into `bronze.<source>` tables (storing release version as a metadata column/property so multi-release history lives in one logical table).
- Document clearly in `ARCHITECTURE.md` why Bronze uses Iceberg (snapshots, time travel, field-ID schema evolution) while Silver/Gold `MERGE` & `dbt snapshots` stay in MotherDuck (DuckDB Iceberg `MERGE INTO` / `ALTER TABLE` constraint).

### 4.2 Unified Dagster + dbt Orchestration
- Integrate **`dagster-dbt`** (`@dbt_assets` reading `models/target/manifest.json`) in [definitions.py](../pipelines/atlas/definitions.py).
- Strict acyclic dependency chain:
  1. `ingest/*` → R2 Iceberg Bronze (`bronze.*`).
  2. `dbt staging` → `stg_uniprot`, `stg_hpa_tissue`, `stg_ot_*`, `stg_chembl`, `stg_gnomad`, `stg_clinvar`, `stg_reactome`.
  3. `ml/*` & `llm/*` (reading `stg_uniprot`, zero circularity) → `protein_embeddings` → `protein_neighbors` + `clinvar_esm2_scores`; `protein_llm_rewrites` → `llm_rewrite_eval`.
  4. `dbt snapshots` (`snap_drug_target_phase`, `snap_disease_evidence`) + `dbt marts` (`dim_*`, `fact_*`, `mart_*`).
  5. `export_serving_marts` → writes compact, sorted Parquet serving tables + `manifest.json` (build timestamp, row counts, schema hash) to `r2://atlas-serving/v2/`.
- Add **Dagster `AssetChecks`**: ID-mapping coverage ≥ 98%, volume bounds, null-rate thresholds, zero duplicate keys, and Iceberg snapshot verification.
- Add an **upstream release sensor** + monthly GitHub Actions check for new UniProt/Open Targets releases.

### 4.3 Warehouse Modeling & OpenTofu IaC
- **Zero placeholder `NULL` columns**:
  - `dim_protein`: populate `chembl_target_id`, `loeuf_score`, `pli_score`, `is_druggable_sm`, `is_druggable_ab`, `tissue_specificity_tau`, `top_tissue`, `has_safety_liability`.
  - `dim_disease`: recursive CTE over Open Targets `parents` → `therapeutic_area`, `ontology_depth`.
  - `fact_drug_target_disease`: populate `mechanism_of_action` and `action_type`.
- **True dimensional grain**:
  - `fact_protein_tissue`: `(uniprot_accession, tissue_name)` with `ntpm`, `tissue_rank`.
  - `fact_bioactivity`: `(chembl_id, uniprot_accession, standard_type, assay_type)` with `median_pchembl`, `median_value_nm`, `assay_count`, `max_confidence_score`, `is_clinical_drug`, `n_active_targets`.
  - `fact_protein_disease_evidence`: `(uniprot_accession, efo_id)` splitting `genetic_score`, `somatic_score`, `known_drug_score`, `functional_score`, `animal_model_score`, `rna_score`, `literature_score`, `pathway_score`.
  - `fact_variant`: `(uniprot_accession, protein_pos, ref_aa, alt_aa)` joining ClinVar significance + ESM-2 masked-marginal score.
  - `fact_pathway_membership`: `(uniprot_accession, reactome_id, pathway_name)`.
  - **`mart_target_prioritization` & `mart_atlas_points`**: Pre-joined, pre-aggregated serving marts carrying **true uncapped counts** (`total_partners`, `total_diseases`, `total_drugs_phase3plus`, `nearest_drugged_neighbor_sim`) so Streamlit executes fast single-table reads.
- **dbt Model Contracts**: Enable `contract: enforced: true` on all Gold `dim_*`, `fact_*`, and `mart_*` models.
- **OpenTofu IaC ([infra/main.tf](../infra/main.tf))**: Manage Bronze Iceberg bucket, Serving Parquet bucket (`atlas-serving`), lifecycle expiration policies, and R2 Data Catalog enablement.

---

## 5. Life Sciences & Applied AI Overhaul

1. **Transparent Target Priority Score**: User-adjustable weighted score per `(protein, disease)` combining Genetic Causality (OT genetic/somatic), Safety & Organ Specificity (HPA Tau + gnomAD LOEUF), and Tractability/White-Space.
2. **ESM-2 Druggability Transfer (`mart_druggability_transfer`)**: Pure SQL over whitened `fact_protein_neighbor` (all-but-the-top PCs=3, `>= 0.70` whitened cosine, 77.8% raw same-Pfam precision) + full `pfam_ids` domain overlap + Phase 3+ non-withdrawn small-molecule `dim_drug` surfacing undrugged/early-clinical genetically supported disease targets.
3. **ESM-2 Zero-Shot ClinVar Benchmark (`clinvar_esm2_scores` + `mart_variant_benchmark`)**: Offline Modal batch job (~10k–30k ClinVar missense variants across top disease genes; ~\$1–\$2 of \$30/mo free Modal credit) computing masked-marginal scores and global/per-gene **ROC-AUC & PR-AUC**.
4. **Structured LLM Outputs + Faithfulness Eval**: Refactor [rewrites.py](../pipelines/atlas/assets/llm/rewrites.py) to strict Tool Use / Structured Outputs (removing manual `{...}` slicing) + add `llm_rewrite_eval` verifying zero invented biological claims on a 200-protein stratified sample.

---

## 6. Streamlit Multi-Page Workbench Redesign

### 4 Pages via `st.navigation`

| Page | Workflow | Key Components & Scientific Guardrails |
|---|---|---|
| **1. Target Discovery** *(Default)* | Select Disease / multi-label Therapeutic Area (`list_contains(therapeutic_areas, ...)`) or Organ → tune weights → rank & compare targets. | `@st.fragment` filter bar; direct-association caption; NULL-renormalized composite score rounded to 2 decimals; Human Genetics (`genetic_score + somatic_score`) vs. Overall toggle; `Constraint / Safety (LOEUF + OT Safety)` clipped `[0, 1.5]` with oncology caveat; `top_tissue` + vital-organ warning next to `Tau`; 3-way clinical filter (`All` \| `No Approved/Ph3+` \| `No Clinical Drug` via `total_drugs_any_phase`) with tooltip noting `total_drugs_phase3plus` includes historical withdrawn Phase 3+ agents; `ab_tractability_tier` as authoritative antibody-accessibility filter (with HPA cell-line IF coverage tooltip on `subcellular_compartment`); any `nearest_drugged_neighbor_sim` threshold/badge calibrated to whitened scale (`>= 0.70`, `p50=0.628`, never legacy `0.85`); `top_action_type` column + GoF/LoF directionality banner; side-by-side 2-target comparison; CSV export. |
| **2. Proteome Atlas (20k Map)** | Explore all 20,431 proteins in ESM-2 UMAP space front-and-center. | Dynamic **Color-By** selector (Family, Tiered `sm_tractability_tier`/`ab_tractability_tier`, Clinical Phase, Tau Specificity, gnomAD LOEUF, 29 Top-Level Reactome Pathways, Subcellular Compartment with HPA cell-line IF coverage tooltip); neutral gray for `NULL` `LOEUF`/`Tau`; **lasso/box select** cluster summary using **fold-enrichment vs. proteome background (`n >= 3`)** rather than raw counts; UMAP sequence-similarity & `11.3%` truncation (`was_truncated`) disclosure. |
| **3. Target Deep-Dive** | Full scientific dossier for any protein (`?accession=...`). | UniProt `function_raw` primary + expandable `"Plain-English AI Summary (93% audited)"`; true uncapped KPI strip; `ab_tractability_tier` as primary antibody-accessibility badge with HPA cell-line IF tooltip on `subcellular_compartment`; **3D AlphaFold viewer** (`py3Dmol` fetching `.cif` client-side, apo/precursor/`pLDDT != druggability` caption, experimental `pdb_count` badge, toggle pLDDT vs. ClinVar Pathogenic red / Benign blue with `review_stars >= 1` filter & `esm2_llr` hotspot table); **HPA Bulk mRNA (`nTPM`) chart** with `1.0 nTPM` detection-floor line & secreted badge; **STRING Functional Association Network** label + Physical-Only toggle (`is_physical_interaction`) + partner degree; **ChEMBL panel** faceted by `standard_type` (`IC50`/`Ki`/`Kd`/`EC50`) and `assay_type` (`Binding`/`Functional`), defaulting to clinical drugs with probe toggle (`assay_count >= 2`, `n_active_targets` selectivity, `median_pchembl`, `median_value_nm`), prominent `has_been_withdrawn`/`has_black_box_warning` badges, and `fact_target_safety` liability table; full separated **8-Channel Evidence Breakdown**; 1D **ClinVar + ESM-2 LLR** primary sequence track with Kyte-Doolittle/MW/pI in a collapsed `"Precursor Biophysical Reference"` expander. |
| **4. AI Lab & Release Tracker** | Inspect ML rigor and multi-release DE history live in the app. | **Whitened ESM-2 Druggability Transfer** explorer framed as sequence-homology hypothesis generator (whitened `>= 0.70` / `p50=0.628` PCA-whitening tooltip, `shared_pfam_ids` column, pseudokinase, catalytic-vs-adaptor SH2 domain `PF00017`, and LoF/GoF caveats; `Undrugged` default; `was_truncated` badge; display `neighbor_drug_pchembl` with its explicit `neighbor_drug_pchembl_type` endpoint); **ClinVar benchmark** showing `global_2star_plus` (`n=28,000`) + `macro_per_gene_mean`/`median` (140 genes) + per-gene scatter + non-clinical disclaimer; **Release Tracker** built on `mart_release_diff` (material disease evidence shifts `|Δ| >= 0.15` + epoch-safe `25.09 -> 25.12` `known_drug` drug phase changes discovered dynamically from `mart_release_diff` + explicit `26.03 clinical_target` schema migration callout); honest **LLM Faithfulness Audit Card** from `mart_llm_eval_summary` (`93%` faithfulness, same-model judge caveat, real failure examples). |

### Performance & Engineering Rules
- **Serving adapter (`apps/ui/data.py`)**: Downloads compact Gold Parquet from `r2://atlas-serving/v2/` to local ephemeral cache once (`@st.cache_resource(ttl="6h")`), initializes in-process DuckDB with `memory_limit='400MB'` and `threads=2`, and uses per-query `conn.cursor()` (thread-safe, no `_query_lock`). Supports `DATA_BACKEND=motherduck` for local warehouse debugging.
- **Native Streamlit UI over CSS hacks**: Replace raw HTML bars/cards in [app.py](../apps/ui/app.py) with native `st.dataframe`, `st.pills`, `st.segmented_control`, `st.container(border=True)`, and `.streamlit/config.toml` theme tokens (< 30 lines of custom CSS).
- **Partial reruns**: Isolate interactive controls, tables, and charts inside `@st.fragment`.
- **Memory safety test**: Add a pytest check asserting peak RSS across all page queries stays under **500 MB** (50% headroom on Streamlit Community Cloud's 1 GB ceiling).

---

## 7. Phased Execution Roadmap

### Phase 1 — DE Foundation: Iceberg Bronze, Unified Dagster+dbt, Serving Pipeline
1. Preflight smoke test: R2 Data Catalog bucket jurisdiction, dual-scope API token, `PyIceberg` write + DuckDB/MotherDuck read verification.
2. Expand [infra/main.tf](../infra/main.tf) (Bronze Iceberg bucket, Serving bucket, lifecycle rules).
3. Implement `IcebergResource` (`PyIceberg`) and migrate existing ingest assets (`uniprot`, `string`, `hpa`, `opentargets`) to Bronze Iceberg tables while keeping `--target ci` Parquet fixtures working via `on-run-start` views.
4. Integrate `dagster-dbt` in [definitions.py](../pipelines/atlas/definitions.py), break the circular DAG (`stg_uniprot` → ML/LLM → Gold), wire explicit `deps`, and add `AssetChecks` + dbt model contracts.
5. Build `export_serving_marts` asset + refactor [apps/ui/data.py](../apps/ui/data.py) to support R2 Parquet + in-process DuckDB serving (plus `DATA_BACKEND=motherduck` toggle).
6. Fix the unimplemented live-sequence claim in [README.md](../README.md#L29).

### Phase 2 — High-Value Life Science Data Expansion
1. Ingest **HPA `rna_tissue_consensus.tsv`** → true `fact_protein_tissue` + Tau specificity.
2. Ingest **gnomAD v4**, **Reactome**, and **Open Targets** `tractability`, `safetyLiabilities`, `drug_mechanism_of_action`, `association_by_datasource_direct`, `disease.parents` (recursive CTE for `therapeutic_area`).
3. Ingest **ChEMBL filtered human bioactivity** (`fact_bioactivity`, `dim_protein.chembl_target_id`).
4. Ingest 2+ historical Open Targets releases (`25.03`, `25.09`, `26.03`) into Iceberg Bronze snapshots and build **`dbt snapshots`** (`snap_drug_target_phase`, `snap_disease_evidence`).
5. Build `mart_target_prioritization` and `mart_atlas_points` (eliminating all `CAST(NULL AS VARCHAR)` columns and capped KPI bugs).

### Phase 3 — Applied AI & Bioinformatics Modeling
1. Ingest **ClinVar** GRCh38 missense variants (`fact_variant`).
2. Run batch **ESM-2 zero-shot masked-marginal scoring** on Modal (within free \$30/mo credit) and build `mart_variant_benchmark` (ROC-AUC / PR-AUC).
3. Build `mart_druggability_transfer` (ESM-2 undrugged-neighbor discovery).
4. Upgrade [rewrites.py](../pipelines/atlas/assets/llm/rewrites.py) to structured outputs + add `llm_rewrite_eval` faithfulness check.

### Phase 4 — Streamlit Multi-Page Workbench Overhaul
1. Refactor [apps/ui/app.py](../apps/ui/app.py) into `st.navigation` pages (`discover.py`, `atlas.py`, `target.py`, `ai_lab.py`) + modular components + `@st.fragment`, enforcing every scientific guardrail locked in Section 6 above.
2. Add **3D AlphaFold viewer** (`py3Dmol` with apo/precursor/`pLDDT != druggability` caption, experimental `pdb_count` badge, and ClinVar `review_stars >= 1` hotspots), **STRING Functional/Physical PPI subnetwork**, **HPA bulk mRNA organ expression chart** (`1.0 nTPM` floor), **faceted ChEMBL pharmacology & `fact_target_safety` liability panels**, **8-channel evidence breakdown**, **1D ClinVar + ESM-2 LLR primary sequence track** (with Kyte-Doolittle in collapsed reference expander), and **epoch-safe `mart_release_diff` + LLM faithfulness audit cards**.
3. Add peak-RAM (< 500 MB) and query-latency tests; update the 90-second Guided Tour.

### Phase 5 — Operational Polish & Portfolio Packaging
1. Add GitHub Actions upstream release-detection workflow.
2. Verify Streamlit Community Cloud deployment (boot time, RAM headroom, deep links, empty states).
3. Publish updated dbt docs site and refresh `README.md`, `ARCHITECTURE.md`, and `docs/protein_atlas_data_source_manifest.md` with real benchmark metrics.

---

## 8. Acceptance Criteria

- **CI & quality**: `uv run ruff check .`, `uv run pyright` (strict), `uv run pytest`, `uv run dbt build --target ci` green; `dbt build --target dev` passes all `real_data` tests, model contracts, and Dagster `AssetChecks`.
- **Zero schema debt**: Zero `CAST(NULL AS VARCHAR)` columns in Gold marts; zero capped KPI bugs (`DRD2` shows true drug count, not `5`).
- **Budget & performance**: Total storage < 3 GB across R2 & MotherDuck; public visitor MotherDuck compute = **0 hrs/mo**; Streamlit peak RAM < 500 MB; median UI query latency < 50 ms.
- **Scientific & DE depth**: Working R2 Iceberg Bronze time travel, unified Dagster+dbt lineage, multi-release SCD Type 2 snapshots, evaluated ESM-2 ClinVar AUROC benchmark, and interactive 3D AlphaFold target prioritization workbench.
