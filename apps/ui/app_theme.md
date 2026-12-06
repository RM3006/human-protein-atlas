# UI Design System (Protein Atlas v2)

The canonical, code-enforced design system lives in:
- [apps/ui/theme.py](theme.py): frozen Apple cool-neutral chrome tokens, 1-meaning-per-hue semantic colors, spacing/radii constants, Plotly editorial layout helper, and `< 30`-line global CSS.
- [apps/ui/.streamlit/config.toml](.streamlit/config.toml): native Streamlit theme tokens kept in 1:1 parity with `theme.py`.
- [apps/ui/components/primitives.py](components/primitives.py): reusable UI building blocks (`page_header`, `section_eyebrow`, `kpi_strip`, `status_badge`, `disclosure_note`, `tour_ribbon`, `empty_state`, `fmt_value`).
- [.agents/rules/ui-design.md](../../.agents/rules/ui-design.md): concise agent contract covering all 7 locked design decisions.
- [apps/ui/tests/test_design_system.py](tests/test_design_system.py): automated CI checks verifying token parity, WCAG AA contrast, chart grammar, HTML containment, and anti-slop bans.

## Chrome Palette (Apple Cool-Neutral, Light-Only)

| Token | Hex | Role |
|---|---|---|
| `canvas_bg` | `#FFFFFF` | Page canvas |
| `surface_bg` | `#F5F5F7` | Tonal cards, KPI tiles, table headers, methodology notes |
| `hover_bg` | `#E8E8ED` | Filter tray fill and interactive hover fill (with `#FFFFFF` controls inside) |
| `border_subtle` | `#D2D2D7` | Internal dividers, table rules, chart gridlines |
| `border_strong` / `ink_secondary` | `#515154` | Active outlines, axis spines, secondary labels |
| `ink_primary` / `accent_primary` | `#1D1D1F` | Headings, body copy, KPI values, active controls |
| `accent_hover` | `#3A3A3D` | Primary button hover |
| `ink_muted` | `#6E6E73` | Captions, `UPPERCASE` `11px` eyebrows, axis ticks |
| `tour_bg` / `tour_ink` / `tour_muted` | `#111111` / `#FFFFFF` / `#D2D2D7` | Inverted ribbon reserved strictly for the Guided Tour |
| `disclosure_bg` | `#F5F5F7` | Quiet borderless tonal scientific caveats (zero `border-left` stripes) |

## Semantic Data Colors (1 Meaning Per Hue)

| Hue / Ramp | Exclusive Meaning |
|---|---|
| Monochrome (`#1D1D1F` -> `#AEAEB2`) | Magnitude, HPA `nTPM`, ROC/PR, `Tau`, 8-Channel Evidence causal weight |
| Slate Blue (`#3A5A78`) | Protein identity and STRING partners only |
| Crimson (`#A8333F`, badge `#FDECEC`/`#9E1F2B`) | Disease, pathology, ClinVar Pathogenic, `withdrawn`/`black-box` alerts, `LOEUF` risk |
| Emerald (`#2F7A52`, tints `#6AA684`/`#B2D4C0`, badge `#EAF5EE`/`#1F6340`) | Drug, ChEMBL clinical compounds, `known_drug`, ordered Tractability tiers |
| Amber (`#FEF5E7` / `#8F5B00`) | Caution pills only (`is_vital_organ_top_tissue`, `was_truncated`) |
| Neutral Gray (`#C7C7CC`) | `NULL` / Missing / `None` only |

Isolated single-view exceptions: Page 3 Tab 1 standard AlphaFold pLDDT (`#0053D6`/`#65CBF3`/`#FFDB13`/`#FF7D45`) and ClinVar Benign (`#2B7BBA`); Page 2 single-overlay categorical UMAP.
