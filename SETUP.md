# SETUP.md — Environment and Account Setup

Prerequisites, accounts, and environment variables required to run the Protein Atlas pipelines and warehouse locally. Most services fit inside free tiers; one-time batch runs (Anthropic Haiku rewrites and Modal ESM-2 GPU embeddings) are the only paid usage (covered by Modal free credits and an Anthropic spend cap).

Copy `.env.example` to a gitignored `.env.local` with the following seven values:

```
CLOUDFLARE_ACCOUNT_ID=...
CLOUDFLARE_R2_ACCESS_KEY_ID=...
CLOUDFLARE_R2_SECRET_ACCESS_KEY=...
MOTHERDUCK_TOKEN=...
MODAL_TOKEN_ID=...
MODAL_TOKEN_SECRET=...
ANTHROPIC_API_KEY=...
```

---

## Local Tools

| Tool | Requirement | Verify |
|---|---|---|
| Git | Any modern version | `git --version` |
| Python | 3.11+ (required by Modal and Dagster) | `python --version` |
| `uv` | Python package manager (`uv sync` creates `.venv`) | `uv --version` |
| OpenTofu | 1.8+ (provisions Cloudflare R2 buckets under `infra/`) | `tofu version` |

---

## Phase C — Storage and warehouse

### C1. Cloudflare R2 — raw data + Parquet object storage
- **Why**: holds every Bronze-layer Parquet file from UniProt, STRING, HPA, and Open Targets. Zero egress fees, which matters because Modal reads these files during inference.
- **Used in**: Parts 1, 2, 3, 4 (every ingest writes here; dbt reads from here; Modal reads from here).
- **Cost**: free up to 10 GB storage and 10M reads/month. The project uses ~1 GB total.
- **Catch**: Cloudflare requires a payment method on file even for free-tier R2. No charge unless usage exceeds the limit.
- **Steps**:
  1. Sign-in or registration at cloudflare.com.
  2. From the dashboard left sidebar, activate **R2**.
  3. A payment method must be added when prompted (no charge unless usage exceeds free tier).
  4. **My Profile → API Tokens → Create Token → R2 → "Edit"** scope. Restrict to the account; allow object reads + writes.
  5. Retain the **Access Key ID**, **Secret Access Key**, and the **Account ID** (visible in the R2 sidebar URL).
- **Secrets**: `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_R2_ACCESS_KEY_ID`, `CLOUDFLARE_R2_SECRET_ACCESS_KEY`.

### C2. MotherDuck — the warehouse
- **Why**: cloud-hosted DuckDB. Holds the modeled Silver/Gold tables (`dim_protein`, `dim_disease`, `dim_drug`, the fact tables). The Streamlit app queries this in production.
- **Used in**: Parts 3, 4, 5, 6 (dbt builds here; the Streamlit app reads from here).
- **Cost**: free up to 10 GB. The project uses well under.
- **Steps**:
  1. Registration at app.motherduck.com (Google or GitHub OAuth — no separate password).
  2. The `atlas` database is created automatically on first `dbt build` (no manual step needed).
  3. **Settings → Tokens → Generate a service token.** Retain the value.
- **Secrets**: `MOTHERDUCK_TOKEN`.
- **Running dbt (Part 3+)**: `cd models`, then optionally `dbt parse --target dev` as a fast connection/compile check (catches a bad profile or Jinja error in seconds, without waiting on the real build), then `dbt build --target dev` — builds seeds, staging views, and marts in dependency order and runs every test, including the two `real_data`-tagged volume/cardinality guards (see `docs/protein_atlas_data_source_manifest.md`, "Refresh checklist"). `dbt run --target dev` alone is not enough: it skips seeds, and `dim_protein`/`fact_protein_aa_composition` ref() them. Follow with `dbt docs generate --target dev` to regenerate the docs site locally against real data (the published site instead rebuilds from CI fixtures on every push to `main` — see `.github/workflows/dbt-docs.yml`).

---

## Phase D — Compute

### D1. Modal — serverless GPU for ESM-2 inference
- **Why**: runs ESM-2 on an A10G GPU for the embedding batch (Part 4). No idle cluster costs.
- **Used in**: Part 4.
- **Cost**: $30/month in free credits. Full embedding run ≈ $5–10.
- **Steps**:
  1. Registration at modal.com.
  2. A payment method must be added (required, but free credits cover the project).
  3. The CLI installs automatically with the project's Python dependencies. Pre-install via `uv tool install modal` is also possible.
  4. Authentication: `modal token new` (opens a browser tab).
- **Secrets**: `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` (written by `modal token new` to `~/.modal/`).

---

## Phase E — LLM batch rewrites

### E1. Anthropic API
- **Why**: Claude Haiku rewrites UniProt's biologist-flavored `FUNCTION` text into plain English for the ~20,000 long-tail proteins. This is what makes the auto-generated story cards readable.
- **Used in**: Part 5 (one-time batch).
- **Cost**: roughly **$10** for the full batch with Haiku. A budget cap acts as a safety net.
- **Steps**:
  1. Registration at console.anthropic.com.
  2. A payment method must be added.
  3. **Settings → Limits → set a monthly spend cap** (recommended: $25 — protects against runaway costs).
  4. **API Keys → Create Key.** Retain the value.
- **Secrets**: `ANTHROPIC_API_KEY`.

---

## Phase F — Public hosting

### F1. Streamlit Community Cloud
- **Why**: free public hosting for the Streamlit UI. One-click deploy from the GitHub repo.
- **Used in**: Parts 6 and 7 (deploying and iterating on the UI).
- **Cost**: free for public apps.
- **Steps**:
  1. Sign-in at share.streamlit.io via GitHub OAuth — no separate signup.
  2. At Part 6, configure it to point at the repo's `apps/ui/app.py`. Dependencies are
     installed from `apps/ui/requirements.txt` (a minimal subset of `pyproject.toml`,
     scoped to what the UI imports), not the repo-root `pyproject.toml`.
- **Secrets**: configured in the Streamlit Cloud UI, not in `.env.local`. `MOTHERDUCK_TOKEN` and any UI tokens are added there.

### F2. Keep-alive — two GitHub Actions workflows

Streamlit Community Cloud sleeps an app after ~7 days of no browser sessions. Plain
HTTP pings (e.g. cron-job.org hitting `/healthz`) do not prevent sleep — Streamlit
tracks WebSocket connections, not HTTP health checks. Two workflows handle this with no
external accounts needed:

**`.github/workflows/keep-app-alive.yml`** (every 10 hours)
Loads the full app URL in headless Chromium via Playwright, establishing the WebSocket
session that Streamlit counts as activity. No git changes.

**`.github/workflows/repo-heartbeat.yml`** (checks daily, commits only when needed)
Runs daily but reads `git log` to check days elapsed since the last commit. Only pushes
an empty `[skip ci]` commit when that count reaches 59 — no hardcoded dates, git history
is the clock. Organic pushes (your own code) reset the counter naturally, so in an active
period the workflow runs silently every day and never commits.

- **Cost**: free (GitHub Actions free tier; no external accounts required).
- **No manual setup**: both workflows are already committed and will activate on the
  next scheduled fire after the repo goes public.

---

## Public data sources — no accounts required

The actual data inputs. All public, all bulk-downloadable, no signup:

| Source | What it provides | Download location |
|---|---|---|
| UniProt | Reviewed human proteins (sequences, function text, IDs) | `ftp.uniprot.org` + REST API at `rest.uniprot.org` |
| STRING-DB | Protein-protein interactions | `stringdb-downloads.org` |
| Human Protein Atlas | Tissue + subcellular localization | `proteinatlas.org/about/download` |
| Open Targets | Diseases + drugs aggregated | `platform.opentargets.org/downloads` |

No accounts required for any of these. The ingest assets in Parts 1 and 2 fetch them directly.

---

## Out of scope

Tools and services deliberately excluded from the stack:

- **AWS / GCP / Azure** — the stack uses Cloudflare R2 + Modal + MotherDuck because they are cheaper and simpler at this scale.
- **Docker Desktop** — Modal builds images server-side. Local Docker is only useful for debugging Modal image builds (uncommon).
- **Snowflake / Databricks** — MotherDuck covers the warehouse need at far lower cost for this data volume.
- **Postgres or a managed relational DB** — no relational store needed; MotherDuck is the warehouse.
- **Qdrant / a dedicated vector database** — used through Part 8, dropped in Part 9: at ~20k proteins, an exact brute-force cosine-similarity table precomputed into MotherDuck is both simpler and more accurate than a live ANN index (see `ARCHITECTURE.md`).
- **Neo4j or any graph DB** — deferred to v2 if the knowledge-graph view is built.
- **Dagster Cloud** — explicitly avoided in favor of self-hosted OSS Dagster to dodge credit limits.

---

## Verification checklist

- [ ] `git --version`, `python --version`, `uv --version`, and `tofu version` all return versions.
- [ ] `.env.local` exists in the project root, is gitignored, and contains all seven secret values listed above.
- [ ] Cloudflare R2 dashboard shows R2 active (for v2 Bronze Iceberg, token also requires R2 Data Catalog scope).
- [ ] MotherDuck dashboard shows the `atlas` database and persistent R2 secret (`REGION 'auto'`).
- [ ] Modal dashboard shows an authenticated workspace.
- [ ] Anthropic console shows an API key and an active monthly budget cap.
