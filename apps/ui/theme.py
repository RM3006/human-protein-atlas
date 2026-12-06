"""Single source of truth for the Protein Atlas v2 UI design system.

Freezes the Apple cool-neutral chrome palette, 1-meaning-per-hue semantic data
colors, typography scale, spacing grid, radii, hover motion, Plotly editorial
layout helper, and the centralized global CSS block (strictly <= 30 lines).
"""

from dataclasses import dataclass
from typing import Any, Literal

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import streamlit as st


@dataclass(frozen=True)
class ChromeTokens:
    """Unified Apple cool-neutral light chrome tokens."""

    canvas_bg: str = "#FFFFFF"
    surface_bg: str = "#F5F5F7"
    hover_bg: str = "#E8E8ED"
    border_subtle: str = "#D2D2D7"
    border_strong: str = "#515154"
    ink_primary: str = "#1D1D1F"
    ink_secondary: str = "#515154"
    ink_muted: str = "#6E6E73"
    accent_primary: str = "#1D1D1F"
    accent_hover: str = "#3A3A3D"
    # 1. Reserve pure inverted charcoal strictly for the dismissible Guided Tour.
    tour_bg: str = "#111111"
    tour_ink: str = "#FFFFFF"
    tour_muted: str = "#D2D2D7"
    # 2. Keep permanent scientific caveats quiet on a borderless tonal surface.
    disclosure_bg: str = "#F5F5F7"


@dataclass(frozen=True)
class SemanticTokens:
    """Strict 1-meaning-per-hue biological data and clinical safety tokens."""

    protein: str = "#3A5A78"
    disease: str = "#A8333F"
    drug: str = "#2F7A52"
    null_gray: str = "#C7C7CC"

    badge_danger_bg: str = "#FDECEC"
    badge_danger_ink: str = "#9E1F2B"
    badge_caution_bg: str = "#FEF5E7"
    badge_caution_ink: str = "#8F5B00"
    badge_clinical_bg: str = "#EAF5EE"
    badge_clinical_ink: str = "#1F6340"
    badge_neutral_bg: str = "#E8E8ED"
    badge_neutral_ink: str = "#1D1D1F"

    # 1. Encode tractability tiers as a single-hue emerald saturation ramp.
    tractability_clinical: str = "#2F7A52"
    tractability_discovery: str = "#6AA684"
    tractability_predicted: str = "#B2D4C0"
    tractability_none: str = "#C7C7CC"

    # 2. Encode 8-channel evidence causal weight in monochrome plus drug emerald.
    evidence_causal: str = "#1D1D1F"
    evidence_clinical: str = "#2F7A52"
    evidence_functional: str = "#6E6E73"
    evidence_correlative: str = "#AEAEB2"

    # 3. Provide low-end stop for continuous luminance-monotonic ramps.
    scale_low: str = "#E8E8ED"
    scale_risk_mid: str = "#D48A92"

    # 4. Scope ClinVar Benign and AlphaFold pLDDT strictly to Page 3 Tab 1.
    clinvar_pathogenic: str = "#A8333F"
    clinvar_benign: str = "#2B7BBA"
    plddt_very_high: str = "#0053D6"
    plddt_confident: str = "#65CBF3"
    plddt_low: str = "#FFDB13"
    plddt_very_low: str = "#FF7D45"


@dataclass(frozen=True)
class TypographyTokens:
    """Native system font stacks and locked Apple-aligned type scale."""

    sans_stack: str = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", sans-serif'
    mono_stack: str = 'ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace'
    base_size_px: int = 14
    h1_size_px: int = 28
    h2_size_px: int = 18
    h3_size_px: int = 15
    kpi_size_px: int = 24
    caption_size_px: float = 12.5
    eyebrow_size_px: int = 11


@dataclass(frozen=True)
class SpacingTokens:
    """4px and 8px spacing scale plus table and KPI density ceilings."""

    page_pad_top_px: int = 24
    page_pad_x_css: str = "clamp(24px, 4vw, 64px)"
    section_gap_px: int = 32
    grid_gap_px: int = 16
    card_pad_px: int = 20
    control_gap_px: int = 8
    table_height_px: int = 440
    max_kpi_count: int = 5


@dataclass(frozen=True)
class RadiiTokens:
    """Nested Apple-crisp border radii."""

    tile_px: int = 12
    control_px: int = 8
    pill_px: int = 999


@dataclass(frozen=True)
class MotionTokens:
    """Restrained color and border micro-transitions only."""

    hover_transition: str = "background-color 120ms ease-out, border-color 120ms ease-out"


CHROME = ChromeTokens()
SEMANTIC = SemanticTokens()
TYPOGRAPHY = TypographyTokens()
SPACING = SpacingTokens()
RADII = RadiiTokens()
MOTION = MotionTokens()

TRACTABILITY_COLORS: dict[str, str] = {
    "Clinical Precedence": SEMANTIC.tractability_clinical,
    "Discovery Precedence": SEMANTIC.tractability_discovery,
    "Predicted High-Conf Surface/Secreted": SEMANTIC.tractability_discovery,
    "Predicted Tractable": SEMANTIC.tractability_predicted,
    "Predicted Med/Low-Conf": SEMANTIC.tractability_predicted,
    "None": SEMANTIC.tractability_none,
}

EVIDENCE_CHANNEL_COLORS: dict[str, str] = {
    "genetic_score": SEMANTIC.evidence_causal,
    "somatic_score": SEMANTIC.evidence_causal,
    "known_drug_score": SEMANTIC.evidence_clinical,
    "functional_score": SEMANTIC.evidence_functional,
    "pathway_score": SEMANTIC.evidence_functional,
    "animal_model_score": SEMANTIC.evidence_correlative,
    "rna_score": SEMANTIC.evidence_correlative,
    "literature_score": SEMANTIC.evidence_correlative,
}

# 1. Keep AlphaFold standard 4-band pLDDT isolated to Page 3 Tab 1.
PLDDT_BANDS: tuple[tuple[str, float, str], ...] = (
    ("Very high (>90)", 90.0, SEMANTIC.plddt_very_high),
    ("Confident (70-90)", 70.0, SEMANTIC.plddt_confident),
    ("Low (50-70)", 50.0, SEMANTIC.plddt_low),
    ("Very low (<50)", 0.0, SEMANTIC.plddt_very_low),
)

CLINVAR_BENIGN_COLOR: str = SEMANTIC.clinvar_benign

CONTINUOUS_MONOCHROME_SCALE: tuple[tuple[float, str], ...] = (
    (0.0, SEMANTIC.scale_low),
    (0.5, CHROME.ink_muted),
    (1.0, CHROME.ink_primary),
)

CONTINUOUS_RISK_SCALE: tuple[tuple[float, str], ...] = (
    (0.0, SEMANTIC.scale_low),
    (0.5, SEMANTIC.scale_risk_mid),
    (1.0, SEMANTIC.disease),
)

# 1. Isolate muted categorical palette strictly for Page 2 single-overlay UMAP views.
ATLAS_CATEGORICAL_PALETTE: tuple[str, ...] = (
    "#3A5A78",
    "#2F7A52",
    "#A8333F",
    "#8F5B00",
    "#5E4B7B",
    "#2E7D8A",
    "#7A5C43",
    "#515154",
    "#6AA684",
    "#9E5A63",
    "#5C7D99",
    "#8C8C94",
)

CLINICAL_PHASE_COLORS: dict[str, str] = {
    "Approved (Phase 4)": SEMANTIC.tractability_clinical,
    "Late Clinical (Phase 3)": SEMANTIC.tractability_discovery,
    "Early Clinical (Phase 1-2)": SEMANTIC.protein,
    "Untapped (No Clinical Drug)": SEMANTIC.null_gray,
}

# 1. Keep global CSS strictly under 30 lines; native tokens live in config.toml.
_CSS_RULES: tuple[str, ...] = (
    (
        f".block-container {{ padding: {SPACING.page_pad_top_px}px "
        f"{SPACING.page_pad_x_css} {SPACING.section_gap_px}px; max-width: none; }}"
    ),
    (
        'body, [data-testid="stAppViewContainer"] '
        "{ font-variant-numeric: tabular-nums; line-height: 1.5; }"
    ),
    "h1 { letter-spacing: -0.025em; }",
    "h2 { letter-spacing: -0.015em; }",
    "h3 { letter-spacing: -0.01em; }",
    (
        f".atlas-eyebrow {{ font-size: {TYPOGRAPHY.eyebrow_size_px}px; font-weight: 600; "
        f"letter-spacing: 0.06em; text-transform: uppercase; "
        f"color: {CHROME.ink_muted}; margin: 0 0 4px 0; }}"
    ),
    f".atlas-mono {{ font-family: {TYPOGRAPHY.mono_stack}; font-size: 0.92em; }}",
    (
        f".atlas-tile {{ background: {CHROME.surface_bg}; "
        f"border-radius: {RADII.tile_px}px; padding: {SPACING.card_pad_px}px; }}"
    ),
    (
        f'[class*="st-key-atlas_tile_"] {{ background: {CHROME.surface_bg}; '
        f"border-radius: {RADII.tile_px}px; padding: 16px {SPACING.card_pad_px}px; "
        f"margin-bottom: {SPACING.grid_gap_px}px; }}"
    ),
    (
        f".st-key-atlas_filter_bar {{ background: {CHROME.hover_bg}; "
        f"border-radius: {RADII.tile_px}px; padding: 16px {SPACING.card_pad_px}px; "
        f"margin-bottom: {SPACING.grid_gap_px}px; }}"
    ),
    (
        '.st-key-atlas_filter_bar [data-testid="stSelectbox"] [role="group"], '
        '.st-key-atlas_filter_bar [data-testid="stMultiSelect"] [role="group"], '
        '.st-key-atlas_filter_bar [data-testid="stTextInputRootElement"], '
        '.st-key-atlas_filter_bar [data-testid="stPopover"] > button, '
        '.st-key-atlas_filter_bar [data-testid="stButtonGroup"] '
        'button[data-variant="segmented_control"]:not([aria-checked="true"]) '
        f"{{ background-color: {CHROME.canvas_bg} !important; "
        f"border: 1px solid {CHROME.border_subtle} !important; }}"
    ),
    (
        '.st-key-atlas_filter_bar [data-testid="stSelectbox"] input, '
        '.st-key-atlas_filter_bar [data-testid="stMultiSelect"] input, '
        '.st-key-atlas_filter_bar [data-testid="stTextInputField"] '
        "{ background-color: transparent !important; }"
    ),
    (
        ".atlas-kpi-grid { display: grid; "
        "grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); "
        f"gap: {SPACING.grid_gap_px}px; align-items: stretch; "
        f"margin: {SPACING.control_gap_px}px 0 {SPACING.grid_gap_px}px 0; }}"
    ),
    (
        f".atlas-kpi-card {{ background: {CHROME.surface_bg}; "
        f"border-radius: {RADII.tile_px}px; padding: 14px 16px; position: relative; }}"
    ),
    (
        ".atlas-kpi-head { display: flex; align-items: center; "
        "justify-content: space-between; gap: 6px; margin-bottom: 4px; }"
    ),
    (
        ".atlas-help { position: relative; display: inline-flex; align-items: center; "
        "justify-content: center; width: 16px; height: 16px; border-radius: 999px; "
        f"border: 1px solid {CHROME.border_subtle}; color: {CHROME.ink_muted}; "
        "font-size: 10px; font-weight: 600; cursor: help; flex-shrink: 0; }"
    ),
    (
        ".atlas-tooltip { visibility: hidden; opacity: 0; position: absolute; "
        "top: 22px; right: 0; width: 240px; z-index: 50; "
        f"background: {CHROME.canvas_bg}; color: {CHROME.ink_primary}; "
        f"border: 1px solid {CHROME.border_subtle}; border-radius: {RADII.control_px}px; "
        "padding: 10px 12px; font-size: 12px; font-weight: 400; line-height: 1.45; "
        "text-transform: none; letter-spacing: normal; pointer-events: none; }"
    ),
    (
        ".atlas-help:hover .atlas-tooltip, .atlas-help:focus .atlas-tooltip "
        "{ visibility: visible; opacity: 1; }"
    ),
    (
        f".atlas-kpi-value {{ font-size: {TYPOGRAPHY.kpi_size_px}px; font-weight: 600; "
        f"letter-spacing: -0.02em; color: {CHROME.ink_primary}; line-height: 1.2; }}"
    ),
    (
        f".atlas-kpi-caption {{ font-size: {TYPOGRAPHY.caption_size_px}px; "
        f"color: {CHROME.ink_muted}; margin-top: 4px; }}"
    ),
    (
        ".atlas-cmp-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); "
        f"gap: {SPACING.grid_gap_px}px; align-items: stretch; margin: 8px 0 12px 0; }}"
    ),
    (
        f".atlas-cmp-card {{ background: {CHROME.surface_bg}; "
        f"border-radius: {RADII.tile_px}px; padding: 16px {SPACING.card_pad_px}px; "
        "display: flex; flex-direction: column; justify-content: space-between; gap: 10px; }}"
    ),
    (
        f".atlas-disclosure {{ background: {CHROME.disclosure_bg}; "
        f"border-radius: {RADII.tile_px}px; padding: 14px 18px; "
        f"font-size: {TYPOGRAPHY.caption_size_px}px; color: {CHROME.ink_secondary}; "
        "line-height: 1.5; margin: 12px 0; }"
    ),
    (
        f".atlas-tour {{ background: {CHROME.tour_bg}; color: {CHROME.tour_ink}; "
        f"border-radius: {RADII.tile_px}px; padding: 14px 20px; "
        f"margin-bottom: {SPACING.grid_gap_px}px; }}"
    ),
    (
        f".atlas-tour-step {{ font-size: {TYPOGRAPHY.eyebrow_size_px}px; font-weight: 600; "
        f"letter-spacing: 0.06em; text-transform: uppercase; "
        f"color: {CHROME.tour_muted}; margin-bottom: 4px; }}"
    ),
    (
        f".atlas-badge {{ display: inline-block; border-radius: {RADII.pill_px}px; "
        "padding: 2px 10px; font-size: 12px; font-weight: 600; line-height: 1.4; "
        "margin-right: 6px; }"
    ),
    (
        '.stButton > button, [data-testid="stBaseButton-secondary"] '
        f"{{ transition: {MOTION.hover_transition}; }}"
    ),
    (
        f".stButton > button:hover {{ background-color: {CHROME.hover_bg}; "
        f"border-color: {CHROME.border_strong}; }}"
    ),
    f'.stButton > button[kind="primary"]:hover {{ background-color: {CHROME.accent_hover}; }}',
    (
        "@media (prefers-reduced-motion: reduce) "
        "{ *, *::before, *::after { transition: none !important; } }"
    ),
)

GLOBAL_CSS: str = "\n".join(_CSS_RULES)


def inject_global_css() -> None:
    """Inject the centralized <= 30-line stylesheet once per app run."""
    st.markdown(f"<style>{GLOBAL_CSS}</style>", unsafe_allow_html=True)


def plotly_config(*, interactive: bool = False) -> dict[str, Any]:
    """Return the locked Plotly toolbar config for static or interactive charts."""
    # 1. Hide modebar completely on static analytical charts.
    if not interactive:
        return {"displayModeBar": False, "responsive": True}
    # 2. Show hover-only minimal exploration toolbar on UMAP, PPI, and 1D tracks.
    return {
        "displayModeBar": "hover",
        "displaylogo": False,
        "responsive": True,
        "modeBarButtonsToRemove": [
            "autoScale2d",
            "zoomIn2d",
            "zoomOut2d",
            "hoverClosestCartesian",
            "hoverCompareCartesian",
            "toggleSpikelines",
            "toImage",
        ],
    }


def apply_editorial_layout(
    fig: go.Figure,
    *,
    height: int = 340,
    legend_mode: Literal["none", "top", "right"] = "none",
    grid_axis: Literal["x", "y", "both", "none"] = "y",
    zero_axis: Literal["x", "y", "both", "none"] = "none",
    x_title: str | None = None,
    y_title: str | None = None,
) -> go.Figure:
    """Apply the locked Apple cool-neutral chart grammar to a Plotly figure."""
    # 1. Configure legend placement according to series cardinality.
    show_legend = legend_mode != "none"
    legend_cfg: dict[str, Any]
    if legend_mode == "top":
        legend_cfg = {
            "orientation": "h",
            "y": 1.08,
            "x": 0.0,
            "yanchor": "bottom",
            "xanchor": "left",
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"size": 12, "color": CHROME.ink_secondary},
        }
    elif legend_mode == "right":
        legend_cfg = {
            "orientation": "v",
            "y": 1.0,
            "x": 1.02,
            "yanchor": "top",
            "xanchor": "left",
            "bgcolor": "rgba(0,0,0,0)",
            "font": {"size": 12, "color": CHROME.ink_secondary},
        }
    else:
        legend_cfg = {}

    # 2. Compute margins and axis gridline visibility.
    top_margin = 36 if legend_mode == "top" else 16
    right_margin = 16
    show_x_grid = grid_axis in ("x", "both")
    show_y_grid = grid_axis in ("y", "both")
    show_x_zero = zero_axis in ("x", "both")
    show_y_zero = zero_axis in ("y", "both")

    # 3. Apply transparent canvas, light chrome hovercard, and clean hairline axes.
    fig.update_layout(  # pyright: ignore[reportUnknownMemberType]
        title=None,
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": TYPOGRAPHY.sans_stack, "size": 12, "color": CHROME.ink_primary},
        hoverlabel={
            "bgcolor": CHROME.canvas_bg,
            "bordercolor": CHROME.border_subtle,
            "font": {"family": TYPOGRAPHY.sans_stack, "size": 12, "color": CHROME.ink_primary},
        },
        margin={"t": top_margin, "r": right_margin, "b": 40, "l": 48},
        showlegend=show_legend,
        legend=legend_cfg if show_legend else None,
        xaxis={
            "title": x_title,
            "title_font": {"size": 12, "color": CHROME.ink_secondary},
            "tickfont": {"size": 12, "color": CHROME.ink_muted},
            "showgrid": show_x_grid,
            "gridcolor": CHROME.border_subtle,
            "gridwidth": 1,
            "showline": True,
            "linecolor": CHROME.border_subtle,
            "linewidth": 1,
            "zeroline": show_x_zero,
            "zerolinecolor": CHROME.border_strong,
            "zerolinewidth": 1,
            "automargin": True,
        },
        yaxis={
            "title": y_title,
            "title_font": {"size": 12, "color": CHROME.ink_secondary},
            "tickfont": {"size": 12, "color": CHROME.ink_muted},
            "showgrid": show_y_grid,
            "gridcolor": CHROME.border_subtle,
            "gridwidth": 1,
            "showline": True,
            "linecolor": CHROME.border_subtle,
            "linewidth": 1,
            "zeroline": show_y_zero,
            "zerolinecolor": CHROME.border_strong,
            "zerolinewidth": 1,
            "automargin": True,
        },
    )
    return fig


def add_reference_line(
    fig: go.Figure,
    *,
    axis: Literal["x", "y"],
    value: float,
    label: str | None = None,
    position: str | None = None,
) -> go.Figure:
    """Add a 1px dashed muted scientific threshold line to a Plotly figure."""
    annotation_kwargs: dict[str, Any] = {}
    if label:
        default_pos = "top right" if axis == "y" else "top left"
        annotation_kwargs = {
            "annotation_text": label,
            "annotation_font": {"size": 11, "color": CHROME.ink_muted},
            "annotation_position": position or default_pos,
        }
    if axis == "y":
        fig.add_hline(  # pyright: ignore[reportUnknownMemberType]
            y=value,
            line_width=1,
            line_dash="dash",
            line_color=CHROME.ink_muted,
            **annotation_kwargs,
        )
    else:
        fig.add_vline(  # pyright: ignore[reportUnknownMemberType]
            x=value,
            line_width=1,
            line_dash="dash",
            line_color=CHROME.ink_muted,
            **annotation_kwargs,
        )
    return fig
