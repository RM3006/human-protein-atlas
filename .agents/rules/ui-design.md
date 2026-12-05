---
description: Non-negotiable UX and UI design contract for the Protein Atlas Streamlit workbench (apps/ui/**).
---

# UI Design Contract (`apps/ui/**`)

All Streamlit UI code in `apps/ui/` MUST obey this contract. Token definitions live exclusively in `apps/ui/theme.py` and `apps/ui/.streamlit/config.toml`; automated compliance is enforced by `apps/ui/tests/test_design_system.py` inside `uv run python scripts/check.py`.

## 1. Visual Direction & Chrome Palette (Apple Cool-Neutral)
- **Light-only mode.** Never add dark-mode toggles or dual-theme branches.
- **Tonal stepping.** Separate regions using `#FFFFFF` canvas + `#F5F5F7` borderless surface tiles and whitespace. **Zero drop shadows, zero gradients, zero glassmorphism.**
- **Strict monochrome chrome.** Interactive controls, navigation, sliders, and primary buttons use neutral ink (`#1D1D1F`, hover `#3A3A3D`). Color is reserved strictly for biological data values and clinical safety flags.
- **Locked chrome tokens (`theme.CHROME`):** `canvas_bg=#FFFFFF`, `surface_bg=#F5F5F7`, `hover_bg=#E8E8ED`, `border_subtle=#D2D2D7`, `border_strong=#515154`, `ink_primary=#1D1D1F`, `ink_secondary=#515154`, `ink_muted=#6E6E73`, `accent_primary=#1D1D1F`, `accent_hover=#3A3A3D`.
- **Inverted `#111111` fill (`#FFFFFF` ink) is reserved strictly for the 90-second Guided Tour ribbon.** Never use `#111111` blocks for permanent disclosures or cards.
- **Scientific disclosures** MUST use `primitives.disclosure_note()` (`#F5F5F7` fill + `2px` `#515154` left rule). Never use `st.info`, `st.warning`, or `st.success` for permanent caveats in `pages/*.py`.

## 2. Typography
- **Native system stack only:** system sans-serif + system monospace. Zero external web font CDN imports.
- **Scale:** `14px` body (`400`, line-height `1.5`), semibold `600` tight-tracked headings (`H1 28px`, `H2 18px`, `H3 15px`), `24px` KPI values (`600`), `12.5px` captions/disclosures, and **`UPPERCASE` `11px` eyebrows** (`600`, `+0.06em`, `#6E6E73`).
- **Numeric alignment:** Enforce `font-variant-numeric: tabular-nums` across KPIs, tables, scores, and chart ticks.
- **Bio identifiers:** Always render accessions/IDs (`P00533`, `CHEMBL25`, `EFO_0000311`, `PF00017`, `p.L858R`) in monospace; render gene symbols (`EGFR`, `DRD2`) in bold UI sans.

## 3. Spacing, Density & Geometry
- **Top navigation:** `st.navigation(..., position="top")` with `layout="wide"` and large responsive horizontal margins (`clamp(24px, 4vw, 64px)`). No permanent left sidebar rail.
- **Apple crisp radii:** `12px` tonal tiles, `8px` controls/buttons/dataframes (`baseRadius`), `999px` filter pills and badges.
- **4px/8px spacing grid:** `24px` top pad, `32px` section gap, `16px` grid gap, `20px` card pad, `8px` control gap.
- **Compact workbench density:** Every `st.dataframe` MUST set `hide_index=True` (default viewport `440px`); inline filter bars stay 1 to 2 rows inside one `#F5F5F7` tile; KPI strips hold at most `5` KPIs (`primitives.kpi_strip`).

## 4. Semantic Data Colors (1 Meaning Per Hue)
- **Monochrome (`#1D1D1F` -> `#AEAEB2`):** Default quantitative magnitude, HPA `nTPM`, ROC/PR curves, `Tau` scale, and 8-Channel Evidence tiers (`#1D1D1F` human causal genetics, `#6E6E73` functional/pathway, `#AEAEB2` correlative).
- **Slate Blue (`#3A5A78`):** Protein identity and STRING partners only.
- **Crimson (`#A8333F`):** Disease, pathology, ClinVar Pathogenic, `withdrawn`/`black-box` risk (`#FDECEC`/`#9E1F2B` badge), and high `LOEUF` constraint only.
- **Emerald (`#2F7A52` + tints `#6AA684`, `#B2D4C0`):** Drug, ChEMBL clinical compounds, `known_drug` bar, Clinical Precedence badge (`#EAF5EE`/`#1F6340`), and ordered Tractability tiers only.
- **Amber (`#FEF5E7` / `#8F5B00`):** Caution badges only (`is_vital_organ_top_tissue`, `was_truncated`).
- **Neutral Gray (`#C7C7CC`):** `NULL` / Missing / `None` only.
- **Tabbed Page 3 isolation:** Page 3 MUST separate `Structure & Variants`, `Disease & Evidence`, `Pharmacology & Safety`, and `Expression & Network` into tabs so AlphaFold pLDDT (`#0053D6`/`#65CBF3`/`#FFDB13`/`#FF7D45`) and ClinVar Benign (`#2B7BBA`) never coexist on screen with other palettes.

## 5. Chart Grammar (Plotly)
- Every Plotly figure MUST call `theme.apply_editorial_layout(fig, ...)`: transparent plot/paper background, `title=None`, `#D2D2D7` quantitative gridlines only, `1px` dashed `#6E6E73` reference lines, chrome hovercard (`#FFFFFF`/`#D2D2D7`/`#1D1D1F`), custom `hovertemplate` ending in `<extra></extra>`.
- Every `st.plotly_chart(...)` MUST pass `config=theme.plotly_config(interactive=...)` (hidden modebar on static charts, hover-minimal toolbar on UMAP/PPI/1D tracks).

## 6. Motion & Transitions
- Only `120ms ease-out` color/border hover transitions; respect `prefers-reduced-motion: reduce`.
- Ban `translateY` card lifts, `@keyframes`, Plotly `frames=`, `st.balloons`, `st.snow`, `st.toast`, and custom shimmer skeletons. Use plain `st.spinner` only for cold cache boot or `.cif` fetch.

## 7. Anti-Slop Banlist
- **Zero decorative emojis** anywhere in UI strings.
- **Zero em-dashes (`\u2014`)** anywhere in UI copy or strings.
- **Zero raw `#RRGGBB` / `rgb(` literals** in `apps/ui/pages/*.py` or `apps/ui/components/*.py` (import from `apps.ui.theme`).
- **Zero `unsafe_allow_html=True` in `apps/ui/pages/*.py`** (strictly restricted to `theme.py` `<= 30` CSS lines, `components/primitives.py` with `html.escape`, and `components/structure_3d.py`).
- **Zero marketing/AI filler copy.** Missing (`NULL`) values MUST render as `"-"` (via `primitives.fmt_value` / `fmt_number`), never `0` or `"None"`.
