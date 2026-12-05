# Protein Atlas — Data Source Manifest

## What this document is

This document defines the **data contract** of the protein atlas. It answers, precisely, four questions for every external data source the project uses:

1. **Where does the data come from?** (URL, format, access method)
2. **What exactly do we pull from it?** (specific column names, with example values)
3. **How does it join to everything else?** (the key, with a worked example)
4. **What do we trust and what should we watch out for?** (license, refresh cadence, gotchas)

If you can answer those four questions for every source, you can build the pipeline. If you can't, you can't. This is the document that prevents the "I have data in fifteen folders and don't know what's in any of them" failure mode that kills most personal projects.

A reviewer reading the repo will look for exactly this document. Having it is the difference between "this project gathers data from public sources" and "this project gathers data from `uniprot.proteins`, `string.protein_links_v12`, `opentargets.target_disease_associations_24.09`, etc." The second framing reads as production engineering.

---

## The eight active sources at a glance

| # | Source | What it adds to the atlas | Access | Format | License |
|---|---|---|---|---|---|
| 1 | **UniProt** (`2026_01`) | Name, sequence, length, family, raw function text | REST API + bulk FTP | JSON | CC-BY 4.0 |
| 2 | **STRING-DB** (`v12.0`) | High-confidence protein-protein interactions | Bulk download | TSV (gzipped) | CC-BY 4.0 |
| 3 | **Human Protein Atlas** (`v24`) | Subcellular location, protein class, consensus organ RNA (`nTPM` + Tau) | Bulk download | TSV / ZIP | CC-BY-SA 3.0 |
| 4 | **Open Targets** (`25.03`–`26.03`) | Disease hierarchy, channel evidence, clinical drugs, MoA, tractability, safety, SCD2 history | Bulk download | Parquet | CC0 |
| 5 | **ChEMBL** (`v37`) | Quantitative potency (`pchembl_value`, `IC50`/`Ki`) & target IDs | Bulk SQL dump + TXT mapping | SQLite (DuckDB-filtered) + TSV | CC-BY-SA 3.0 |
| 6 | **gnomAD** (`v4.1`) | Gene constraint metrics (`LOEUF`, `pLI`, `mis_z`) | Bulk download | TSV | ODbL / CC-BY 4.0 |
| 7 | **Reactome** | Human protein-to-pathway memberships | Bulk download | TSV | CC0 |
| 8 | **ClinVar** (`2026-11-30`) | GRCh38 missense pathogenic/benign clinical variants | Bulk FTP (`variant_summary.txt.gz`) + UniProt ID mapping | TSV (gzipped) | Public domain |

**Anchor identifier across all eight: the UniProt accession** (e.g., `P01308` for insulin). Every other source either uses this directly or joins deterministically through UniProt's `ensembl_gene_id` / `string_protein_id` / `idmapping` keys (never on gene symbol).

---

## How the eight sources connect

```
                          ┌────────────────────────────┐
                          │          UniProt           │  ← anchor: uniprot_accession (P01308)
                          │   (20,429 reviewed human)  │     also: ensembl_gene_id, string_protein_id
                          └─────────────┬──────────────┘
                                        │
        ┌───────────────┬───────────────┼───────────────┬───────────────┬───────────────┐
        ▼               ▼               ▼               ▼               ▼               ▼
 ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐
 │   STRING   │  │    HPA     │  │Open Targets│  │   ChEMBL   │  │   gnomAD   │  │  Reactome  │
 │            │  │            │  │            │  │            │  │            │  │            │
 │ 9606.ENSP  │  │ UniProt +  │  │   ENSG*    │  │ component  │  │   ENSG*    │  │  UniProt   │
 │ (4-tier →  │  │ ENSG* RNA  │  │ proteinIds │  │  accession │  │ MANE/canon │  │   direct   │
 │  UniProt)  │  │ consensus  │  │ → UniProt  │  │ → UniProt  │  │ → ENSG     │  │   column   │
 └────────────┘  └────────────┘  └────────────┘  └────────────┘  └────────────┘  └────────────┘
  interactions     tissues +      diseases/drugs   bioactivity     constraint       pathways
                  specificity     MoA + history     (pChEMBL)       (LOEUF/pLI)
```

---

## Source 1 — UniProt

### What it is

UniProt is the world's reference catalog of proteins. Run by the EBI in the UK, the SIB in Switzerland, and PIR in the US. The "Swiss-Prot" subset (~570k entries) is human-reviewed; the "TrEMBL" subset (~250M entries) is auto-generated. **For this project we use Swiss-Prot only, filtered to human (taxonomy 9606)** — about 20,400 proteins.

### Why we need it

UniProt is the **anchor** of the entire data model. The accession (`P01308`, `P53_HUMAN`, etc.) is the primary key for every other join. UniProt also provides:

- The amino acid sequence (the input to ESM-2)
- The protein name, gene symbol, length, family
- A free-text `FUNCTION` field that the LLM rewrites into plain English

### How to get it

Two paths. For the bulk load (the one-shot ingest that builds the whole atlas), use the **proteomes FTP dump** which is much faster than the API. For incremental refreshes (a few dozen proteins at a time), use the REST API.

**Bulk:** [https://ftp.uniprot.org/pub/databases/uniprot/current_release/knowledgebase/proteomes/](https://ftp.uniprot.org/pub/databases/uniprot/current_release/knowledgebase/proteomes/) — download `UP000005640_9606.fasta.gz` (sequences) and `UP000005640_9606.xml.gz` (full annotations). Reference proteome for human, ~21,000 entries.

**API:** [https://rest.uniprot.org/uniprotkb/search](https://rest.uniprot.org/uniprotkb/search) with query parameters `query=reviewed:true+AND+organism_id:9606&format=json&size=500&cursor=...`. Paginated, ~40 calls to get everything.

### What we pull

| Field | Example | Used for |
|---|---|---|
| `primaryAccession` | `P01308` | Primary key |
| `secondaryAccessions` | `[Q14CN3]` | Legacy ID handling |
| `genes[0].geneName.value` | `INS` | HGNC symbol; used to join HPA and Open Targets |
| `proteinDescription.recommendedName.fullName.value` | `Insulin` | Display name |
| `sequence.length` | `110` | Story card field |
| `sequence.value` | `MALWMRLLPLLALLALWGPDPAAAFV…` | Input to ESM-2 |
| `comments[type=FUNCTION].texts[0].value` | `Insulin decreases blood glucose…` | Raw function; LLM rewrites this |
| `keywords[*].value` | `[Hormone, Diabetes mellitus, ...]` | Tagging, filtering |
| `dbReferences[type=Pfam].id` | `PF00049` | Protein family |
| `dbReferences[type=Ensembl].id` | `ENSG00000254647` | **Join key for Open Targets** |
| `dbReferences[type=STRING].id` | `9606.ENSP00000250971` | **Join key for STRING** |

### How it joins

UniProt **provides** every other source's join key. Pull all `dbReferences` and store them in a side table, then build the join in your warehouse.

| To reach… | Use UniProt's xref to… | Example |
|---|---|---|
| STRING | `STRING` xref | `P01308` → `9606.ENSP00000250971` |
| Open Targets | `Ensembl` xref (gene level) | `P01308` → `ENSG00000254647` |
| Human Protein Atlas | direct UniProt column in HPA file | `P01308` → row in `proteinatlas.tsv` |
| ChEMBL | direct UniProt column in ChEMBL `component_sequences` | `P01308` → `CHEMBL5881` |

### License, cadence, volume

- **License**: CC-BY 4.0. Attribution required; commercial use fine.
- **Refresh cadence**: UniProt releases monthly. For this project, **refresh once at project start**, then quarterly thereafter. The famous 100 proteins virtually never change; only their cross-references do.
- **Volume**: Human Swiss-Prot is ~30 MB compressed JSON. Trivial.

### Gotchas

- **Isoforms.** Some proteins have multiple isoforms (e.g., `P01308-1`, `P01308-2`). Use the canonical form (`P01308`) only — ignore isoforms in v1.
- **Secondary accessions.** UniProt sometimes merges entries, leaving old accessions as `secondaryAccessions`. Always resolve secondary → primary before joining.
- **The function text is biologist-flavored.** "Insulin decreases blood glucose concentration. It increases cell permeability to monosaccharides, amino acids and fatty acids…" — don't show this to a layperson without rewriting.

---

## Source 2 — STRING-DB

### What it is

STRING is a database of known and predicted protein-protein interactions, both physical (two proteins bind each other) and functional (two proteins act in the same pathway). Maintained by EMBL and the SIB. **Current version: v12.0** (released July 2023; v13 expected late 2025).

### Why we need it

This populates the **"who it talks to"** slot on every story card. For insulin, it gives us INSR (the receptor), IGF1 (sibling), SLC2A4 (the sugar gate it activates), GCG (its opposite).

### How to get it

Bulk download only — there is an API but it rate-limits hard for any meaningful query. Use the bulk files.

**URL**: [https://stringdb-downloads.org/download/](https://stringdb-downloads.org/download/) (or `https://string-db.org/cgi/download` for the friendlier browse)

**Files to download** (for human, species `9606`):

- `9606.protein.links.v12.0.txt.gz` — the interaction edges, ~190 MB compressed, ~1.6 GB uncompressed, ~11.7 million rows
- `9606.protein.aliases.v12.0.txt.gz` — the mapping from STRING's ENSP IDs to UniProt and gene symbols, ~25 MB

### What we pull

From `protein.links.v12.0.txt`:

| Column | Example | Used for |
|---|---|---|
| `protein1` | `9606.ENSP00000250971` | Source protein (STRING ID) |
| `protein2` | `9606.ENSP00000303830` | Target protein (STRING ID) |
| `combined_score` | `999` | Confidence, 0–1000 integer |

From `protein.aliases.v12.0.txt`:

| Column | Example | Used for |
|---|---|---|
| `#string_protein_id` | `9606.ENSP00000250971` | STRING ID |
| `alias` | `P01308` | UniProt accession (when `source` = `Ensembl_UniProt`) |
| `source` | `Ensembl_UniProt` | Filter to keep only UniProt mappings |

### How it joins

Two-step join through the aliases file:

```
STRING edge row:        9606.ENSP00000250971  ──linked to──  9606.ENSP00000303830
                                │                                    │
   aliases lookup ──────────────┘                                    └──────── aliases lookup
                                │                                    │
                                ▼                                    ▼
                          P01308 (INS)                          P06213 (INSR)
```

So one STRING interaction row, after joining the aliases twice, becomes a `(uniprot_a, uniprot_b, score)` triplet you can store directly.

**Filtering**: STRING ships with everything. For the story card, keep only edges with `combined_score >= 700` (the "high confidence" threshold STRING itself recommends), and for each protein keep the top 5 partners. That collapses 11.7M edges to roughly 100,000 useful ones.

**Grain in `fact_interaction`**: STRING reports each interaction symmetrically (A↔B and B↔A), and paralogous gene families (histones, HLA, …) resolve many distinct STRING/Ensembl gene entries onto a single UniProt accession (e.g. P62805/Histone H4 ← 14 Ensembl genes). Both effects fan a raw join out into "X interacts with X" self-loops and the same biological pair counted multiple times. The mart canonicalizes to **one row per unordered pair** — `uniprot_a = LEAST(...)`, `uniprot_b = GREATEST(...)`, `combined_score = MAX(...)` across any duplicate evidence — rather than inventing or arbitrarily picking one of several raw scores.

### License, cadence, volume

- **License**: CC-BY 4.0. Attribution required.
- **Refresh cadence**: STRING ships a major version every ~2 years. **Refresh once at project start.** No need to repeat unless v13 comes out.
- **Volume**: ~215 MB compressed, post-filter ~5 MB stored.

### Gotchas

- **The IDs are not UniProt.** This is the single biggest source of confusion. The aliases mapping step is mandatory.
- **The `combined_score` is an integer, not a probability.** Divide by 1000 to display as a confidence.
- **Many proteins map to multiple ENSP IDs** (different isoforms). Pick the canonical one — UniProt's `Ensembl` xref tells you which.

---

## Source 3 — Human Protein Atlas (HPA)

### What it is

The Human Protein Atlas is a Swedish project (Karolinska Institute) that has spent ~20 years systematically antibody-staining every human protein across 44 tissues and 64 cell lines. It's the source of truth for **"where in the body does this protein actually live?"**

### Why we need it

The "Made in / Travels through / Acts on" body diagram on the insulin card came from HPA. For every protein, HPA tells you which tissues express it strongly, weakly, or not at all, and which subcellular compartment it lives in (nucleus, membrane, cytoplasm, mitochondria, etc.).

### How to get it

**URL**: [https://www.proteinatlas.org/about/download](https://www.proteinatlas.org/about/download)

**Files**:

- `proteinatlas.tsv` (`hpa_proteome_raw`) — wide summary table with one row per gene (`Uniprot`, `Protein class`, `RNA tissue specificity`, `RNA tissue distribution`, `Subcellular location`).
- `rna_tissue_consensus.tsv.zip` (`hpa_tissue_consensus_raw`) — long-format consensus RNA expression across 50+ tissues (`Gene` Ensembl ID, `Gene name`, `Tissue`, `nTPM`; **1,026,292** Bronze rows), joined via `stg_uniprot.ensembl_gene_id` to build quantitative `fact_protein_tissue` (`981,037` rows) plus Yanai tissue-specificity Tau (`tissue_specificity_tau`) and `top_tissue` on `dim_protein`.

### What we pull from `proteinatlas.tsv`

| Column | Example | Used for |
|---|---|---|
| `Gene` | `INS` | HGNC gene symbol |
| `Uniprot` | `P01308` | **Direct join key** |
| `Protein class` | `Predicted secreted proteins, Plasma proteins` | Tag chips; source for the derived `dim_protein.family_group` atlas color |
| `RNA tissue specificity` | `Tissue enhanced` | "Made in" slot (replaces removed `Tissue expression`) |
| `RNA tissue distribution` | `Detected in single` | Breadth of expression |
| `Subcellular location` | `Vesicles, Golgi apparatus` | Detail field |
| `Disease involvement` | `Diabetes mellitus, FDA approved drug targets` | Tag chip |

> **v24 schema change**: the `Tissue expression` column (which previously gave "Tissue enhanced (pancreas)"-style values) was removed in HPA v24. `RNA tissue specificity` now carries the equivalent tissue category information. The specific tissue name is no longer available in a single summary column; use the long-format `normal_tissue.tsv` file if per-tissue detail is needed in a later version.

### How it joins

Direct: the `Uniprot` column gives you the accession. One `LEFT JOIN dim_protein ON hpa.Uniprot = dim_protein.uniprot_accession` and you're done.

### License, cadence, volume

- **License**: CC-BY-SA 3.0. Attribution required. The `-SA` part ("share-alike") means if you republish the data verbatim, you must license your version the same way. For a portfolio you display data through the UI; you're not republishing the raw file, so this is comfortable.
- **Refresh cadence**: Annual releases. Refresh once a year, otherwise stable.
- **Volume**: ~40 MB.

### Gotchas

- **The `Uniprot` column is sometimes empty** for less-characterized proteins. Use a `LEFT JOIN` and tolerate nulls.
- **Some genes have multiple HPA rows** (rare but happens). Deduplicate on `Uniprot`, keeping the first.
- **`Tissue expression` column removed in v24.** The ingest uses `RNA tissue specificity` in its place. The Bronze schema has no `tissue_expression` column — dbt staging maps `rna_tissue_specificity` to the "Made in" story-card slot.
- **`Protein class` is a union of memberships, not a taxonomy.** A single protein carries many comma-separated classes spanning function (`Enzymes`, `Transcription factors`), localization (`Predicted intracellular/membrane/secreted proteins`), pathway (`RAS pathway related proteins`), detection (`Plasma proteins`), markers (`CD markers`), and disease flags (`Cancer-related genes`) — e.g. TP53 is tagged both `Transcription factors` and `Transporters`, and insulin carries `RAS pathway related proteins`. The derived `dim_protein.family_group` (atlas map color) therefore maps **only trustworthy taxonomic tokens** via the `family_group_map` seed and **deliberately drops** the loose pathway/detection/marker/disease tokens, taking the lowest-`priority` match per protein (specific families beat the broad `Enzymes`/`Transporters`, which beat the localization fallbacks); proteins with no mapped token fall to `'Unclassified'`.

---

## Source 4 — Open Targets

### What it is

Open Targets is a UK-based consortium (EMBL-EBI, Sanger, GSK, Sanofi, Pfizer, Bristol Myers Squibb) that has built **the canonical aggregated platform for drug discovery**. It already does the dirty work of merging gene–disease associations from DisGeNET, ClinVar, GWAS Catalog, OMIM, ChEMBL, and a dozen others into one harmonized dataset. **This is the single biggest leverage point in this manifest** — one source replaces five.

### Why we need it

Two slots on the story card:

- **"When broken"** — disease associations (e.g., insulin → type 1 diabetes, type 2 diabetes, insulinoma)
- **"Drugs that work with it"** — drug-target relationships, fully reconciled with disease evidence. **A drug attaches to the protein it acts *on* (the molecular target), not to a ligand.** So insulin the gene (INS, `P01308`) has *no drugs of its own* — the insulin analogs (Glargine, Degludec, Lispro, …) map to the insulin **receptor** INSR (`P06213`). The story card reaches them by linking ligand → receptor rather than synthesizing a drug list for the ligand (see `ARCHITECTURE.md`, "Ligand → receptor → drug navigation").

It also gives you a single composite confidence score per gene-disease pair that you can sort by.

### How to get it

**URL**: [https://platform.opentargets.org/downloads](https://platform.opentargets.org/downloads)

Open Targets releases quarterly with semantic versioning like `24.09` (year.month). Get the latest. Files are **Parquet**, which is data-engineering paradise: typed, compressed, columnar, splittable, readable by DuckDB and Spark and pandas alike.

**Datasets pulled** (latest `v26.03` plus `25.03` & `25.09` history snapshots):

| Dataset (v26.03 path) | Contents | Bronze Table |
|---|---|---|
| `output/target/` | Target metadata, `proteinIds`, `tractability`, `safetyLiabilities` (`78,691` rows) | `bronze.ot_targets` |
| `output/disease/disease.parquet` | EFO disease ontology, `parents`, `therapeuticAreas`, `ontology` (`47,030` rows) | `bronze.ot_diseases` |
| `output/association_overall_direct/` | Gene-disease overall association scores | `bronze.ot_associations` |
| `output/association_by_datasource_direct/` | Evidence split across genetic, somatic, known drug, literature, RNA (`4,732,211` rows) | `bronze.ot_associations_datasource` |
| `output/clinical_target/clinical_target.parquet` | Drug-target-disease triples (replaces pre-26.03 `known_drug/`) | `bronze.ot_drugs` |
| `output/drug_molecule/` | Drug display names (`prefName`) and drug modality | `bronze.ot_drug_molecules` |
| `output/drug_mechanism_of_action/` | Target drug mechanism of action and `actionType` (`6,505` rows) | `bronze.ot_drug_moa` |
| `25.03`, `25.09`, `26.03` history partitions | Normalized historical `overall_score` (`1,707,638` rows) & `max_phase` (`34,713` rows) for `dbt snapshots` | `bronze.ot_associations_history`, `bronze.ot_drug_phase_history` |

> **v26.03 layout change**: prior versions used `output/etl/parquet/{dataset}/`. From v26.03 the path is `output/{dataset}/` directly. `disease` and `clinical_target` are now single Parquet files rather than partitioned directories.

### What we pull

From `targets/`:

| Column | Example | Used for |
|---|---|---|
| `id` | `ENSG00000254647` | Ensembl gene ID, primary key in OT |
| `approvedSymbol` | `INS` | HGNC symbol |
| `approvedName` | `insulin` | |
| `proteinIds[type=uniprot_swissprot].id` | `P01308` | **Join key back to UniProt** |

From `association_overall_direct/` (v26.03 name; was `associationByOverallDirect/`):

| Column | Example | Used for |
|---|---|---|
| `targetId` | `ENSG00000254647` | Gene |
| `diseaseId` | `EFO_0001359` | Disease (EFO ontology) |
| `associationScore` | `0.87` | Composite confidence, 0–1 (was `score` before v26.03) |

From `disease/disease.parquet` (v26.03; was partitioned `diseases/`):

| Column | Example | Used for |
|---|---|---|
| `id` | `EFO_0001359` | Primary key |
| `name` | `type 1 diabetes mellitus` | Display name |

> **v26.03**: `therapeuticAreas` was removed from this table. Therapeutic area hierarchy is now derivable from the `parents` column, which the dbt staging layer resolves.

From `clinical_target/clinical_target.parquet` (v26.03; replaces removed `knownDrugsAggregated/`):

| Column | Example | Used for |
|---|---|---|
| `drugId` | `CHEMBL1201631` | ChEMBL drug ID |
| `targetId` | `ENSG00000254647` | Target gene |
| `diseases` | `["EFO_0001359"]` | List of disease indications |
| `maxClinicalStage` | `4` | Highest trial phase (4 = approved) |

> **v26.03**: `knownDrugsAggregated` was removed. `clinical_target` carries the drug-target-disease triples. Drug display name (`prefName`) and mechanism of action are in separate `drug_molecule/` and `drug_mechanism_of_action/` datasets and are joined in the dbt Silver layer.

### How it joins

Open Targets uses **Ensembl gene ID** (`ENSG…`) as its target key. So:

```
Open Targets row:    ENSG00000254647  ←  disease  ←  drug
                            │
   resolved via OT's  proteinIds[type=uniprot_swissprot].id  
                            │
                            ▼
                       P01308 (INS)  ←  joins to dim_protein
```

For every target row, OT *already includes* a `proteinIds` list. You don't need to call UniProt's id-mapping service — the OT file itself contains the UniProt accession. This is the cleanest cross-reference in the whole manifest.

**Grain in `fact_protein_disease`**: ~70 UniProt accessions are the canonical target of *multiple* distinct Ensembl gene IDs (the same paralog-family effect as STRING — histones, HLA, …). Each paralog copy carries its own OT association score for the same disease, so a naive join fans out into duplicate `(protein, disease)` rows. The mart aggregates via `MAX(overall_score) GROUP BY uniprot_accession, efo_id` — the strongest evidence across paralogs for this protein identity — producing **one row per `(protein, disease)` pair**.

**Score floor in `fact_protein_disease` (`overall_score >= 0.1`)**: the OT `associationScore` is a *weight-of-evidence* measure in `[0, 1]` — **not a probability and not an effect size**. Its raw distribution across human pairs is brutally right-skewed (median ~0.02, mean ~0.06) because OT surfaces every faint signal: a single text-mining co-mention or one underpowered GWAS hit produces a low-but-nonzero score. A single evidence channel tops out around ~0.5; clearing that needs *multiple independent channels agreeing*, so ~0.1 cleanly separates "at least one real signal" from pure noise. Keeping the full tail makes the table **4.3M rows of mostly noise** — a naive `COUNT` reports e.g. EGFR as "associated with ~2,600 diseases", and 54% of proteins have an association yet not one reaching 0.5. The mart therefore applies `HAVING MAX(overall_score) >= 0.1`, which keeps **697,330 of 4,346,458 rows (16%)** while only **992 of 19,215 proteins (5%) lose all associations** — 95% retain at least one real link. This is a deliberate, **lossy** quality filter (a future score `< 0.1` cannot be recovered without a rebuild), justified because nothing below 0.1 is ever actionable: the story card ranks by `overall_score DESC` and shows only the top few per protein. The floor is enforced as a contract by the singular test `assert_fact_protein_disease_overall_score_range` (now `[0.1, 1]`, not `[0, 1]`).

**`disease_ids` is a `STRUCT(diseaseFromSource, diseaseId)` list, not a plain ID list**: `clinical_target.diseases` must be unnested and reduced to `.diseaseId` (the EFO/MONDO/… ID that joins `dim_disease.efo_id`). `diseaseFromSource` is the free-text label and is dropped in `fact_drug_target_disease`.

### License, cadence, volume

- **License**: **CC0** — public domain, no attribution required. The most permissive license possible. This is one of the reasons Open Targets is so dominant in biotech data engineering.
- **Refresh cadence**: Quarterly major releases. **Refresh quarterly** to stay current; the project's data freshness story is "as fresh as Open Targets."
- **Volume**: Filtered for our 5 fields, ~150 MB Parquet, ~30 MB after filtering to human + relevant evidence.

### Gotchas

- **Multiple ENSG per UniProt accession is rare but possible** (gene duplications, pseudogenes). Use the canonical one OT marks as `isApproved=true`.
- **EFO disease IDs are hierarchical.** `EFO_0001359` (type 1 diabetes) has parents like `EFO_0000400` (diabetes mellitus). For display, use the most specific term; for filtering, you may want to walk the parent chain.
- **The `association_overall_direct` vs `association_by_datasource_direct` distinction**: `overall` aggregates across all evidence sources, `datasource` keeps each source separate. For the story card, `overall` is what you want.
- **`ot_targets_raw` contains all species** (78,691 rows), not just human. The dbt staging layer filters to human proteins by joining on `uniprot_accession` from the UniProt Bronze asset.
- **`ot_associations_raw` is large** (4.5M rows, all species/disease combinations). After filtering to the ~20k human proteins, the working set is ~4.3M (protein, disease) pairs — but most are trace-level noise. `fact_protein_disease` then applies an `overall_score >= 0.1` floor that drops ~84% of those rows (down to ~697k); see the **score floor** note under "How it joins" above for the full rationale.
- **Drug names are not in `clinical_target`**. Join `ot_drugs_raw` with `drug_molecule/` on `drugId` in the Silver layer to get display names.

---

## Source 5 — ChEMBL (v37, Active)

### What it is

ChEMBL is EMBL-EBI's database of bioactive molecules with drug-like properties. Where Open Targets links drugs to targets and clinical phases, ChEMBL provides quantitative binding/inhibition potency (`pchembl_value`, `IC50`, `Ki`, `EC50`, `Kd`) and target identifiers.

### Why we need it

1. Populates `dim_protein.chembl_target_id` across human single-protein targets (**6,244** proteins matched).
2. Populates `fact_bioactivity` (**2,027,554** aggregated `(chembl_id, uniprot_accession, standard_type)` rows across **4,717** human proteins) with `median_pchembl`, `assay_count`, and `min_ic50_nm`.

### How we ingest it

Two Dagster assets in `pipelines/atlas/assets/ingest/chembl.py`:

- `chembl_targets_raw` downloads `https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/chembl_uniprot_mapping.txt`, prioritizes `SINGLE PROTEIN` targets over protein complexes, and deduplicates per `uniprot_accession` (**12,371** rows).
- `chembl_bioactivity_raw` streams `chembl_37_sqlite.tar.gz` (`30.48 GB` uncompressed `chembl_37.db`) to temporary local disk, filters via DuckDB hash joins (`ATTACH ... (TYPE SQLITE, READ_ONLY)`) in ~5.6 s (`organism = 'Homo sapiens'`, `target_type = 'SINGLE PROTEIN'`, `pchembl_value IS NOT NULL`, `cs.accession IS NOT NULL`), deletes the temp DB immediately, and writes **2,597,207** Bronze rows to Iceberg.

### What we pull

| Column | Example | Used for |
|---|---|---|
| `chembl_id` (`molecule_dictionary`) | `CHEMBL941` | Drug/compound ChEMBL ID |
| `uniprot_accession` (`component_sequences.accession`) | `P00519` | **Direct join key to `dim_protein`** |
| `chembl_target_id` (`target_dictionary.chembl_id`) | `CHEMBL1862` | Populates `dim_protein.chembl_target_id` |
| `standard_type` | `IC50` | Assay readout type |
| `standard_value` | `2.0` | Raw potency magnitude |
| `standard_units` | `nM` | Measurement units |
| `pchembl_value` | `8.7` | Standardized `-log10(molar)` activity |

### How it joins

```
ChEMBL target:    CHEMBL1862 (ABL1 kinase)
                       │
   via component_sequences.accession
                       │
                       ▼
                  P00519 (ABL1)  ←  joins to dim_protein
```

### License, cadence, volume

- **License**: CC-BY-SA 3.0.
- **Refresh cadence**: Refresh alongside major ChEMBL releases (currently `v37`).
- **Volume**: Filtered human single-protein slice compresses cleanly inside the ~130.5 MB Bronze Iceberg footprint.

### Gotchas

- **Many measurement types and units**: `pchembl_value IS NOT NULL` filters out non-standardizable readouts.
- **Multiple assays per drug-target-type**: `fact_bioactivity` aggregates via `MEDIAN(pchembl_value)`, `COUNT(*)`, and `MIN(CASE WHEN standard_units = 'nM' THEN standard_value END)`.
- **Avoid unhinted SQLite nested loops**: querying the 30.48 GB SQLite file in Python `sqlite3` triggers nested-loop scans on `target_dictionary` × `component_sequences`; DuckDB's `sqlite` extension executes the 6-way join in ~5.6 s locally.

---

## Source 6 — gnomAD v4.1 (Active)

- **URL**: `https://gnomad.broadinstitute.org/` (`gnomad.v4.1.constraint_metrics.tsv`).
- **What we pull** (`gnomad_constraint_raw`): filters rows with `ENSG*` IDs (dropping RefSeq duplicates), sorts by `is_mane_select DESC, is_canonical DESC`, and keeps 1 row per `ensembl_gene_id` (**18,628** Bronze rows): `loeuf_score` (`lof.oe_ci.upper`), `pli_score` (`lof.pLI`), `mis_z_score` (`mis.z_score`).
- **How it joins**: joins via `stg_uniprot.ensembl_gene_id` onto `dim_protein` (`17,608` reviewed human proteins populated with `loeuf_score` / `pli_score`).
- **License / cadence**: ODbL / CC-BY 4.0; static per gnomAD major release (`v4.1`).

---

## Source 7 — Reactome (Active)

- **URL**: `https://reactome.org/download/current/UniProt2Reactome_All_Levels.txt`.
- **What we pull** (`reactome_pathways_raw`): filters `Homo sapiens` rows and deduplicates `(uniprot_accession, reactome_id)` (**144,589** Bronze rows): `uniprot_accession`, `reactome_id`, `pathway_name`, `evidence_code`.
- **How it joins**: direct on `uniprot_accession` into `fact_pathway_membership` (**136,563** rows across **11,376** proteins; highest-ranked pathway surfaced on `mart_atlas_points.top_pathway_name`).
- **License / cadence**: CC0; updated periodically per Reactome quarterly release.

---

## A worked example — INS (insulin) through all five sources

To make this concrete, here's what flows in for insulin specifically. This is the trace a reviewer can follow when reading your code.

| Field on the insulin story card | Source | Exact column/path | Value |
|---|---|---|---|
| Name | UniProt | `proteinDescription.recommendedName.fullName.value` | `Insulin` |
| Accession | UniProt | `primaryAccession` | `P01308` |
| Gene | UniProt | `genes[0].geneName.value` | `INS` |
| Length | UniProt | `sequence.length` | `110` |
| Sequence (for ESM-2) | UniProt | `sequence.value` | `MALWMRLLPLLALLALWGPDPAAAFV…` |
| Family pill | UniProt | `dbReferences[type=Pfam].id` | `PF00049 (Ins)` |
| Tagline | hand-written (top 100) / Claude Haiku (rest) | `dim_protein_editorial` seed / `stg_llm_rewrites` | "Insulin — the hormone that tells your body what to do with sugar; first protein ever sequenced" |
| Function (friendly) | hand-written (top 100) / Claude Haiku (rest) | `dim_protein_editorial` seed / `stg_llm_rewrites` | "Insulin is the hormone your pancreas releases after meals…" |
| Made in | HPA | `proteinatlas.tsv` → `Tissue expression` | `Tissue enhanced (pancreas)` |
| Subcellular | HPA | `proteinatlas.tsv` → `Subcellular location` | `Vesicles, Golgi apparatus` |
| Top partner 1 | STRING | `protein.links` filtered to `combined_score ≥ 700`, top by score | `INSR (0.99)` |
| Top partner 2 | STRING | same | `IGF1 (0.96)` |
| Top partner 3 | STRING | same | `SLC2A4 (0.94)` |
| When broken — Type 1 diabetes | Open Targets | `associationByOverall` filtered to `INS` | `EFO_0001359, score 0.92` |
| When broken — Type 2 diabetes | Open Targets | same | `EFO_0001360, score 0.88` |
| Drugs (none directly on INS) | Open Targets | `clinical_target` keys each drug to its *target gene* — insulin's analogs target the **receptor** INSR, not INS | INS: **0 drugs**; INSR (`P06213`): **16 approved** (Glargine, Degludec, …) — reached via the ligand → receptor link |
| Drug bioactivity (v2) | ChEMBL | `activity` endpoint, `target=CHEMBL1850`, `pchembl_value ≥ 6` | IC50 / Ki rows |

Every value on the card has a traceable provenance. That's the test of a working manifest.

---

## Source 8 — ClinVar (GRCh38 Missense, Active)

- **URL**: `https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz` joined deterministically via `HUMAN_9606_idmapping.dat.gz` (`RefSeq_NT` → `GeneID` → `HGNC`, never gene symbol).
- **What we pull** (`clinvar_variants_raw`): `218,678` GRCh38 missense SNVs (`pathogenic=72,271`, `benign=146,407`). `stg_clinvar` validates exact canonical residue parity (`SUBSTRING(sequence, protein_pos, 1) = ref_aa`) and drops conflicting labels at the same amino acid change, leaving `201,916` verified variants across `15,002` proteins.
- **ML scoring**: `clinvar_esm2_scores` scores a `28,000`-variant stratified cohort on Modal (`EsmForMaskedLM`, centered 1022-aa windowing) with global **ROC-AUC = `0.9101`** and **PR-AUC = `0.9343`**.

---

## What's deliberately not in the manifest (or deferred)

- **DisGeNET** — superseded by Open Targets, which already includes DisGeNET evidence with a CC0 license.
- **OMIM** — commercially licensed; Open Targets aggregates the freely redistributable subset.
- **KEGG pathways** — commercially restricted for bulk automation; **Reactome** provides CC0 pathway coverage instead.
- **AlphaFold DB** — 0 MB stored in the warehouse; planned for client-side `.cif` fetch in Phase 4.
- **PubMed abstracts** — out of scope (story-card narratives are curated or Claude Haiku 5.5 rewrites of UniProt `FUNCTION`).
- **GTEx** — bulk tissue RNA coverage is handled more cleanly via HPA `rna_tissue_consensus.tsv`.

---

## Gold warehouse schema (`models/marts/`)

All 18 Gold tables enforce `contract: enforced: true` in `models/marts/_schema.yml`, alongside two SCD Type 2 snapshot tables in `snapshots.*`:

- **Dimensions**:
  - `dim_protein` (`20,429` rows): anchor table (`uniprot_accession`, `gene_symbol`, `protein_name`, `sequence_length`, `sequence`, `pfam_id`, `function_raw`, `function_friendly`, `tagline`, `is_curated`, `ensembl_gene_id`, `string_protein_id`, `chembl_target_id`, `loeuf_score`, `pli_score`, `mis_z_score`, `is_druggable_sm`, `is_druggable_ab`, `has_safety_liability`, `tissue_specificity_tau`, `top_tissue`, `tissue_specificity`, `tissue_distribution`, `protein_class`, `subcellular_location`, `family_group`, `updated_at`).
  - `dim_disease` (`47,030` rows): `efo_id`, `disease_name`, `therapeutic_area`, `ontology_depth` (recursive CTE over `parents`).
  - `dim_drug` (`4,704` rows): `chembl_id`, `drug_name`, `max_phase`, `modality`.
- **Facts**:
  - `fact_protein_tissue` (`981,037` rows): `(uniprot_accession, tissue_name, ntpm, tissue_rank)`.
  - `fact_interaction` (`226,495` rows): `(uniprot_a, uniprot_b, combined_score)` unordered pairs with `combined_score >= 700`.
  - `fact_protein_disease` (`697,330` rows): `(uniprot_accession, efo_id, overall_score)` filtered to `overall_score >= 0.1`.
  - `fact_protein_disease_evidence` (`4,346,458` rows): `(uniprot_accession, efo_id, genetic_score, somatic_score, known_drug_score, literature_score, rna_score)`.
  - `fact_protein_aa_composition` (`408,580` rows): `(uniprot_accession, amino_acid_code, count, pct_of_sequence)`.
  - `fact_drug_target_disease` (`119,762` rows): `(chembl_id, uniprot_accession, efo_id, mechanism_of_action, action_type)`.
  - `fact_bioactivity` (`2,027,554` rows): `(chembl_id, uniprot_accession, standard_type, median_pchembl, assay_count, min_ic50_nm)`.
  - `fact_pathway_membership` (`136,563` rows): `(uniprot_accession, reactome_id, pathway_name, evidence_code)`.
  - `fact_variant` (`201,916` rows): `(uniprot_accession, protein_pos, ref_aa, alt_aa)` ClinVar GRCh38 missense labels + ESM-2 masked-marginal `esm2_llr` (`28,000` scored).
- **Pre-joined Serving Marts**:
  - `mart_target_prioritization` (`697,330` rows): protein-disease evidence channels + druggability/safety/constraint/tissue flags + uncapped KPIs (`total_partners`, `total_diseases`, `total_drugs_phase3plus`, `max_drug_phase`, `nearest_drugged_neighbor_sim`).
  - `mart_atlas_points` (`20,428` rows): 2D UMAP coordinates + target flags + `top_pathway_name`.
  - `mart_variant_benchmark` (`142` rows) & `mart_variant_benchmark_curves` (`202` rows): ESM-2 ClinVar global/2-star/per-gene ROC-AUC & PR-AUC metrics plus binned curve coordinates.
  - `mart_druggability_transfer` (`15,923` rows): undrugged disease targets sharing `>= 0.85` ESM-2 similarity with Phase 3+ drugged neighbors.
  - `mart_llm_eval_summary` (`200` rows): stratified `claude-haiku-5-5` rewrite faithfulness & accessibility audit (`faithful=0.930`, `accessible=0.855`, `deterministic=0.980`).
- **ML Tables (`ml.*`) & Seeds (`seed_*`)**:
  - `ml.fact_embedding` (`20,431` rows; `embedding[1280]` stripped from `r2://atlas-serving/v2/fact_embedding.parquet`), `ml.fact_protein_neighbor` (`408,620` rows), `ml.fact_variant_esm2_score` (`28,000` rows), `seed_amino_acids` (`20` rows), `dim_protein_editorial` (`100` rows), `family_group_map`.
- **SCD Type 2 Snapshots (`snapshots.*`)**:
  - `snap_drug_target_phase`, `snap_disease_evidence` (stepped sequentially across `25.03` → `25.09` → `26.03`).

---

## Refresh strategy

| Source | Cadence | Strategy |
|---|---|---|
| UniProt | Quarterly | Full Iceberg snapshot reload (`uniprot_human_reviewed_raw`) + `bronze/uniprot` sync |
| STRING | Major release (~2 yr) | Full reload (`string_interactions_raw`) + `bronze/string` sync |
| Human Protein Atlas | Annual | Full reload (`hpa_proteome_raw`, `hpa_tissue_consensus_raw`) + `bronze/hpa*` sync |
| Open Targets | Quarterly | Full reload of active 26.03+ datasets + sequential `dbt snapshot` steps for history |
| ChEMBL | Semi-annual / annual | Full local DuckDB-filtered extract (`chembl_targets_raw`, `chembl_bioactivity_raw`) |
| gnomAD / Reactome | Per upstream release | Full reload (`gnomad_constraint_raw`, `reactome_pathways_raw`) + sync |
| ClinVar | Monthly / quarterly | Full reload (`clinvar_variants_raw`) + `bronze/clinvar` sync + `clinvar_esm2_scores` |
| Embeddings (ESM-2) | On protein add / model bump | Modal batch run (`protein_embeddings`) + `protein_neighbors` recompute |

### Refresh checklist

1. Bump the relevant version var in `models/dbt_project.yml` (`uniprot_version`, `string_version`, `hpa_version`, `ot_version`, `gnomad_version`, `chembl_version`). `upstream_release_sensor` also checks UniProt and Open Targets FTP headers.
2. Materialize the updated Bronze ingest asset(s), their `bronze/<table_name>` sync assets, and `atlas_dbt_assets` + `export_serving_marts` via Dagster:
   `uv run dagster asset materialize --select <assets> -m atlas.definitions`
3. When adding a new historical Open Targets release, step `dbt snapshot --project-dir models --profiles-dir models --target dev --vars '{"ot_snapshot_release": "<YY.MM>"}'` in chronological order before rebuilding marts.
4. Ensure `--target dev` runs (not just `--target ci`), because `tag:real_data` assertions validate production cardinality and zero-stub invariants, and verify `export_serving_marts` lands updated Parquet bundles at `r2://atlas-serving/v2/`.

---

## License summary

Sources: UniProt (CC-BY 4.0) · STRING-DB (CC-BY 4.0) · Human Protein Atlas (CC-BY-SA 3.0) · Open Targets (CC0) · ChEMBL (CC-BY-SA 3.0) · gnomAD (ODbL / CC-BY 4.0) · Reactome (CC0) · ClinVar (Public domain).

---

## Working notes

- Bronze canonical snapshots live in Apache Iceberg on Cloudflare R2 Data Catalog (`atlas-bronze-iceberg`), replicated into MotherDuck `bronze.*` via `bronze_sync` using local DuckDB `1.5.2`.
- MotherDuck executes dbt transformations, SCD Type 2 snapshots, and `real_data` quality checks; public UI serving reads sorted ZSTD Parquet snapshots exported to `r2://atlas-serving/v2/`.
- Every cross-database join uses `uniprot_accession`. Never join across sources on gene symbol.
