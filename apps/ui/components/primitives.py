"""Reusable UI primitives enforcing the locked Protein Atlas v2 design contract.

Every HTML fragment escapes user and database strings via ``html.escape`` and
pulls colors exclusively from ``apps.ui.theme``. Pages compose these functions
instead of writing raw HTML or default Streamlit alert banners.
"""

import html
import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

import streamlit as st

from apps.ui import theme

NULL_PLACEHOLDER: str = "-"

BadgeTone = Literal["danger", "caution", "clinical", "neutral"]

_BADGE_STYLES: dict[BadgeTone, tuple[str, str]] = {
    "danger": (theme.SEMANTIC.badge_danger_bg, theme.SEMANTIC.badge_danger_ink),
    "caution": (theme.SEMANTIC.badge_caution_bg, theme.SEMANTIC.badge_caution_ink),
    "clinical": (theme.SEMANTIC.badge_clinical_bg, theme.SEMANTIC.badge_clinical_ink),
    "neutral": (theme.SEMANTIC.badge_neutral_bg, theme.SEMANTIC.badge_neutral_ink),
}


@dataclass(frozen=True)
class KpiItem:
    """Single KPI tile rendered inside a horizontal KPI strip."""

    label: str
    value: str
    caption: str | None = None
    help_text: str | None = None
    is_mono: bool = False


@dataclass(frozen=True)
class ComparisonCardData:
    """Structured content for one equal-height candidate comparison header card."""

    eyebrow: str
    title: str
    subtitle: str
    badges: tuple[tuple[str, BadgeTone], ...] = ()


def fmt_value(value: Any, *, default: str = NULL_PLACEHOLDER) -> str:
    """Format any scalar for display, mapping None, NaN, and blank strings to '-'."""
    if value is None:
        return default
    if isinstance(value, float) and math.isnan(value):
        return default
    if isinstance(value, Decimal) and value.is_nan():
        return default
    text = str(value).strip()
    return text if text else default


def fmt_number(
    value: float | int | Decimal | None,
    *,
    decimals: int = 2,
    suffix: str = "",
    default: str = NULL_PLACEHOLDER,
) -> str:
    """Format a numeric metric with fixed precision, mapping None or NaN to '-'."""
    if value is None:
        return default
    numeric = float(value)
    if math.isnan(numeric) or math.isinf(numeric):
        return default
    if decimals == 0:
        return f"{round(numeric):,}{suffix}"
    return f"{numeric:,.{decimals}f}{suffix}"


def render_eyebrow_html(text: str) -> str:
    """Return HTML for an uppercase 11px muted section eyebrow."""
    return f'<div class="atlas-eyebrow">{html.escape(text)}</div>'


def render_bio_id_html(identifier: str) -> str:
    """Return monospace HTML for a UniProt, ChEMBL, EFO, Pfam, or HGVS ID."""
    return f'<span class="atlas-mono">{html.escape(fmt_value(identifier))}</span>'


def render_badge_html(label: str, *, tone: BadgeTone = "neutral") -> str:
    """Return pill-badge HTML colored from the locked semantic badge tokens."""
    bg_hex, ink_hex = _BADGE_STYLES[tone]
    safe_label = html.escape(label)
    return (
        f'<span class="atlas-badge" style="background:{bg_hex}; color:{ink_hex};">'
        f"{safe_label}</span>"
    )


def render_disclosure_html(text: str, *, label: str | None = None) -> str:
    """Return quiet tonal scientific caveat HTML (replaces st.info and st.warning)."""
    parts: list[str] = []
    if label:
        parts.append(f'<div class="atlas-eyebrow">{html.escape(label)}</div>')
    parts.append(f"<div>{html.escape(text)}</div>")
    return f'<div class="atlas-disclosure">{"".join(parts)}</div>'


def render_tour_ribbon_html(step_label: str, headline: str, body: str) -> str:
    """Return inverted monochrome ribbon HTML reserved strictly for Guided Tour."""
    safe_step = html.escape(step_label)
    safe_headline = html.escape(headline)
    safe_body = html.escape(body)
    return (
        '<div class="atlas-tour">'
        f'<div class="atlas-tour-step">{safe_step}</div>'
        f'<div style="font-size:15px; font-weight:600; margin-bottom:4px;">{safe_headline}</div>'
        f'<div style="font-size:13px; color:{theme.CHROME.tour_muted};">{safe_body}</div>'
        "</div>"
    )


def render_kpi_strip_html(items: Sequence[KpiItem]) -> str:
    """Return horizontal tonal KPI strip HTML enforcing the <= 5 KPI ceiling."""
    # 1. Enforce the 1-to-5 KPI density guardrail deterministically.
    if not items:
        raise ValueError("kpi_strip requires at least 1 KpiItem.")
    if len(items) > theme.SPACING.max_kpi_count:
        raise ValueError(
            f"kpi_strip accepts at most {theme.SPACING.max_kpi_count} items (got {len(items)})."
        )

    # 2. Build each tonal KPI card with escaped labels, optional '?' tooltip, and tabular-nums.
    cards: list[str] = []
    for item in items:
        value_cls = "atlas-kpi-value atlas-mono" if item.is_mono else "atlas-kpi-value"
        help_html = ""
        if item.help_text:
            safe_help = html.escape(item.help_text)
            help_html = (
                f'<span class="atlas-help" tabindex="0" title="{safe_help}" '
                f'aria-label="{safe_help}">?'
                f'<span class="atlas-tooltip">{safe_help}</span></span>'
            )
        caption_html = (
            f'<div class="atlas-kpi-caption">{html.escape(item.caption)}</div>'
            if item.caption
            else ""
        )
        cards.append(
            '<div class="atlas-kpi-card">'
            '<div class="atlas-kpi-head">'
            f'<div class="atlas-eyebrow" style="margin:0;">{html.escape(item.label)}</div>'
            f"{help_html}"
            "</div>"
            f'<div class="{value_cls}">{html.escape(fmt_value(item.value))}</div>'
            f"{caption_html}"
            "</div>"
        )
    return f'<div class="atlas-kpi-grid">{"".join(cards)}</div>'


def render_comparison_cards_html(card_a: ComparisonCardData, card_b: ComparisonCardData) -> str:
    """Return equal-height side-by-side comparison cards inside a 2-column CSS grid."""
    rendered: list[str] = []
    for card in (card_a, card_b):
        badges_html = "".join(render_badge_html(label, tone=tone) for label, tone in card.badges)
        rendered.append(
            '<div class="atlas-cmp-card">'
            "<div>"
            f'<div class="atlas-eyebrow">{html.escape(card.eyebrow)}</div>'
            f'<div style="font-size:18px; font-weight:600; color:{theme.CHROME.ink_primary}; '
            f'letter-spacing:-0.015em; margin:2px 0 4px 0;">{html.escape(card.title)}</div>'
            f'<div style="font-size:12.5px; color:{theme.CHROME.ink_muted}; line-height:1.4;">'
            f"{html.escape(card.subtitle)}</div>"
            "</div>"
            f'<div style="display:flex; flex-wrap:wrap; gap:6px 0;">{badges_html}</div>'
            "</div>"
        )
    return f'<div class="atlas-cmp-grid">{"".join(rendered)}</div>'


def render_empty_state_html(title: str, detail: str) -> str:
    """Return a clean tonal empty-state panel with zero marketing filler."""
    return (
        '<div class="atlas-tile">'
        f'<div style="font-size:15px; font-weight:600; color:{theme.CHROME.ink_primary};">'
        f"{html.escape(title)}</div>"
        f'<div style="font-size:13px; color:{theme.CHROME.ink_muted}; margin-top:4px;">'
        f"{html.escape(detail)}</div>"
        "</div>"
    )


def section_eyebrow(text: str) -> None:
    """Render an uppercase 11px muted section eyebrow."""
    st.markdown(render_eyebrow_html(text), unsafe_allow_html=True)


def status_badge(label: str, *, tone: BadgeTone = "neutral") -> None:
    """Render a single semantic pill badge."""
    st.markdown(render_badge_html(label, tone=tone), unsafe_allow_html=True)


def badge_row(badges: Sequence[tuple[str, BadgeTone]]) -> None:
    """Render a horizontal row of semantic pill badges."""
    if not badges:
        return
    markup = "".join(render_badge_html(label, tone=tone) for label, tone in badges)
    st.markdown(f'<div style="margin:6px 0 8px 0;">{markup}</div>', unsafe_allow_html=True)


def disclosure_note(text: str, *, label: str | None = None) -> None:
    """Render a quiet scientific disclosure note."""
    st.markdown(render_disclosure_html(text, label=label), unsafe_allow_html=True)


def tour_ribbon(step_label: str, headline: str, body: str) -> None:
    """Render the inverted monochrome Guided Tour ribbon."""
    st.markdown(render_tour_ribbon_html(step_label, headline, body), unsafe_allow_html=True)


def kpi_strip(items: Sequence[KpiItem]) -> None:
    """Render a horizontal tonal KPI strip (1 to 5 KPIs)."""
    st.markdown(render_kpi_strip_html(items), unsafe_allow_html=True)


def comparison_pair_cards(card_a: ComparisonCardData, card_b: ComparisonCardData) -> None:
    """Render two equal-height tonal comparison header cards side by side."""
    st.markdown(render_comparison_cards_html(card_a, card_b), unsafe_allow_html=True)


def page_header(
    eyebrow: str,
    title: str,
    subtitle: str | None = None,
    *,
    badges: Sequence[tuple[str, BadgeTone]] = (),
) -> None:
    """Render a uniform Apple-aligned page header with eyebrow, H1, and optional badges."""
    section_eyebrow(eyebrow)
    st.title(title)
    if subtitle:
        st.caption(subtitle)
    if badges:
        badge_row(badges)


def empty_state(title: str, detail: str) -> None:
    """Render a clean tonal empty state."""
    st.markdown(render_empty_state_html(title, detail), unsafe_allow_html=True)
