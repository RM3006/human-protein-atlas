---
name: sync-docs
description: >-
  Audits recent git changes and architectural decisions against project
  documentation, then updates only the affected markdown files (ARCHITECTURE.md,
  README.md, docs/protein_atlas_data_source_manifest.md, SETUP.md, AGENTS.md).
  Use only at phase milestones, shipped features, or major architectural
  decisions — do not trigger for minor tasks or routine commits.
---

# Sync Project Documentation

Synchronize project markdown files with actual repository state after a phase milestone or major architectural decision.

## 1. Gather Ground Truth

Before editing any markdown file, inspect the actual changes rather than relying on conversation memory:

1. Run `git log -n 15 --oneline` and `git diff` (or `git log --stat <last-doc-commit>..HEAD`) to list every code, schema, dependency, and infra change.
2. Check `pyproject.toml`, `.env.example`, and `docs/v2_revamp_plan.md` if dependencies, secrets, or phase status changed.

## 2. Route Changes by File Ownership

Update **only** the files whose owned scope actually changed. Leave untouched files alone.

| File | Owned Scope |
|---|---|
| `ARCHITECTURE.md` | System topology changes, new or reversed ADRs (`Used / Considered / Why` format), updated technical constraints and boundaries. |
| `README.md` | User-visible features, live tech stack table, Mermaid architecture diagram, data sources table, Status section. |
| `docs/protein_atlas_data_source_manifest.md` | New or modified data sources, schemas, columns, join keys, and refresh cadence. |
| `SETUP.md` | New accounts, API token scopes, `.env.local` keys, or local tool prerequisites. |
| `AGENTS.md` | New hard invariants or non-obvious technical gotchas only. Keep under ~80 lines. |

## 3. Guardrails

- **Shipped facts only**: Never document planned or unimplemented v2 features as already live in `README.md`.
- **No invented metrics**: Every row count, package version, latency, or storage number must come from code, `pyproject.toml`, or verified command output.
- **No cross-file duplication**: Do not mirror full file trees across multiple docs or copy ADR prose into `AGENTS.md`.
- **No marker boilerplate**: Do not add `<!-- MAINTAINED -->` HTML comments.

## 4. Verify and Summarize

1. Verify all relative markdown links across `*.md` and `docs/*.md` point to existing files (no dead references to deleted docs).
2. Report concisely which files were updated (with a one-line reason each) and which files were intentionally skipped.
