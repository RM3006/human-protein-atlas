# Life Science & Bioengineering Audit Rubric (Human Protein Atlas)

Project-specific domain pitfalls to verify when auditing pipelines, dbt models, ML benchmarks, scoring formulas, and UI views.

---

## 1. Identifiers, Proteoforms, and Biological Grain

- **Canonical vs. Isoform / Cleaved Chains**: UniProt canonical sequences (`P01308`) represent unprocessed precursors (including signal peptides and propeptides). Flag biophysical calculations (MW, pI, hydropathy) or variant coordinates if they ignore signal-peptide cleavage or splice isoforms without disclosure.
- **Multi-Subunit Complexes**: Many approved drugs bind heteromeric complexes (ion channels, GABA-A receptors, integrins, proteasome, CDK/cyclin), not monomeric proteins. Restricting ChEMBL to `SINGLE PROTEIN` targets is acceptable only if explicitly documented as a scope boundary in the UI and manifest.
- **Secondary Accessions & Paralog Fan-Out**: Check that retired/secondary UniProt accessions are resolved or tracked, and that multi-gene paralog mappings (e.g., histones, HLA) do not silently inflate row counts, drug counts, or PPI degrees.
- **Never Join on Gene Symbol**: Verify strict adherence to `uniprot_accession` (or curated Ensembl/HGNC bridges mapped back to UniProt) because gene symbols mutate, alias, and collide.

---

## 2. Target Validation & Translational Genetics (Open Targets)

- **Causality vs. Correlation**: Genetic association (GWAS, rare Mendelian variants) and somatic driver mutations provide causal evidence; literature text-mining suffers severe streetlight bias toward famous genes (`TP53`, `EGFR`, `TNF`); RNA differential expression is frequently a downstream consequence of disease. Flag any flat score that blends these without transparent weighting or separation.
- **Directionality (GoF vs. LoF)**: Disease association alone does not tell a medicinal chemist whether to inhibit or activate the target. Flag any "undrugged opportunity" ranking that recommends inhibiting a loss-of-function tumor suppressor or haploinsufficient disease gene (`TP53`, `PTEN`, `BRCA1`) without noting directionality or modality (e.g., synthetic lethality, gene therapy, protein stabilization).
- **Direct vs. Indirect Disease Associations**: Open Targets separates direct evidence from ontology-propagated indirect evidence across EFO ancestors. Check that aggregations do not double-count evidence across parent/child disease terms.
- **Clinical Phase Nuance**: `max_phase = 4` includes dirty polypharmacological drugs (e.g., broad multi-kinase inhibitors) and withdrawn therapies. Flag drug counts that fail to separate approved vs. investigational vs. withdrawn, or small molecules vs. biologics/oligonucleotides.
- **Modality vs. Localization Mismatch**: Standard monoclonal antibodies (`is_druggable_ab`) generally require extracellular, secreted, or plasma-membrane targets; small molecules (`is_druggable_sm`) require a structured binding pocket. Flag UI claims implying antibody tractability for intracellular/nuclear targets or small-molecule tractability for flat, disordered transcription factors.

---

## 3. Pharmacology & Bioactivity (ChEMBL)

- **Incompatible Assay Endpoints**: Never pool or average `pchembl_value` across `IC50`, `Ki`, `Kd`, `EC50`, or across biochemical binding assays vs. cellular functional assays. `IC50` is assay/substrate-dependent (Cheng-Prusoff), while `Ki`/`Kd` reflect equilibrium affinity; `EC50` reflects functional agonism/antagonism.
- **Censored Values & Validity Filters**: Check that ChEMBL ingestion filters to:
  - `standard_relation = '='` (never treat `> 10000 nM` inactive bounds as exact potency),
  - high target mapping confidence (`assays.confidence_score >= 8` or `9` for direct single-protein binding),
  - `data_validity_comment IS NULL` and `potential_duplicate = 0`,
  - `pchembl_value IS NOT NULL` paired with explicit `standard_type` stratification.
- **Potency Alone Is Not Druggability**: Sub-nanomolar potency means little without selectivity (off-target paralogs/kinome), cell permeability, or chemical series diversity. Flag metrics that equate `MIN(ic50_nm)` with target quality without showing assay count or compound count.

---

## 4. Tissue Expression & Target Safety (HPA & gnomAD)

- **mRNA Is Not Protein**: HPA `rna_tissue_consensus` (`nTPM`) measures bulk mRNA, which correlates imperfectly with protein abundance, surface receptor density, and cell-type specificity within heterogeneous organs.
- **Tissue Specificity (Tau) Safety Blind Spot**: High Tau (expression restricted to one organ) reduces broad systemic toxicity **only if** that single organ is dispensable or non-vital. High Tau restricted to heart, brain, liver, kidney, or bone marrow is a major toxicity flag, not a safety win.
- **Secreted & Plasma Proteins**: Proteins synthesized in liver or pancreas (e.g., insulin, clotting factors, PCSK9) act systemically — tissue of synthesis is not site of action.
- **gnomAD Constraint (`LOEUF`, `pLI`, `mis_z`) Nuance**:
  - Low `LOEUF` (`< 0.35` / `< 0.6` depending on v4 release thresholds) reflects evolutionary/developmental intolerance to heterozygous loss-of-function. It is a **safety risk signal**, not a binary veto (many valid oncology, acute-care, or CNS/non-CNS compartmentalized targets have low LOEUF).
  - High `LOEUF` does **not** prove safety (paralog compensation, late-onset organ toxicity, or acute physiological liabilities such as hERG/`KCNH2` cardiac arrhythmia).

---

## 5. Structural Biology & AlphaFold DB

- **pLDDT Is Confidence, Not Druggability**: Low pLDDT (`< 50`) typically marks intrinsically disordered regions (IDRs), not necessarily model failure. High pLDDT (`> 90`) does **not** imply a druggable pocket (rigid helices and buried cores have high pLDDT and zero pocket).
- **Apo Static Structure Limitations**: AlphaFold DB provides single-chain, ligand-free (apo) static conformations lacking cofactors, catalytic metals, post-translational modifications, membrane context, and induced-fit or cryptic pockets.
- **Hydropathy / Sequence Tracks**: Kyte-Doolittle hydropathy is a 1982 transmembrane-helix heuristic. Acceptable as an educational biophysical reference track, but flag as `P2` fluff if presented as a druggability or binding-site predictor.

---

## 6. Protein Language Models (ESM-2) & Variant Benchmarks (ClinVar)

- **ESM-2 Cosine Similarity Is Not Pocket Druggability Transfer**: Mean-pooled ESM-2 embeddings reflect global sequence/fold homology, not active-site chemistry or pocket geometry. Paralogs with `>= 0.85` cosine similarity frequently diverge at key binding residues (or include catalytically inactive pseudokinases/pseudoenzymes). Must be framed strictly as **homology-based hypothesis generation**, never proven druggability or ligand transfer.
- **ClinVar Ground-Truth Hygiene**:
  - Filter by review status (ClinVar gold stars `>= 1`; exclude 0-star single-submitter entries without assertion criteria, conflicting interpretations, and VUS from benchmark truth sets).
  - Check HGVS/RefSeq-to-UniProt residue coordinate alignment (verify `ref_aa` matches canonical UniProt sequence at `protein_pos`; drop mismatches loudly).
- **Benchmark Confounders**:
  - ClinVar is heavily skewed toward a few famous genes (`BRCA1`, `BRCA2`, `TP53`, `LDLR`). Report **both** global AUROC/PR-AUC and **per-gene (macro-averaged) AUROC/PR-AUC** to prevent a model from gaming the benchmark via gene-level base rates.
  - ESM-2 masked-marginal scores measure evolutionary structural/functional constraint, which detects **loss-of-function** pathogenicity far better than **gain-of-function** or somatic activating mutations.
  - **Sequence Length Windowing**: ESM-2 has a 1022-residue context limit. Flag naive N-terminal truncation on long disease proteins (`TTN`, `BRCA2`, `LRRK2`, `APC`) — require centered sliding windows around the mutated residue.

---

## 7. Protein-Protein Interaction Networks (STRING-DB)

- **Functional Association vs. Physical Binding**: `protein.links` (`combined_score`) mixes experimental binding with co-expression, genomic neighborhood, database pathways, and literature text-mining. Never label `combined_score >= 700` edges as "direct physical binding partners" unless sourced from `protein.physical.links` or filtered on experimental/physical channels.
- **Hub & Ascertainment Bias**: Highly studied hubs (`UBC`, `TP53`, `EGFR`, `HSP90AA1`) dominate raw degree counts. Never transfer drug/ligand annotations across undirected PPI edges (hard invariant in `AGENTS.md`).

---

## 8. LLM Rewrites & Clinical Boundary

- **Zero Hallucinated Pharmacology**: LLM function rewrites must never invent disease links, drug mechanisms, tissue sites, or clinical statuses absent from `stg_uniprot` source text.
- **Non-Clinical Boundary**: Flag any wording that looks like medical advice, clinical diagnosis, or patient-level ACMG/AMP variant interpretation. This workbench is strictly a preclinical target research tool.
- **Composite Score Discipline**: Any weighted "Target Priority Score" must expose its component sub-scores transparently, handle `NULL`s without silently penalizing unstudied biology as "bad" (missing data != negative evidence), and avoid false precision (e.g., claiming 4 decimal places on an unvalidated heuristic).
