"""Deterministic enforcement suite for the locked Protein Atlas v2 UI design system.

Covers all 7 locked items in .agents/rules/ui-design.md:
1. Apple cool-neutral chrome parity with config.toml, WCAG AA math, and zero shadows.
2. Native system typography scale, tabular-nums, and zero external web font CDNs.
3. Top navigation, fluid wide margins, crisp radii, <= 5 KPI ceiling, hide_index=True.
4. Strict 1-meaning-per-hue semantic palette, zero raw hex literals, Tab 1 isolation.
5. Mandatory Plotly editorial layout and toolbar rules.
6. 120ms hover micro-transitions, prefers-reduced-motion, and banned animation APIs.
7. Anti-slop banlist (zero emojis, zero em-dashes, HTML containment, '-' for NULL).
"""

import ast
import re
import tomllib
from dataclasses import fields
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import pytest
import streamlit.config as st_config

from apps.ui import theme
from apps.ui.components import primitives

UI_ROOT = Path(__file__).resolve().parents[1]
CONFIG_TOML_PATH = UI_ROOT / ".streamlit" / "config.toml"
THEME_PY_PATH = UI_ROOT / "theme.py"
COMPONENTS_DIR = UI_ROOT / "components"
PAGES_DIR = UI_ROOT / "views"
APP_PY_PATH = UI_ROOT / "app.py"

_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b")
_RGB_COLOR_RE = re.compile(r"\brgba?\s*\(", re.IGNORECASE)
_EMOJI_RE = re.compile("[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f1e0-\U0001f1ff]")
_BANNED_CSS_TOKENS = (
    "box-shadow",
    "linear-gradient",
    "radial-gradient",
    "backdrop-filter",
    "border-left",
)
_BANNED_MOTION_TOKENS = ("@keyframes", "translateY")
_BANNED_WEB_FONT_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com", "use.typekit.net")
_BANNED_STREAMLIT_ANIMATIONS = frozenset({"balloons", "snow", "toast"})
_BANNED_PAGE_ALERTS = frozenset({"info", "warning", "success"})
_HTML_ALLOWLIST = frozenset({"theme.py", "primitives.py", "structure_3d.py"})
_TAB1_ISOLATION_ALLOWLIST = frozenset(
    {"theme.py", "target.py", "structure_3d.py", "variant_track.py"}
)
_TAB1_ISOLATED_SYMBOLS = (
    "PLDDT_BANDS",
    "CLINVAR_BENIGN_COLOR",
    "plddt_very_high",
    "plddt_confident",
    "plddt_low",
    "plddt_very_low",
    "clinvar_benign",
)


def _relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance for a #RRGGBB hex string."""
    raw = hex_color.lstrip("#")
    channels = [int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Compute WCAG 2.1 contrast ratio between two #RRGGBB colors."""
    lum_a = _relative_luminance(hex_a)
    lum_b = _relative_luminance(hex_b)
    lighter = max(lum_a, lum_b)
    darker = min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)


def _v2_ui_python_files() -> list[Path]:
    """Collect all v2 UI source files (theme.py, components/*, views/*, and v2 app.py)."""
    files: list[Path] = [THEME_PY_PATH]
    if COMPONENTS_DIR.exists():
        files.extend(sorted(COMPONENTS_DIR.glob("*.py")))
    if PAGES_DIR.exists():
        files.extend(sorted(PAGES_DIR.glob("*.py")))
        if APP_PY_PATH.exists():
            files.append(APP_PY_PATH)
    return files


def _v2_page_files() -> list[Path]:
    """Collect all page modules under apps/ui/views/."""
    if not PAGES_DIR.exists():
        return []
    return sorted(p for p in PAGES_DIR.glob("*.py") if p.name != "__init__.py")


def _iter_string_literals(source: str) -> list[str]:
    """Extract all Python string literal constants via AST."""
    tree = ast.parse(source)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


# ---------------------------------------------------------------------------
# Item 1: Visual Direction, Apple Cool-Neutral Chrome & WCAG AA Contrast
# ---------------------------------------------------------------------------


def test_config_toml_matches_theme_tokens_and_streamlit_schema() -> None:
    config: dict[str, Any] = tomllib.loads(CONFIG_TOML_PATH.read_text(encoding="utf-8"))
    theme_cfg: dict[str, Any] = config["theme"]

    # 1. Verify every key in [theme] is a valid Streamlit config option.
    valid_keys = set(st_config._config_options_template.keys())  # pyright: ignore[reportPrivateUsage]
    unknown_keys = [f"theme.{key}" for key in theme_cfg if f"theme.{key}" not in valid_keys]
    assert unknown_keys == [], f"Unknown Streamlit theme keys in config.toml: {unknown_keys}"

    # 2. Verify exact 1:1 parity between config.toml and apps/ui/theme.py.
    assert theme_cfg["base"] == "light"
    assert theme_cfg["primaryColor"] == theme.CHROME.accent_primary
    assert theme_cfg["backgroundColor"] == theme.CHROME.canvas_bg
    assert theme_cfg["secondaryBackgroundColor"] == theme.CHROME.surface_bg
    assert theme_cfg["textColor"] == theme.CHROME.ink_primary
    assert theme_cfg["borderColor"] == theme.CHROME.border_subtle
    assert theme_cfg["dataframeBorderColor"] == theme.CHROME.border_subtle
    assert theme_cfg["dataframeHeaderBackgroundColor"] == theme.CHROME.surface_bg
    assert theme_cfg["dataframeHeaderTextColor"] == theme.CHROME.ink_secondary
    assert theme_cfg["blueColor"] == theme.SEMANTIC.protein
    assert theme_cfg["redColor"] == theme.SEMANTIC.disease
    assert theme_cfg["redBackgroundColor"] == theme.SEMANTIC.badge_danger_bg
    assert theme_cfg["redTextColor"] == theme.SEMANTIC.badge_danger_ink
    assert theme_cfg["orangeBackgroundColor"] == theme.SEMANTIC.badge_caution_bg
    assert theme_cfg["orangeTextColor"] == theme.SEMANTIC.badge_caution_ink
    assert theme_cfg["greenColor"] == theme.SEMANTIC.drug
    assert theme_cfg["greenBackgroundColor"] == theme.SEMANTIC.badge_clinical_bg
    assert theme_cfg["greenTextColor"] == theme.SEMANTIC.badge_clinical_ink
    assert theme_cfg["grayColor"] == theme.CHROME.ink_muted
    assert theme_cfg["grayBackgroundColor"] == theme.SEMANTIC.badge_neutral_bg
    assert theme_cfg["grayTextColor"] == theme.SEMANTIC.badge_neutral_ink


def test_chrome_and_badge_wcag_aa_contrast_and_hover_separation() -> None:
    c = theme.CHROME
    s = theme.SEMANTIC

    # 1. Enforce WCAG AA (>= 4.5:1) on every chrome ink-to-surface pair.
    for bg in (c.canvas_bg, c.surface_bg):
        for ink in (c.ink_primary, c.ink_secondary, c.ink_muted):
            assert _contrast_ratio(ink, bg) >= 4.5, f"Low contrast: {ink} on {bg}"

    # 2. Enforce WCAG AA on inverted Guided Tour ribbon and semantic badges.
    assert _contrast_ratio(c.tour_ink, c.tour_bg) >= 4.5
    assert _contrast_ratio(c.tour_muted, c.tour_bg) >= 4.5
    for ink, bg in (
        (s.badge_danger_ink, s.badge_danger_bg),
        (s.badge_caution_ink, s.badge_caution_bg),
        (s.badge_clinical_ink, s.badge_clinical_bg),
        (s.badge_neutral_ink, s.badge_neutral_bg),
    ):
        assert _contrast_ratio(ink, bg) >= 4.5, f"Low badge contrast: {ink} on {bg}"

    # 3. Guarantee hover_bg produces visible feedback inside surface_bg panels.
    assert c.hover_bg != c.surface_bg
    assert c.hover_bg != c.canvas_bg

    # 4. Guarantee #111111 is reserved strictly for tour_bg inside CHROME.
    dark_fields = [f.name for f in fields(c) if getattr(c, f.name).upper() == "#111111"]
    assert dark_fields == ["tour_bg"]


def test_zero_shadows_gradients_or_glassmorphism() -> None:
    for path in _v2_ui_python_files():
        text = path.read_text(encoding="utf-8")
        for token in _BANNED_CSS_TOKENS:
            assert token not in text, f"Banned visual effect {token!r} found in {path.name}"


# ---------------------------------------------------------------------------
# Item 2: Typography & Native System Stack
# ---------------------------------------------------------------------------


def test_typography_config_and_zero_external_web_fonts() -> None:
    config: dict[str, Any] = tomllib.loads(CONFIG_TOML_PATH.read_text(encoding="utf-8"))
    theme_cfg: dict[str, Any] = config["theme"]

    assert theme_cfg["font"] == "sans serif"
    assert theme_cfg["codeFont"] == "monospace"
    assert theme_cfg["baseFontSize"] == theme.TYPOGRAPHY.base_size_px
    assert theme_cfg["headingFontWeights"] == [600, 600, 600, 600, 600, 600]
    assert theme_cfg["metricValueFontSize"] == f"{theme.TYPOGRAPHY.kpi_size_px}px"

    assert "tabular-nums" in theme.GLOBAL_CSS
    assert "text-transform: uppercase" in theme.GLOBAL_CSS
    assert ".atlas-mono" in theme.GLOBAL_CSS

    for path in _v2_ui_python_files():
        text = path.read_text(encoding="utf-8")
        for host in _BANNED_WEB_FONT_HOSTS:
            assert host not in text, f"External web font {host!r} banned in {path.name}"


# ---------------------------------------------------------------------------
# Item 3: Spacing, Density, Geometry & Layout Invariants
# ---------------------------------------------------------------------------


def test_spacing_radii_and_kpi_ceiling() -> None:
    config: dict[str, Any] = tomllib.loads(CONFIG_TOML_PATH.read_text(encoding="utf-8"))
    theme_cfg: dict[str, Any] = config["theme"]

    assert theme_cfg["baseRadius"] == f"{theme.RADII.control_px}px"
    assert theme_cfg["buttonRadius"] == f"{theme.RADII.control_px}px"
    assert theme_cfg["paddingTop"] == f"{theme.SPACING.page_pad_top_px}px"
    assert theme_cfg["showWidgetBorder"] is False
    assert theme.SPACING.page_pad_x_css in theme.GLOBAL_CSS
    assert "max-width: none" in theme.GLOBAL_CSS

    # 1. Verify KPI strip enforces 1..5 density ceiling.
    valid_items = [primitives.KpiItem(label=f"KPI {i}", value=str(i)) for i in range(5)]
    html_out = primitives.render_kpi_strip_html(valid_items)
    assert html_out.count("atlas-kpi-card") == 5

    with pytest.raises(ValueError, match="at least 1"):
        primitives.render_kpi_strip_html([])
    with pytest.raises(ValueError, match="at most 5"):
        primitives.render_kpi_strip_html(
            [primitives.KpiItem(label=f"KPI {i}", value=str(i)) for i in range(6)]
        )


def test_v2_pages_enforce_hide_index_and_top_nav() -> None:
    # 1. Assert every st.dataframe call in pages/*.py explicitly passes hide_index=True.
    for path in _v2_page_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "dataframe"
            ):
                hide_kw = [kw for kw in node.keywords if kw.arg == "hide_index"]
                assert hide_kw and isinstance(hide_kw[0].value, ast.Constant), (
                    f"{path.name}: st.dataframe must explicitly set hide_index=True"
                )
                assert hide_kw[0].value.value is True

    # 2. Once v2 pages/ exists, assert app.py uses wide layout and top navigation.
    if _v2_page_files():
        app_tree = ast.parse(APP_PY_PATH.read_text(encoding="utf-8"))
        nav_positions: list[Any] = []
        layouts: list[Any] = []
        for node in ast.walk(app_tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "navigation":
                    for kw in node.keywords:
                        if kw.arg == "position" and isinstance(kw.value, ast.Constant):
                            nav_positions.append(kw.value.value)
                if node.func.attr == "set_page_config":
                    for kw in node.keywords:
                        if kw.arg == "layout" and isinstance(kw.value, ast.Constant):
                            layouts.append(kw.value.value)
        assert nav_positions == ["top"], f"Expected position='top' in app.py, got {nav_positions}"
        assert layouts == ["wide"], f"Expected layout='wide' in app.py, got {layouts}"


# ---------------------------------------------------------------------------
# Item 4: Semantic Data Colors & Page 3 Tab 1 Isolation
# ---------------------------------------------------------------------------


def test_zero_raw_hex_or_rgb_outside_theme() -> None:
    for path in _v2_ui_python_files():
        if path.name == "theme.py":
            continue
        for literal in _iter_string_literals(path.read_text(encoding="utf-8")):
            assert not _HEX_COLOR_RE.search(literal), (
                f"Hardcoded hex literal in {path.name}: {literal!r}. Import from apps.ui.theme."
            )
            assert not _RGB_COLOR_RE.search(literal), (
                f"Hardcoded rgb() literal in {path.name}: {literal!r}. Import from apps.ui.theme."
            )


def test_tab1_isolated_palettes_do_not_leak_to_other_modules() -> None:
    for path in _v2_ui_python_files():
        if path.name in _TAB1_ISOLATION_ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        for symbol in _TAB1_ISOLATED_SYMBOLS:
            assert symbol not in text, (
                f"Page 3 Tab 1 palette symbol {symbol!r} leaked into {path.name}"
            )


# ---------------------------------------------------------------------------
# Item 5: Chart Grammar (Plotly)
# ---------------------------------------------------------------------------


def test_editorial_plotly_layout_and_config_contract() -> None:
    fig = go.Figure(
        data=[
            go.Bar(
                x=["Genetic", "Known Drug"],
                y=[0.8, 0.6],
                marker_color=[theme.SEMANTIC.evidence_causal, theme.SEMANTIC.evidence_clinical],
                hovertemplate="%{x}: %{y:.2f}<extra></extra>",
            )
        ]
    )
    theme.apply_editorial_layout(fig, legend_mode="top", grid_axis="y", y_title="Score")
    theme.add_reference_line(fig, axis="y", value=0.5, label="Threshold")

    fig_dict = cast(dict[str, Any], fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
    layout: dict[str, Any] = fig_dict["layout"]
    assert layout["paper_bgcolor"] == "rgba(0,0,0,0)"
    assert layout["plot_bgcolor"] == "rgba(0,0,0,0)"
    assert "title" not in layout or layout["title"].get("text") is None
    assert layout["hoverlabel"]["bgcolor"] == theme.CHROME.canvas_bg
    assert layout["hoverlabel"]["bordercolor"] == theme.CHROME.border_subtle
    assert layout["hoverlabel"]["font"]["color"] == theme.CHROME.ink_primary
    assert layout["yaxis"]["showgrid"] is True
    assert layout["yaxis"]["gridcolor"] == theme.CHROME.border_subtle
    assert layout["xaxis"]["showgrid"] is False
    assert layout["margin"]["t"] == 36
    assert layout["legend"]["orientation"] == "h"

    static_cfg = theme.plotly_config(interactive=False)
    assert static_cfg["displayModeBar"] is False
    interactive_cfg = theme.plotly_config(interactive=True)
    assert interactive_cfg["displayModeBar"] == "hover"
    assert interactive_cfg["displaylogo"] is False


def test_v2_pages_pass_explicit_plotly_config() -> None:
    for path in _v2_page_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "plotly_chart"
            ):
                config_kw = [kw for kw in node.keywords if kw.arg == "config"]
                assert config_kw, f"{path.name}: st.plotly_chart must pass theme.plotly_config(...)"


# ---------------------------------------------------------------------------
# Item 6: Motion & Transitions
# ---------------------------------------------------------------------------


def test_motion_constraints_and_reduced_motion_support() -> None:
    assert "120ms ease-out" in theme.GLOBAL_CSS
    assert "prefers-reduced-motion: reduce" in theme.GLOBAL_CSS

    for path in _v2_ui_python_files():
        source = path.read_text(encoding="utf-8")
        for token in _BANNED_MOTION_TOKENS:
            assert token not in source, f"Banned motion token {token!r} in {path.name}"
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr in _BANNED_STREAMLIT_ANIMATIONS
                ):
                    raise AssertionError(f"Banned animation st.{node.func.attr} in {path.name}")
                for kw in node.keywords:
                    assert kw.arg != "frames", f"Plotly animation frames= banned in {path.name}"


# ---------------------------------------------------------------------------
# Item 7: Anti-Slop Banlist, CSS Budget, HTML Containment & '-' for NULL
# ---------------------------------------------------------------------------


def test_css_budget_zero_emojis_zero_em_dashes_and_html_containment() -> None:
    css_lines = theme.GLOBAL_CSS.strip().splitlines()
    assert len(css_lines) <= 30, f"GLOBAL_CSS exceeds 30-line cap ({len(css_lines)} lines)"

    for path in _v2_ui_python_files():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        # 1. Ban emojis and em-dashes across every UI string literal.
        for literal in _iter_string_literals(source):
            assert "\u2014" not in literal, f"Em-dash banned in {path.name}: {literal!r}"
            assert not _EMOJI_RE.search(literal), f"Emoji banned in {path.name}: {literal!r}"

        # 2. Enforce unsafe_allow_html allowlist.
        if path.name not in _HTML_ALLOWLIST:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "unsafe_allow_html":
                            raise AssertionError(
                                f"unsafe_allow_html banned in {path.name}; use primitives.py"
                            )

    # 3. Ban default Streamlit alert banners inside pages/*.py.
    for path in _v2_page_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _BANNED_PAGE_ALERTS
            ):
                raise AssertionError(
                    f"Use primitives.disclosure_note instead of st.{node.func.attr} in {path.name}"
                )


def test_null_placeholder_and_primitive_html_escaping() -> None:
    # 1. Verify '-' placeholder across all missing and NaN scalar inputs.
    assert primitives.fmt_value(None) == "-"
    assert primitives.fmt_value("") == "-"
    assert primitives.fmt_value("   ") == "-"
    assert primitives.fmt_value(float("nan")) == "-"
    assert primitives.fmt_value(Decimal("NaN")) == "-"
    assert primitives.fmt_value("P00533") == "P00533"

    assert primitives.fmt_number(None) == "-"
    assert primitives.fmt_number(float("nan")) == "-"
    assert primitives.fmt_number(float("inf")) == "-"
    assert primitives.fmt_number(0.8734, decimals=2) == "0.87"
    assert primitives.fmt_number(20431, decimals=0) == "20,431"
    assert primitives.fmt_number(1.25, decimals=2, suffix=" nTPM") == "1.25 nTPM"

    # 2. Verify HTML escaping protects against markup injection.
    payload = "<script>alert(1)</script>"
    kpi_html = primitives.render_kpi_strip_html(
        [primitives.KpiItem(label=payload, value="10", caption=payload, help_text=payload)]
    )
    cmp_html = primitives.render_comparison_cards_html(
        primitives.ComparisonCardData(
            eyebrow=payload, title=payload, subtitle=payload, badges=((payload, "neutral"),)
        ),
        primitives.ComparisonCardData(eyebrow="B", title="TP53", subtitle="Tumor protein"),
    )
    for html_out in (
        primitives.render_eyebrow_html(payload),
        primitives.render_bio_id_html(payload),
        primitives.render_badge_html(payload, tone="danger"),
        primitives.render_disclosure_html(payload, label=payload),
        primitives.render_tour_ribbon_html(payload, payload, payload),
        primitives.render_empty_state_html(payload, payload),
        kpi_html,
        cmp_html,
    ):
        assert "<script>" not in html_out
        assert "&lt;script&gt;" in html_out
