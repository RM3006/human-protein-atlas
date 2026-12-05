# Phase 3.5 — Scientific Remediation Plan (Pre-Phase-4 Gate)

> **Status:** Planned (blocking gate between Phase 3 and Phase 4)
> **Source:** Findings from the `bio-reviewer` scientific and translational medicine audit of Phases 1–3 and the Phase 4 Streamlit plan.
> **Budget:** **\$0/month** (zero new GPU runs, zero paid LLM regeneration, total R2 + MotherDuck footprint stays < 3 GB and actually shrinks by removing ~3.6M low-score evidence rows and 573k noisy qHTS ChEMBL rows).
> **Exit Rule:** Do not begin Phase 4 (`apps/ui/` multi-page refactor) until every step below is implemented, materialized to MotherDuck + R2 Serving, and validated against Section 4 (Verification and Scientific Acceptance Gate).

---

## 0. Execution Order & Dependency Map

Work is organized into **7 ordered workstreams** following the acyclic Bronze → Silver/Staging → ML → Gold Marts/Snapshots → Serving Export → Phase 4 Spec flow so every downstream dbt contract, CI fixture, and unit test stays green at each checkpoint.

```mermaid
flowchart TD
    W1["WS-1: Bronze Ingest Hygiene & Missing Signals<br/>(ChEMBL, Open Targets, HPA, STRING, Reactome, UniProt)"]
    W2["WS-2: Staging Views & Seeds<br/>(Tractability tiers, full pfam_ids, Reactome roots, CI fixtures)"]
    W3["WS-3: ML Whitening & Benchmark Hygiene<br/>(neighbors.py whitening, clinvar_scoring.py sampling fix)"]
    W4["WS-4: Core Dimensions & Facts<br/>(dim_disease, dim_protein, dim_drug, fact_bioactivity, fact_evidence, fact_target_safety, fact_interaction)"]
    W5["WS-5: Serving Marts & SCD2 Snapshots<br/>(mart_druggability_transfer, mart_target_prioritization, mart_atlas_points, mart_variant_benchmark, snapshots, mart_release_diff)"]
    W6["WS-6: Serving Export, AssetChecks & Phase 4 UX Spec<br/>(serving_export.py, checks.py, v2_revamp_plan.md)"]
    W7["WS-7: Materialization & Scientific Verification Gate<br/>(CI gate, MotherDuck run, sentinel SQL assertions, bio-reviewer sign-off)"]

    W1 --> W2 --> W4 --> W5 --> W6 --> W7
    W2 --> W3 --> W5
```

---

## 1. Workstream-by-Workstream Implementation Plan

### Workstream 1 — Bronze Ingest Hygiene & Zero-Cost Missing Signals

Targets: **P0-6**, **P0-2**, **P1-3**, **P1-4**, **P2-4**, **Missing Signals 1 & 5**.

#### Step 1.1: ChEMBL Bioactivity Hygiene & Assay Stratification (`P0-6`)
- **File:** [chembl.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/chembl.py)
- **Sub-steps:**
  1. Extend `BIOACTIVITY_RAW_SCHEMA` with:
     - `assay_type: pl.String()` (`'B'` biochemical binding, `'F'` cellular functional, etc.)
     - `confidence_score: pl.Int16()` (ChEMBL assay-to-target confidence score)
  2. Update both `CHEMBL_BIOACTIVITY_SQL` (sqlite3 fallback) and `_filter_via_duckdb` query to project `a.assay_type` and `a.confidence_score` and enforce mandatory ChEMBL validity filters:
     - `act.standard_relation = '='`
     - `a.confidence_score >= 8` (retaining score `8` homologous and `9` direct so Gold/UI can prioritize `= 9` or display confidence transparently)
     - `act.data_validity_comment IS NULL`
     - `COALESCE(act.potential_duplicate, 0) = 0`
     - `act.standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')` (drops 573k noisy PubChem qHTS `Potency`, `AC50`, `ED50`, `XC50` rows)
     - `a.assay_type IN ('B', 'F')`
  3. Update unit tests in [test_phase2_ingests.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_phase2_ingests.py) with synthetic SQLite fixture rows verifying that:
     - `standard_relation = '>'`, `potential_duplicate = 1`, non-null `data_validity_comment`, `confidence_score = 4`, and `standard_type = 'Potency'` are excluded.
     - Valid `IC50`/`Ki`/`Kd`/`EC50` rows with `assay_type` `'B'` and `'F'` are preserved.

#### Step 1.2: Open Targets Withdrawn Drugs, Black-Box Warnings & Schema Epoch Metadata (`P0-2`, `Missing Signal 1`)
- **File:** [opentargets.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/opentargets.py)
- **Sub-steps:**
  1. Expand `OT_DRUG_MOLECULES_COLUMNS` to:
     `["id", "name", "drugType", "hasBeenWithdrawn", "blackBoxWarning"]`.
  2. In `normalize_drug_phase_history_df`, add a `schema_epoch: pl.String()` column:
     - `'known_drug'` when input comes from pre-`26.03` (`"phase"` column)
     - `'clinical_target'` when input comes from `26.03+` (`"maxClinicalStage"` column)
  3. Confirm `OT_HISTORICAL_VERSIONS = ("25.03", "25.09", "26.03")` writes all three releases cleanly into `bronze.ot_drug_phase_history` (fixing the missing `25.09` slice observed in MotherDuck) with `schema_epoch` populated on every row.
  4. Update [test_opentargets.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_opentargets.py) to assert `hasBeenWithdrawn`/`blackBoxWarning` passthrough and `schema_epoch` tagging for `25.03`, `25.09`, and `26.03`.

#### Step 1.3: HPA Comma-Separated UniProt Accession Fix (`P2-4`)
- **File:** [hpa.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/hpa.py)
- **Sub-steps:**
  1. In `parse_hpa_tsv`, split comma-separated values in `uniprot_accession` (`pl.col("uniprot_accession").str.split(",")`), `.explode("uniprot_accession")`, `.str.strip_chars()`, filter out empty strings, and then deduplicate `.unique(subset=["uniprot_accession"], keep="first", maintain_order=True)`.
  2. Add a unit test in [test_hpa.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_hpa.py) asserting `"P01234, Q98765"` expands cleanly into two valid rows.

#### Step 1.4: STRING Physical Interaction Signal (`P1-4`)
- **File:** [string.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/string.py)
- **Sub-steps:**
  1. Add `PHYSICAL_LINKS_URL = f"{_DL_BASE}/protein.physical.links.v{STRING_VERSION}/{_SPECIES}.protein.physical.links.v{STRING_VERSION}.txt.gz"`.
  2. Stream `PHYSICAL_LINKS_URL` using the same `id_map` and `SCORE_THRESHOLD = 700` into a `dict[tuple[str, str], int]` keyed by canonical `(min(ua, ub), max(ua, ub))` (taking max physical score across paralogs).
  3. Enrich `RAW_SCHEMA` with `physical_score: pl.Int32()` (nullable when an edge is functional-only) and `is_physical_interaction: pl.Boolean()` (`physical_score >= 700`).
  4. Update [test_string.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_string.py) to verify functional-only vs. physical+functional edges.

#### Step 1.5: Reactome Top-Level Pathway Hierarchy (`P1-3`)
- **File:** [reactome.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/reactome.py) (plus optional seed backup)
- **Sub-steps:**
  1. Download Reactome's tiny hierarchy files alongside `UniProt2Reactome_All_Levels.txt`:
     - `REACTOME_RELATIONS_URL = "https://reactome.org/download/current/ReactomePathwaysRelation.txt"` (<200 KB)
     - `REACTOME_PATHWAYS_URL = "https://reactome.org/download/current/ReactomePathways.txt"` (<300 KB)
  2. Write a pure helper `resolve_top_level_pathways(relations_bytes, pathways_bytes) -> dict[str, tuple[str, str]]` that walks parent links among human `R-HSA-*` pathways to map every `reactome_id` to its canonical top-level `(top_level_reactome_id, top_level_pathway_name)` (the 29 Reactome root pathways). If a pathway has multiple roots, choose deterministically by sorted `top_level_reactome_id`.
  3. Add `top_level_reactome_id: pl.String()` and `top_level_pathway_name: pl.String()` to `RAW_SCHEMA` in `reactome.py`.
  4. Add fixture-based unit tests in [test_phase2_ingests.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_phase2_ingests.py) testing multi-level child → root resolution and direct root pathways.

#### Step 1.6: UniProt Experimental PDB Structure Count (`Missing Signal 5`)
- **File:** [uniprot.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/uniprot.py)
- **Sub-steps:**
  1. In `parse_entry`, count unique `xref_id` values where `database == "PDB"` and emit `pdb_count: pl.Int32()` (0 when none) in `RAW_SCHEMA`.
  2. Update [test_uniprot.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_uniprot.py) to assert `pdb_count` on `uniprot_insulin.json` (> 0 for insulin).

---

### Workstream 2 — Staging Models & CI Bronze Fixtures

Targets: Keeping zero-credential CI (`--target ci`) and MotherDuck (`--target dev`) 100% aligned on every new Bronze column.

#### Step 2.1: Update Staging SQL Models (`models/staging/`)
1. **[stg_uniprot.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_uniprot.sql)**:
   - Retain `pfam_ids[1] AS pfam_id`, AND expose the full `pfam_ids` list (`pfam_ids`) for full-array domain overlap in `mart_druggability_transfer` (`P0-1`).
   - Expose `COALESCE(CAST(pdb_count AS INTEGER), 0) AS pdb_count` (`Missing Signal 5`).
2. **[stg_ot_targets.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_ot_targets.sql)** (`P0-5`, `Missing Signal 2`):
   - Replace flat boolean logic with Open Targets tiered modality classification derived from `tractability`:
     - `sm_tractability_tier`:
       - `'Clinical Precedence'` if any `SM` label IN `('Approved Drug', 'Advanced Clinical', 'Phase 1 Clinical')` is `TRUE`
       - `'Discovery Precedence'` if any `SM` label IN `('Structure with Ligand', 'High-Quality Ligand')` is `TRUE`
       - `'Predicted Tractable'` if any `SM` label IN `('High-Quality Pocket', 'Med-Quality Pocket', 'Druggable Family')` is `TRUE`
       - `'None'` otherwise
     - `ab_tractability_tier`:
       - `'Clinical Precedence'` if any `AB` label IN `('Approved Drug', 'Advanced Clinical', 'Phase 1 Clinical')` is `TRUE`
       - `'Predicted High-Conf Surface/Secreted'` if `AB` label = `'UniProt loc high conf'` is `TRUE`
       - `'Predicted Med/Low-Conf'` if any `AB` label IN `('UniProt loc med conf', 'UniProt SigP or TMHMM', 'GO CC high conf', 'GO CC med conf', 'Human Protein Atlas loc')` is `TRUE`
       - `'None'` otherwise
     - `has_protac_tractability`: any `PR` entry with `value = TRUE`
     - `has_other_clinical_modality`: any `OC` entry with `value = TRUE`
     - Keep `is_druggable_sm` tightened to `sm_tractability_tier IN ('Clinical Precedence', 'Discovery Precedence', 'Predicted Tractable')` and `is_druggable_ab` tightened to `ab_tractability_tier IN ('Clinical Precedence', 'Predicted High-Conf Surface/Secreted')` (no longer triggering on weak GO CC / TMHMM annotations alone!).
   - Pass through raw `safetyLiabilities AS safety_liabilities` struct list alongside `has_safety_liability` so `fact_target_safety` can unnest it cleanly.
   - Add an inline SQL comment documenting the `proteinIds[1]` Swiss-Prot paralog choice (`P2-4`).
3. **[stg_ot_drug_molecules.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_ot_drug_molecules.sql)** (`Missing Signal 1`):
   - Expose `COALESCE(hasBeenWithdrawn, FALSE) AS has_been_withdrawn` and `COALESCE(blackBoxWarning, FALSE) AS has_black_box_warning`.
4. **[stg_ot_drug_phase_history.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_ot_drug_phase_history.sql)** (`P0-2`):
   - Expose `schema_epoch` (`'known_drug'` vs `'clinical_target'`).
5. **[stg_chembl_bioactivity.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_chembl_bioactivity.sql)** (`P0-6`):
   - Expose `assay_type` and `CAST(confidence_score AS SMALLINT) AS confidence_score`, and guard `WHERE standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')`.
6. **[stg_string.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_string.sql)** (`P1-4`):
   - Expose `physical_score` and `COALESCE(is_physical_interaction, FALSE) AS is_physical_interaction`.
7. **[stg_reactome.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/stg_reactome.sql)** (`P1-3`):
   - Expose `top_level_reactome_id` and `top_level_pathway_name`.
8. Update [models/staging/_schema.yml](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/staging/_schema.yml) column docs and `accepted_values` tests (`sm_tractability_tier`, `ab_tractability_tier`, `schema_epoch`, `assay_type`, `standard_type`).

#### Step 2.2: Update CI Bronze Fixtures (`models/fixtures/build_bronze_stubs.py`)
- **File:** [build_bronze_stubs.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/fixtures/build_bronze_stubs.py)
- **Sub-steps:**
  1. Add the new Bronze columns to the fixture generators:
     - `uniprot`: `pdb_count` + multi-element `pfam_ids` arrays.
     - `ot_targets`: realistic `tractability` label entries (`Approved Drug`, `UniProt loc high conf`, `GO CC high conf`, `PR`, `OC`) and realistic `safetyLiabilities` structs (`event`, `biosamples`, `effects`, `datasource`).
     - `ot_drug_molecules`: `hasBeenWithdrawn`, `blackBoxWarning`.
     - `ot_drug_phase_history`: include `25.03` (`known_drug`), `25.09` (`known_drug`), and `26.03` (`clinical_target`) rows with `schema_epoch`.
     - `chembl_bioactivity`: `assay_type` (`'B'`, `'F'`), `confidence_score` (`9`, `8`).
     - `string`: `physical_score`, `is_physical_interaction`.
     - `reactome`: `top_level_reactome_id`, `top_level_pathway_name`.
     - `fact_embedding`: include `was_truncated` boolean.
  2. Regenerate all Parquet stubs in `models/fixtures/bronze/` by running `uv run python models/fixtures/build_bronze_stubs.py`.

---

### Workstream 3 — ML Whitening & ClinVar Benchmark Sampling Hygiene

Targets: **P0-1** (embedding anisotropy), **P1-1** (sampling bias), **P2-2** (`was_truncated`).

#### Step 3.1: Mean-Center & All-but-the-Top PCA Whitening in `neighbors.py` (`P0-1`)
- **File:** [neighbors.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ml/neighbors.py)
- **Sub-steps:**
  1. Add a pure helper `whiten_embeddings(embeddings: NDArray[np.float32], n_components: int = 3) -> NDArray[np.float32]`:
     - Step 1: Compute proteome mean vector `mu = embeddings.mean(axis=0, keepdims=True)` and center `centered = embeddings - mu`.
     - Step 2: When `embeddings.shape[0] > n_components + 1` and `n_components > 0`, compute the top `n_components` right singular vectors `Vt[:n_components]` via `np.linalg.svd(centered, full_matrices=False)` (or covariance eigendecomposition of the `1280 x 1280` matrix `centered.T @ centered`, which runs in < 1 second for 20k × 1280!).
     - Step 3: Project out those top principal components: `whitened = centered - (centered @ top_pcs.T) @ top_pcs`.
     - Step 4: L2-normalize row-wise with zero-norm guard (`np.maximum(norms, 1e-12)`).
  2. Call `whiten_embeddings` inside `top_k_neighbors` (keeping an optional `whiten_pcs: int = 3` parameter so unit tests can test both raw and whitened behavior, with `whiten_pcs = 0` fallback when `n <= 5`).
  3. Log distribution diagnostics in `protein_neighbors` asset metadata (`p10_sim`, `p50_sim`, `p90_sim`, `p99_sim`, `same_pfam_precision_at_070`) so we empirically calibrate and record the whitened similarity threshold right in Dagster metadata!
  4. Update [test_neighbors.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_neighbors.py) to test:
     - Adding a strong shared background direction vector to orthogonal clusters collapses raw cosine similarity (~0.98) while `whiten_embeddings` restores separation between true cluster neighbors and unrelated proteins.
     - Exact self-exclusion, rank ordering `1..k`, and deterministic output.

#### Step 3.2: Fix Deterministic Sampling Bias in `clinvar_scoring.py` (`P1-1`)
- **File:** [clinvar_scoring.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ml/clinvar_scoring.py)
- **Sub-steps:**
  1. Replace `protein_pos ASC` sorting before per-gene 125/class capping with a deterministic hash key (`SHA-256(uniprot_accession || ':' || protein_pos || ':' || ref_aa || ':' || alt_aa)`) so sampling spans the entire protein length uniformly instead of N-terminal domains.
  2. Replace `uniprot_accession ASC` sorting before the 28,000 global cap with a deterministic per-variant hash key (grouped/stratified after `review_stars DESC`) so genes are not truncated alphabetically at `Q99593`.
  3. In [clinvar.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/ingest/clinvar.py), retain `origin_simple` (`OriginSimple` column from ClinVar `variant_summary.txt.gz`) or filter out somatic-only rows (`OriginSimple != 'somatic'`) on next ClinVar refresh; document germline-vs-somatic scope clearly.
  4. Update [test_clinvar_scoring.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_clinvar_scoring.py) to verify uniform positional and alphabetical coverage under hash ordering.
  5. **Budget note:** Do **not** trigger a paid/Modal GPU re-score during Phase 3.5 unless desired; the existing 28k scored variants already achieve `0.910` global / `0.943` median per-gene ROC-AUC and will be transparently labeled in `mart_variant_benchmark` (Step 5.4). The fixed sampling code takes effect automatically on the next scheduled re-score.

---

### Workstream 4 — Core Dimensions & Facts (`models/marts/`)

Targets: **P0-3**, **P0-4**, **P0-5**, **P0-6**, **P1-2**, **P1-3**, **P1-4**, **P2-4**, **Missing Signals 1, 2, 3, 4, 5**.

#### Step 4.1: Multi-Label Disease Ontology & Clinically Prioritized Therapeutic Area (`P0-3`)
- **File:** [dim_disease.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/dim_disease.sql)
- **Sub-steps:**
  1. Resolve Open Targets' authoritative `stg_ot_diseases.therapeutic_areas` (`VARCHAR[]` of root EFO IDs) to human-readable area names by joining each unnested area ID to `stg_ot_diseases.disease_name`, producing:
     - `therapeutic_areas` (`VARCHAR[]` sorted distinct area names, e.g. `['cancer or benign tumor', 'integumentary system disease']` for breast carcinoma).
  2. Derive `therapeutic_area` (primary display area, kept as column name for clean ergonomics) using a **clinical priority order** over `therapeutic_areas`:
     - Priority 1: `'cancer or benign tumor'`
     - Priority 2: `'infectious disease'`, `'immune system disease'`, `'nervous system disease'`, `'cardiovascular disease'`, `'endocrine system disease'`, `'nutritional or metabolic disease'`, `'hematologic disease'`, `'respiratory or thoracic disease'`, `'gastrointestinal disease'`, `'urinary system disease'`, `'musculoskeletal or connective tissue disease'`, `'psychiatric disorder'`, `'visual system disease'`, `'reproductive system or breast disease'`, `'genetic, familial or congenital disease'`
     - Priority 3: `'integumentary system disease'`, `'pancreas disease'`, `'cell proliferation disorder'`, `'organ or system disease'`
     - Priority 4 (generic fallback only when no clinical area exists): `'phenotype'`, `'measurement'`, `'biological process'`, `'injury, poisoning or other complication'`
  3. Retain `ontology_depth` from the recursive CTE.
  4. Verify via dbt unit tests (`models/marts/_unit_tests.yml`) that `breast carcinoma` → `primary = 'cancer or benign tumor'` (and includes oncology in `therapeutic_areas`), `NSCLC` → `'cancer or benign tumor'`, and `type 2 diabetes mellitus` → `'endocrine system disease'` or `'nutritional or metabolic disease'` (never `'phenotype'`).

#### Step 4.2: Protein Dimension — Tiered Tractability, Tau Floor, Compartment & PDB Count (`P0-5`, `P1-2`, `Missing Signals 4 & 5`)
- **File:** [dim_protein.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/dim_protein.sql)
- **Sub-steps:**
  1. **Tiered tractability**: Aggregate across `ot_targets_map` by ranking tiers (`Clinical Precedence` > `Discovery Precedence` / `Predicted High-Conf Surface/Secreted` > `Predicted Tractable` / `Predicted Med/Low-Conf` > `None`) so every protein gets:
     - `sm_tractability_tier` (`VARCHAR`)
     - `ab_tractability_tier` (`VARCHAR`)
     - `has_protac_tractability` (`BOOLEAN`)
     - `has_other_clinical_modality` (`BOOLEAN`)
     - Tightened `is_druggable_sm` and `is_druggable_ab` booleans.
  2. **HPA Tau detection floor**: In `tissue_summary`:
     - Compute `CAST(MAX(ntpm) AS DOUBLE) AS max_tissue_ntpm`.
     - Gate `tissue_specificity_tau` on `WHEN MAX(ntpm) >= 1.0 AND MAX(max_log2) > 0 AND MAX(n_tissues) > 1` (returns `NULL` when unexpressed, eliminating the 490 noise artifacts).
     - Set `top_tissue` to `NULL` when `MAX(ntpm) < 1.0` (do not claim a top organ for an unexpressed gene).
     - Add `is_vital_organ_top_tissue` (`BOOLEAN`) flagging `top_tissue` in vital toxicity organs (`heart muscle`, `liver`, `kidney`, `bone marrow`, or `brain` / `cerebral cortex` / `cerebellum` / `hippocampal formation` / `basal ganglia` / `amygdala` / `thalamus` / `hypothalamus` / `midbrain` / `pons` / `medulla oblongata` / `spinal cord` / `choroid plexus` / `white matter`).
  3. **Coarse `subcellular_compartment`** (`Missing Signal 4`): Derive from HPA `protein_class` and `subcellular_location`:
     - `'Secreted'` if `protein_class ILIKE '%Predicted secreted proteins%'` or `subcellular_location ILIKE '%Secreted%'`
     - `'Plasma membrane'` if `subcellular_location ILIKE '%Plasma membrane%'` or `protein_class ILIKE '%Predicted membrane proteins%'`
     - `'Nuclear'` if `subcellular_location ILIKE '%Nucleoplasm%'` or `subcellular_location ILIKE '%Nucleoli%'` or `subcellular_location ILIKE '%Nuclear%'`
     - `'Intracellular'` if `subcellular_location IS NOT NULL` (cytosol, mitochondria, ER, Golgi, vesicles, etc.)
     - `'Unknown'` otherwise.
  4. **Experimental structure coverage** (`Missing Signal 5`): Expose `u.pdb_count` (`INTEGER`) and `u.pdb_count > 0 AS has_experimental_structure` (`BOOLEAN`).

#### Step 4.3: Drug Dimension & Drug-Target-Disease Fact (`Missing Signal 1`, `P2-4`)
- **Files:** [dim_drug.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/dim_drug.sql), [fact_drug_target_disease.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/fact_drug_target_disease.sql)
- **Sub-steps:**
  1. In `dim_drug.sql`, project `COALESCE(m.has_been_withdrawn, FALSE) AS has_been_withdrawn` and `COALESCE(m.has_black_box_warning, FALSE) AS has_black_box_warning`.
  2. In `fact_drug_target_disease.sql`, preserve target-level `max_clinical_stage` (mapped to numeric `target_max_phase` `SMALLINT` using the same strict `CASE` map as `dim_drug`) alongside `mechanism_of_action` and `action_type`.

#### Step 4.4: Channel-Separated Evidence Fact & Serving Size Pruning (`P0-4`)
- **File:** [fact_protein_disease_evidence.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/fact_protein_disease_evidence.sql)
- **Sub-steps:**
  1. Split `datasource_id` strictly per Open Targets' official datatype taxonomy:
     - `genetic_score`: `'gwas_credible_sets'`, `'eva'`, `'clingen'`, `'gene_burden'`, `'genomics_england'`, `'orphanet'`, `'uniprot_variants'`, `'gene2phenotype'` (human germline only — **`impc` and `uniprot_literature` removed**).
     - `somatic_score`: `'eva_somatic'`, `'cancer_gene_census'`, `'intogen'`, `'cancer_biomarkers'`.
     - `known_drug_score`: `'clinical_precedence'`, `'chembl'`.
     - `functional_score`: `'crispr'`, `'crispr_screen'`.
     - `animal_model_score`: `'impc'`.
     - `rna_score`: `'expression_atlas'` (correlative bulk RNA only).
     - `literature_score`: `'europepmc'`, `'uniprot_literature'`.
     - `pathway_score`: `'reactome'`.
  2. `INNER JOIN` to `{{ ref('fact_protein_disease') }}` on `(uniprot_accession, efo_id)` so `fact_protein_disease_evidence` shares the exact same `overall_score >= 0.1` floor (~697k rows instead of 4.35M rows — cuts Parquet export size by ~84%).

#### Step 4.5: ChEMBL Bioactivity Fact — Endpoint Integrity, Assay Stratification & Selectivity (`P0-6`, `Missing Signal 3`)
- **File:** [fact_bioactivity.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/fact_bioactivity.sql)
- **Sub-steps:**
  1. Change grain to `(chembl_id, uniprot_accession, standard_type, assay_type)` (`standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')`, `assay_type IN ('B', 'F')`).
  2. Replace `min_ic50_nm` with `median_value_nm` computed deterministically from `median_pchembl` as `CAST(POWER(10.0, 9.0 - MEDIAN(b.pchembl_value)) AS DOUBLE)` (outlier-resistant and unit-consistent across `IC50`/`Ki`/`Kd`/`EC50`).
  3. Add `max_confidence_score` (`SMALLINT`, `MAX(b.confidence_score)`).
  4. Add `is_clinical_drug` (`BOOLEAN`, `LEFT JOIN dim_drug` on `chembl_id`).
  5. Compute compound selectivity CTE `compound_selectivity`: count of distinct `uniprot_accession` targets per `chembl_id` where `median_pchembl >= 6.0` (≤ 1 µM) → expose as `n_active_targets` (`INTEGER`).
  6. Update `_schema.yml` grain description to `"Quantitative ChEMBL bioactivity per (compound, protein, endpoint, assay type)"` and contract columns.

#### Step 4.6: Structured Target Safety Liabilities Fact (`Missing Signal 2`)
- **New File:** `models/marts/fact_target_safety.sql`
- **Sub-steps:**
  1. Unnest `stg_ot_targets.safety_liabilities` joined to `dim_protein` on `uniprot_accession`.
  2. Extract per-row attributes (defensively checking struct field names from live `bronze.ot_targets`):
     - `uniprot_accession` (`VARCHAR`)
     - `safety_event` (`VARCHAR`, e.g. `event`)
     - `event_id` (`VARCHAR`, e.g. `eventId`)
     - `datasource` (`VARCHAR`, e.g. `datasource`)
     - `effect_direction` (`VARCHAR`, derived from `effects` list: e.g. `Activation/Inhibition` + `dosing`)
     - `affected_biosystems` (`VARCHAR`, concatenated unique `biosamples.tissueLabel` / `cellLabel`)
  3. Deduplicate on `(uniprot_accession, safety_event, datasource, effect_direction)`.
  4. Register enforced dbt contract and tests in `models/marts/_schema.yml` (~3k rows, <100 KB Parquet).

#### Step 4.7: Pathway Membership & Interaction Facts (`P1-3`, `P1-4`)
- **Files:** [fact_pathway_membership.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/fact_pathway_membership.sql), [fact_interaction.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/fact_interaction.sql)
- **Sub-steps:**
  1. In `fact_pathway_membership.sql`, carry `top_level_reactome_id` and `top_level_pathway_name` from `stg_reactome`.
  2. In `fact_interaction.sql`, carry `MAX(physical_score) AS physical_score` and `BOOL_OR(is_physical_interaction) AS is_physical_interaction` alongside `MAX(combined_score) AS combined_score`.

---

### Workstream 5 — Serving Marts & SCD2 Snapshots

Targets: **P0-1**, **P0-2**, **P0-3**, **P0-4**, **P0-5**, **P1-1**, **P1-2**, **P1-3**, **P2-2**.

#### Step 5.1: Overhaul `mart_druggability_transfer.sql` (`P0-1`, `P2-2`)
- **File:** [mart_druggability_transfer.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/mart_druggability_transfer.sql)
- **Sub-steps:**
  1. **Calibrated whitened similarity threshold**: After Workstream 3 runs on live `fact_embedding`, inspect the whitened `fact_protein_neighbor` quantiles and Pfam-family precision curve, and set the SQL threshold to the empirically calibrated cutoff (expected ~`>= 0.65`–`0.75` whitened cosine; document exact precision@threshold in the SQL header).
  2. **Strict undrugged vs. early clinical split**:
     - Add `candidate_clinical_status`: `'Undrugged'` when `dta.max_drug_phase IS NULL`, `'Early Clinical (Ph1-2)'` when `dta.max_drug_phase IN (0, 1, 2)`. Default filter keeps `COALESCE(dta.max_drug_phase, -1) < 3` while exposing `candidate_clinical_status` so Page 4 defaults strictly to `'Undrugged'`.
  3. **Require genetic support**: Require `COALESCE(ev.genetic_score, 0) + COALESCE(ev.somatic_score, 0) >= 0.10` (eliminates the 2,129 zero-genetic-evidence noise rows).
  4. **Full `pfam_ids` array domain overlap**:
     - Join `stg_uniprot.pfam_ids` for both candidate and neighbor; compute `shared_pfam_ids = list_intersect(u.pfam_ids, dn.pfam_ids)` and `same_pfam_family = (len(shared_pfam_ids) > 0)`.
     - Require `same_pfam_family = TRUE` (or expose `shared_pfam_ids` and filter to shared catalytic/Pfam domain by default so SH2-only / cross-fold false transfers are prevented or clearly flagged).
  5. **Small-molecule modality & atomic representative drug selection**:
     - Restrict `drugged_neighbors` to `d.modality = 'Small molecule'` AND `d.max_phase >= 3` AND `NOT d.has_been_withdrawn`.
     - Replace the 3 non-atomic `ARG_MAX` calls with a single deterministic `ROW_NUMBER()` over `(fdt.uniprot_accession ORDER BY d.max_phase DESC, COALESCE(drug_bio.median_pchembl, 0) DESC, fdt.chembl_id ASC)` so `neighbor_top_drug_chembl_id`, `neighbor_top_drug_name`, `neighbor_top_modality`, `neighbor_top_moa`, `neighbor_top_action_type`, and `neighbor_drug_pchembl` all come from the **exact same `chembl_id`**.
  6. **Carry truncation & tractability metadata**: Include `u.sm_tractability_tier`, `u.was_truncated AS candidate_was_truncated`, `dn.was_truncated AS neighbor_was_truncated`, and `u.subcellular_compartment`.

#### Step 5.2: Enrich `mart_target_prioritization.sql` (`P0-3`, `P0-4`, `P0-5`, `P1-2`, `Missing Signal 4`)
- **File:** [mart_target_prioritization.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/mart_target_prioritization.sql)
- **Sub-steps:**
  1. Add `dd.therapeutic_areas` (`VARCHAR[]`) alongside prioritized `dd.therapeutic_area`.
  2. Add all separated evidence channels from `fact_protein_disease_evidence`: `genetic_score`, `somatic_score`, `known_drug_score`, `functional_score`, `animal_model_score`, `rna_score`, `literature_score`, `pathway_score`.
  3. Add tiered tractability & safety context from `dim_protein`: `sm_tractability_tier`, `ab_tractability_tier`, `has_protac_tractability`, `has_other_clinical_modality`, `max_tissue_ntpm`, `is_vital_organ_top_tissue`, `subcellular_compartment`, `pdb_count`, `has_experimental_structure`.
  4. Add `total_drugs_any_phase` (distinct clinical drugs across all phases) and `top_action_type` (for drugged targets, from `fact_drug_target_disease` atomic `ROW_NUMBER()`) so Page 1 can support the 3-way pill (`All` | `No Approved/Ph3+` | `No Clinical Drug`) and display pharmacological directionality.

#### Step 5.3: Enrich `mart_atlas_points.sql` (`P0-5`, `P1-2`, `P1-3`, `P2-2`, `Missing Signal 4`)
- **File:** [mart_atlas_points.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/mart_atlas_points.sql)
- **Sub-steps:**
  1. Replace `ARG_MIN(pathway_name, reactome_id)` with the protein's deterministic **top-level Reactome pathway** (`ARG_MIN(top_level_pathway_name, top_level_reactome_id)` where `top_level_pathway_name IS NOT NULL`, choosing one of the 29 canonical Reactome roots).
  2. Add `sm_tractability_tier`, `ab_tractability_tier`, `has_protac_tractability`, `has_other_clinical_modality`, `max_tissue_ntpm`, `subcellular_compartment`, `pdb_count`, and `COALESCE(e.was_truncated, FALSE) AS was_truncated`.

#### Step 5.4: Fix `mart_variant_benchmark.sql` & `mart_variant_benchmark_curves.sql` (`P1-1`)
- **Files:** [mart_variant_benchmark.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/mart_variant_benchmark.sql), [mart_variant_benchmark_curves.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/mart_variant_benchmark_curves.sql)
- **Sub-steps:**
  1. In `mart_variant_benchmark.sql`:
     - Remove the duplicate `global_2star` vs `global` duplication: emit **`global_2star_plus`** (`review_stars >= 2`, accurately describing the 28k scored cohort) — and only emit `global_1star_plus` if 1-star variants exist (`HAVING COUNT(*) > n_2star`), OR emit `global_2star_plus` as the single primary global scope.
     - Add a **`macro_per_gene`** summary row aggregating across all qualifying `per_gene` rows (`uniprot_accession = 'ALL_PER_GENE'`, `n_variants = COUNT(*) of genes` or total variants + `roc_auc = AVG(roc_auc)`, `pr_auc = AVG(pr_auc)`, plus dedicated columns `median_per_gene_roc_auc` / `median_per_gene_pr_auc` or emitting both `macro_per_gene_mean` and `macro_per_gene_median` cleanly under the existing schema!). Keeping the existing schema clean with two explicit scopes (`macro_per_gene_mean`, `macro_per_gene_median`) avoids nullable columns on other rows and preserves crisp contracts.
  2. In `mart_variant_benchmark_curves.sql`:
     - Align `benchmark_scope` to emit `global_2star_plus` (no duplicate identical curve).

#### Step 5.5: Fix SCD2 Snapshots & Build `mart_release_diff.sql` (`P0-2`)
- **Files:** [snap_drug_target_phase.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/snapshots/snap_drug_target_phase.sql), [snap_disease_evidence.sql](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/snapshots/snap_disease_evidence.sql), new `models/marts/mart_release_diff.sql`
- **Sub-steps:**
  1. **Fix `snap_drug_target_phase.sql`**:
     - Include `schema_epoch` in `unique_key` (`h.schema_epoch || '::' || h.chembl_id || '::' || t.uniprot_accession`) so `known_drug` (`25.03`, `25.09`) and `clinical_target` (`26.03+`) **never diff across an incompatible Open Targets schema break**.
     - Replay snapshots cleanly in MotherDuck after resetting `atlas.snapshots.snap_drug_target_phase`: `25.03` → `25.09` (comparable `known_drug` transitions), then `26.03` (initial baseline for the `clinical_target` epoch).
  2. **Fix `snap_disease_evidence.sql`**:
     - Add `CAST(ROUND(MAX(h.overall_score) * 20.0) / 20.0 AS DECIMAL(4, 2)) AS score_bucket` (0.05 bins) and set `check_cols=['score_bucket']` so 5th/6th-decimal harmonic-sum float drift stops closing 99.997% of rows.
     - Replay `25.03` → `25.09` → `26.03` cleanly after resetting `atlas.snapshots.snap_disease_evidence`.
  3. **Create `models/marts/mart_release_diff.sql`**:
     - Pure SQL mart reading directly from `stg_ot_drug_phase_history` and `stg_ot_associations_history` (and/or snapshot tables) to produce a clean, small, R2-exportable release tracker table with two `diff_type` slices:
       - `disease_evidence_shift`: consecutive release pairs (`25.03 -> 25.09`, `25.09 -> 26.03`) where `ABS(score_new - score_old) >= 0.15`, joined to `dim_protein` and `dim_disease` (`gene_symbol`, `disease_name`, `therapeutic_area`, `score_old`, `score_new`, `score_delta`).
       - `drug_phase_change`: consecutive **same-`schema_epoch`** release pairs only (`25.03 -> 25.09` within `known_drug`; future `26.03 -> 26.06` within `clinical_target`) where `phase_new <> phase_old` (explicitly excluding `25.09 -> 26.03` cross-epoch rows, and tagging `change_label`: `'Phase Advanced'` / `'Phase Reduced'` — never labeling absent rows `'Clinical Failure'`).
     - Register enforced contract and dbt unit tests in `models/marts/_schema.yml` and `models/marts/_unit_tests.yml`.

#### Step 5.6: Update Enforced dbt Contracts & Unit Tests
- **Files:** [models/marts/_schema.yml](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/_schema.yml), [models/marts/_unit_tests.yml](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/models/marts/_unit_tests.yml)
- **Sub-steps:**
  1. Update every altered Gold model's `contract: enforced: true` column list and data types.
  2. Add dbt unit tests covering:
     - `dim_disease`: multi-parent cancer/diabetes priority resolution (`breast carcinoma`, `NSCLC`, `type 2 diabetes`).
     - `dim_protein`: Tau `NULL` when `max_tissue_ntpm < 1.0`, tiered SM/AB tractability (`KRAS`/`HBB` not `Clinical`/`High-Conf` AB), vital-organ flag.
     - `fact_protein_disease_evidence`: `impc` isolated into `animal_model_score`, `crispr` into `functional_score`, `expression_atlas` into `rna_score`, floor semi-join to `fact_protein_disease`.
     - `fact_bioactivity`: `median_value_nm` calculation, `assay_type` grain, `n_active_targets` selectivity count, `is_clinical_drug`.
     - `mart_druggability_transfer`: `Small molecule` filter, non-withdrawn filter, atomic representative drug selection, full `pfam_ids` overlap.
     - `mart_release_diff`: zero cross-epoch drug diffs (`25.09 -> 26.03` excluded), `|Δscore| >= 0.15` filtering.

---

### Workstream 6 — Serving Export, AssetChecks & Phase 4 UX Spec Alignment

Targets: **P0-2** (R2 export), **P0-6** (RAM cap), **P1-1** (benchmark check), **P1-5** (LLM framing), **P2-1** (tautological check), **P2-2** (`was_truncated`), **P2-3** (sequence track), and all **Page 1–4 UX adjustments**.

#### Step 6.1: Update `serving_export.py`
- **File:** [serving_export.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/warehouse/serving_export.py)
- **Sub-steps:**
  1. Add `("fact_target_safety", "*", "uniprot_accession, safety_event")` and `("mart_release_diff", "*", "diff_type, release_to DESC, ABS(score_delta) DESC")` to `SERVING_TABLE_SPECS` and `@asset(deps=[...])`.
  2. Update `fact_embedding` projection from `"uniprot_accession, umap_x, umap_y"` to `"uniprot_accession, umap_x, umap_y, was_truncated"` (`P2-2`).
  3. Add optional `where_sql` support to `export_table_to_parquet` (or keep full `fact_bioactivity` if post-P0-6 hygiene already shrinks it under ~40 MB; if still > 60 MB compressed, filter serving export to `is_clinical_drug OR (median_pchembl >= 6.0 AND assay_count >= 2)` while keeping 100% of rows in MotherDuck).
  4. Update [test_serving_adapter.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/apps/ui/tests/test_serving_adapter.py) and [test_iceberg_and_warehouse.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/tests/test_iceberg_and_warehouse.py).

#### Step 6.2: Fix & Strengthen Dagster `AssetChecks` (`P2-1`, `P1-1`)
- **File:** [checks.py](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/pipelines/atlas/assets/checks.py)
- **Sub-steps:**
  1. Fix tautological `check_fact_protein_disease_mapping_coverage`: query `stg_ot_targets` / `stg_ot_associations` (distinct human protein-coding ENSG IDs with `uniprot_accession IS NOT NULL`) vs. those matching `dim_protein` — measuring real upstream-to-Gold mapping loss rather than an inner-joined table against itself.
  2. Update `check_esm2_clinvar_benchmark_auroc` to query `benchmark_scope = 'global_2star_plus'` AND verify `macro_per_gene_median` ROC-AUC `>= 0.80`.
  3. Add two new scientific regression `AssetChecks`:
     - `check_neighbors_whitening_spread`: asserts `fact_protein_neighbor` `p50` similarity `< 0.85` (guards against silent return of unwhitened anisotropic embeddings).
     - `check_release_diff_no_cross_epoch_drug_jumps`: asserts zero rows in `mart_release_diff` with `diff_type = 'drug_phase_change'` spanning `'25.03'`/`'25.09'` to `'26.03'`.

#### Step 6.3: Lock Phase 4 Scientific UX Rules into `docs/v2_revamp_plan.md`
- **File:** [v2_revamp_plan.md](file:///c:/Users/romen/Documents/Personal%20Data%20Projects/human-protein-atlas/docs/v2_revamp_plan.md) (Section 6 & Phase 4)
- **Sub-steps:** Document the concrete Page 1–4 scientific guardrails before writing a single line of Streamlit UI:
  - **Page 1 (Target Discovery):** Multi-label `therapeutic_areas` filtering (`list_contains`); direct-association caption; NULL-renormalized composite score rounded to 2 decimals; Human Genetics (`genetic_score + somatic_score`) vs. Overall toggle; `Constraint / Safety (LOEUF + OT Safety)` clipped `[0, 1.5]` with oncology caveat; `top_tissue` + vital-organ warning next to `Tau`; 3-way clinical filter (`All` | `No Approved/Ph3+` | `No Clinical Drug`); `top_action_type` column + GoF/LoF directionality banner.
  - **Page 2 (Proteome Atlas):** Color-by tiered `sm_tractability_tier`/`ab_tractability_tier` and 29 top-level Reactome pathways; neutral gray for `NULL` `LOEUF`/`Tau`; lasso enrichment using **fold-enrichment vs. proteome background (`n >= 3`)** instead of raw counts; UMAP sequence-similarity & `11.3%` truncation disclosure.
  - **Page 3 (Target Deep-Dive):** UniProt `function_raw` primary + expandable `"Plain-English AI Summary (93% audited)"`; 3D AlphaFold apo/precursor/`pLDDT != druggability` caption + experimental `pdb_count` badge + ClinVar Pathogenic (red) vs. Benign (blue) with `review_stars >= 1` filter & `esm2_llr` hotspot table; HPA Bulk mRNA (`nTPM`) chart with `1.0 nTPM` detection-floor line & secreted badge; STRING Functional Association Network label + Physical-Only toggle (`is_physical_interaction`) + partner degree; ChEMBL panel faceted by `standard_type` (`IC50`/`Ki`/`Kd`/`EC50`) and `assay_type` (`Binding`/`Functional`), defaulting to clinical drugs with probe toggle (`assay_count >= 2`, `n_active_targets` selectivity, `median_pchembl`, `median_value_nm`) plus `has_been_withdrawn`/`has_black_box_warning` badges and `fact_target_safety` liability table; full separated Evidence Channel chart; 1D **ClinVar + ESM-2 LLR** primary sequence track with Kyte-Doolittle/MW/pI in a collapsed `"Precursor Biophysical Reference"` expander.
  - **Page 4 (AI Lab & Release Tracker):** Whitened Druggability Transfer explorer framed as sequence-homology hypothesis generator (pseudokinase & LoF/GoF caveats, `Undrugged` default, `was_truncated` badge); ClinVar benchmark showing `global_2star_plus` (`n=28,000`) + `macro_per_gene_mean`/`median` (140 genes) + per-gene scatter + non-clinical disclaimer; Release Tracker built on `mart_release_diff` (material disease evidence shifts `|Δ| >= 0.15` + epoch-safe `25.03 -> 25.09` drug phase changes + explicit `26.03 clinical_target` schema migration callout); honest **LLM Faithfulness Audit Card** from `mart_llm_eval_summary` (`93%` faithfulness, same-model judge caveat, real failure examples).

---

## 2. Live Materialization Sequence (MotherDuck + R2)

Execute strictly in this order after all unit tests and `--target ci` pass:

1. **Re-ingest updated Bronze Iceberg tables** (Dagster `ingest` group — all free public FTP/REST APIs, ~5–15 min total):
   - `chembl_bioactivity_raw`
   - `ot_drug_molecules_raw`
   - `ot_drug_phase_history_raw`
   - `hpa_proteome_raw`
   - `string_interactions_raw`
   - `reactome_pathways_raw`
   - `uniprot_human_reviewed_raw`
2. **Sync Bronze views into MotherDuck**: materialize `sync_bronze_views` (or `dbt run-operation` / Dagster warehouse sync).
3. **Recompute whitened ESM-2 neighbors** (\$0 local CPU, < 30 sec):
   - Materialize `protein_neighbors` (`neighbors.py` reading existing `fact_embedding` from MotherDuck).
4. **Reset & replay SCD2 snapshots cleanly**:
   - Drop/reset `atlas.snapshots.snap_drug_target_phase` and `atlas.snapshots.snap_disease_evidence` (only after explicit confirmation per data-safety rules, since both are deterministic rebuilds from Bronze history).
   - Run `dbt snapshot --target dev --vars '{"ot_snapshot_release": "25.03"}'`, then `"25.09"`, then `"26.03"`.
5. **Rebuild Gold warehouse**:
   - Run `uv run dbt build --target dev` (includes seeds, staging, marts, contracts, and `real_data` tests).
6. **Run Dagster `AssetChecks` & export R2 Serving Parquet**:
   - Materialize `all_asset_checks` and `export_serving_marts` → `r2://atlas-serving/v2/`.

---

## 3. End-of-Phase-3.5 Verification & Scientific Acceptance Gate

Every single check below MUST pass before unlocking Phase 4.

### 3.1 Automated Engineering Verification Gate

```powershell
# 1. Full offline quality gate (ruff, pyright strict, pytest incl. UI reqs sync, dbt build --target ci)
uv run python scripts/check.py

# 2. Live MotherDuck dbt build + contracts + unit tests + real_data tests
uv run dbt build --target dev --project-dir models --profiles-dir models
```

- Zero `ruff` warnings, zero `pyright` errors, 100% `pytest` pass, 100% `dbt build --target ci` and `--target dev` pass (including all `contract: enforced: true` Gold models and new dbt unit tests).
- All Dagster `AssetChecks` green (`check_dim_protein_quality_gate`, non-tautological `check_fact_protein_disease_mapping_coverage`, `check_esm2_clinvar_benchmark_auroc`, `check_neighbors_whitening_spread`, `check_release_diff_no_cross_epoch_drug_jumps`, and all Iceberg snapshot checks).

### 3.2 Quantitative Scientific Acceptance Queries (Run Against Live MotherDuck `atlas.main`)

Run every query below against MotherDuck (and verify identical results against the exported local R2 Parquet serving views via `apps/ui/data.py`):

| Defect ID | Check Description | SQL Verification Query | Pass Criterion |
|---|---|---|---|
| **P0-1a** | Anisotropy eliminated in `fact_protein_neighbor` | `SELECT QUANTILE_CONT(similarity, 0.10) AS p10, QUANTILE_CONT(similarity, 0.50) AS p50, QUANTILE_CONT(similarity, 0.90) AS p90 FROM fact_protein_neighbor;` | `p50 < 0.70` (wide dynamic range; no longer collapsed at `0.977`). |
| **P0-1b** | `mart_druggability_transfer` precision & modality hygiene | `SELECT COUNT(*) AS n_rows, SUM(CASE WHEN NOT same_pfam_family THEN 1 ELSE 0 END) AS diff_pfam, SUM(CASE WHEN neighbor_top_modality <> 'Small molecule' THEN 1 ELSE 0 END) AS non_sm, SUM(CASE WHEN max_genetic_score + COALESCE(max_somatic_score, 0) < 0.10 THEN 1 ELSE 0 END) AS no_gen FROM mart_druggability_transfer;` | `n_rows` in crisp high-precision range (hundreds–low thousands, not 15,923); `diff_pfam = 0`; `non_sm = 0`; `no_gen = 0`. |
| **P0-1c** | Known false-positive pairs removed | `SELECT gene_symbol, neighbor_gene_symbol, neighbor_top_drug_name FROM mart_druggability_transfer WHERE (gene_symbol='MSH2' AND neighbor_gene_symbol IN ('PSMD11','GUCY1B1')) OR (gene_symbol='PTPN11' AND neighbor_gene_symbol='SYK') OR (gene_symbol='ARSB' AND neighbor_gene_symbol='ARSA');` | **0 rows** returned. |
| **P0-2a** | Zero fake cross-epoch Phase 4 approvals | `SELECT release_from, release_to, COUNT(*) FROM mart_release_diff WHERE diff_type = 'drug_phase_change' GROUP BY 1, 2;` | Only same-epoch pairs (`25.03 -> 25.09`); **0 rows** for `25.03 -> 26.03` or `25.09 -> 26.03`; total `25.03 -> 25.09` transitions realistic (< 200, not 1,470). |
| **P0-2b** | `snap_disease_evidence` float-drift eliminated | `SELECT release_version, COUNT(*) AS rows, SUM(CASE WHEN dbt_valid_to IS NOT NULL THEN 1 ELSE 0 END) AS closed FROM atlas.snapshots.snap_disease_evidence GROUP BY 1;` | Closed rate for `25.03`/`25.09` is a realistic minority (< 30%), not `99.997%`–`100%`. |
| **P0-2c** | `mart_release_diff` material evidence shifts | `SELECT MIN(ABS(score_delta)) AS min_delta, COUNT(*) FROM mart_release_diff WHERE diff_type = 'disease_evidence_shift';` | `min_delta >= 0.15`, non-zero rows across both `25.03 -> 25.09` and `25.09 -> 26.03`. |
| **P0-3** | Disease ontology sentinel check | `SELECT efo_id, disease_name, therapeutic_area, therapeutic_areas FROM dim_disease WHERE efo_id IN ('EFO_0000305', 'EFO_0003060', 'MONDO_0005148');` | `breast carcinoma` (`EFO_0000305`) = `'cancer or benign tumor'`; `NSCLC` (`EFO_0003060`) = `'cancer or benign tumor'`; `type 2 diabetes` (`MONDO_0005148`) = `'endocrine system disease'` or `'nutritional or metabolic disease'` (never `'phenotype'` or `'integumentary system disease'`). |
| **P0-4** | Evidence channels separated & pruned | `SELECT COUNT(*) AS n_rows, COUNT(animal_model_score) AS n_impc, COUNT(functional_score) AS n_crispr, COUNT(rna_score) AS n_rna FROM fact_protein_disease_evidence;` plus compare `n_rows` to `SELECT COUNT(*) FROM fact_protein_disease;` | `n_rows <= fact_protein_disease` count (~697k, down from 4.35M); `n_impc > 0`; `n_crispr > 0`; `impc` absent from `genetic_score`. |
| **P0-5** | Tractability tier sentinel check | `SELECT gene_symbol, sm_tractability_tier, ab_tractability_tier, has_other_clinical_modality, is_druggable_ab FROM dim_protein WHERE gene_symbol IN ('EGFR', 'PCSK9', 'TP53', 'DRD2', 'KRAS', 'HBB', 'INS');` | `KRAS` and `HBB`: `ab_tractability_tier NOT IN ('Clinical Precedence', 'Predicted High-Conf Surface/Secreted')` and `is_druggable_ab = FALSE`; `PCSK9`: `ab_tractability_tier = 'Clinical Precedence'` and `has_other_clinical_modality = TRUE`; `EGFR`: both SM & AB `'Clinical Precedence'`; total proteome `is_druggable_ab` < 25% (down from 47.6%). |
| **P0-6** | ChEMBL endpoint & validity hygiene | `SELECT standard_type, assay_type, COUNT(*) AS n, MEDIAN(median_pchembl) AS med_p, MIN(max_confidence_score) AS min_conf FROM fact_bioactivity GROUP BY 1, 2 ORDER BY 1, 2;` | Only `IC50`, `Ki`, `Kd`, `EC50` with `assay_type IN ('B','F')`; `min_conf >= 8`; **0** `Potency`/`AC50`/`ED50` rows; column `min_ic50_nm` gone and `median_value_nm`, `is_clinical_drug`, `n_active_targets` populated. |
| **P1-1** | ClinVar benchmark scopes & macro per-gene | `SELECT benchmark_scope, n_variants, ROUND(roc_auc, 4) AS roc, ROUND(pr_auc, 4) AS pr FROM mart_variant_benchmark WHERE benchmark_scope <> 'per_gene';` | Exactly `global_2star_plus` (`n=28,000`, `roc >= 0.90`), `macro_per_gene_mean` (`roc >= 0.91`), `macro_per_gene_median` (`roc >= 0.94`); no duplicate `global`/`global_2star`. |
| **P1-2** | HPA Tau noise floor | `SELECT COUNT(*) FROM dim_protein WHERE COALESCE(max_tissue_ntpm, 0) < 1.0 AND tissue_specificity_tau IS NOT NULL;` | **0 rows** (down from 490). |
| **P1-3** | Reactome top-level pathway cardinality | `SELECT COUNT(DISTINCT top_pathway_name) AS n_roots, COUNT(*) FILTER (WHERE top_pathway_name IS NOT NULL) AS n_covered FROM mart_atlas_points;` | `n_roots <= 29` canonical Reactome root pathways; `n_covered > 11,000`. |
| **P1-4** | STRING physical vs. functional split | `SELECT is_physical_interaction, COUNT(*) FROM fact_interaction GROUP BY 1;` | Both `TRUE` (physical subset) and `FALSE` (functional-only) populated cleanly. |
| **P2-2** | Truncation flag exposed | `SELECT was_truncated, COUNT(*) FROM mart_atlas_points GROUP BY 1;` | `TRUE` ≈ `2,302` (~11.3% of proteome), `FALSE` ≈ `18,127`. |
| **P2-4** | HPA comma-separated accessions fixed | `SELECT COUNT(*) FROM stg_hpa WHERE uniprot_accession LIKE '%,%';` | **0 rows** (down from 35). |
| **Signals 1–5** | New translational fields populated | Check `SUM(has_been_withdrawn)` & `SUM(has_black_box_warning)` in `dim_drug`; `COUNT(*)` in `fact_target_safety`; `subcellular_compartment` breakdown in `dim_protein`; `SUM(has_experimental_structure)` in `dim_protein`. | All non-zero, realistic counts (`has_been_withdrawn > 50`, `fact_target_safety > 1,500`, `has_experimental_structure > 6,000`, zero `NULL` compartments). |

### 3.3 Budget, Serving Footprint & Memory Cap Check

1. **R2 Serving total size**: Verify `v2/manifest.json` reports `total_bytes < 150 MB` (expect ~80–120 MB after pruning `fact_protein_disease_evidence` and qHTS ChEMBL rows).
2. **Total storage ceiling**: Verify R2 Iceberg Bronze + R2 Serving + MotherDuck Gold stays `< 3 GB` (well within \$0 free limits).
3. **In-process DuckDB peak memory test**: Run a local read-only query sweep across all serving Parquet tables under `memory_limit='400MB'` and `threads=2` (including `mart_target_prioritization`, `mart_atlas_points`, `fact_bioactivity`, `mart_druggability_transfer`, `mart_release_diff`, and `fact_target_safety`) and assert peak RSS `< 500 MB` and median query latency `< 50 ms`.

### 3.4 Final Scientific Sign-Off Before Phase 4

- Re-invoke `bio-reviewer` on the updated Gold marts and live MotherDuck query results from Section 3.2.
- Confirm verdict flips from **HOLD** → **GO for Phase 4**, then start Phase 4 Streamlit implementation.
