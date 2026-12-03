---
name: bio-review
description: >-
  Runs an on-demand life science, bioengineering, and translational medicine
  audit of project plans, data pipelines, dbt models, ML benchmarks, scoring
  formulas, or UI pages using the specialized bio-reviewer subagent. Use when
  the user asks for a scientific review, medical sanity check, drug-discovery
  critique, or domain audit of how biological/medical data is processed.
---

# Bio-Review — On-Demand Scientific & Medical Audit

Run a focused, critical review of biological data processing, scoring logic, ML evaluations, or UI framing using the `bio-reviewer` subagent.

## Steps

1. **Define the exact scope**:
   - Identify the specific files, dbt models, ingest assets, ML scripts, UI pages, or design docs to audit.
   - If the user's request is broad (e.g., "review the whole project"), ask one brief question to narrow to 1–2 high-impact areas (e.g., target priority scoring, ChEMBL/Open Targets modeling, ESM-2 ML benchmarks, or Streamlit scientific UX), OR default to the most recently modified files (`git status` / `git diff`).
2. **Delegate to `bio-reviewer`**:
   - Call `invoke_subagent` with `TypeName: "bio-reviewer"` and `Role: "Life Science Auditor"`.
   - Include in the prompt:
     - Exact file paths or git diff scope to inspect.
     - Any specific questions or hypotheses the user wants stress-tested.
     - Explicit reminder to read `.agents/plugins/life-science-advisor/skills/bio-review/references/domain-audit-rubric.md` and `AGENTS.md` constraints.
     - Whether live ground-truth spot-checks via installed life-science plugin skills (`opentargets-database`, `chembl-database`, `uniprot-database`, `clinvar-database`, `gnomad-database`, `human-protein-atlas-database`, `pubmed-database`, etc.) should be run against sentinel proteins.
3. **Relay findings without softening**:
   - Present the subagent's verdict and prioritized findings (`P0`, `P1`, `P2`, `Missing Signal`) directly to the user with clickable file links.
   - Do not auto-edit code during a review unless the user explicitly asks you to implement specific fixes after seeing the report.
