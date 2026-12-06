"""Protein Atlas v2: Therapeutic Target Intelligence and Druggability Workbench.

Entry point configuring wide layout, Apple cool-neutral global CSS tokens,
top-level st.navigation across the four workbench pages, dismissible 90-second
Guided Tour ribbon (inverted monochrome), and ?accession=... deep-link routing.
"""

import sys
from pathlib import Path
from typing import Any

import streamlit as st

# 1. Ensure repository root is importable when launched via streamlit run apps/ui/app.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.ui import state, theme, tour  # noqa: E402
from apps.ui.components import primitives  # noqa: E402
from apps.ui.views import ai_lab, atlas, discover, target  # noqa: E402

st.set_page_config(
    page_title="Protein Atlas: Target Intelligence Workbench",
    layout="wide",
)
theme.inject_global_css()

# 2. Register the four multipage workbench destinations with top navigation.
discover_page = st.Page(
    discover.render,
    title="Target Discovery",
    url_path="discover",
    default=True,
)
atlas_page = st.Page(
    atlas.render,
    title="Proteome Atlas",
    url_path="atlas",
)
target_page = st.Page(
    target.render,
    title="Target Deep-Dive",
    url_path="target",
)
ai_lab_page = st.Page(
    ai_lab.render,
    title="AI Lab and Releases",
    url_path="ai-lab",
)

page_registry: dict[str, Any] = {
    "discover": discover_page,
    "atlas": atlas_page,
    "target": target_page,
    "ai_lab": ai_lab_page,
}
state.register_pages(page_registry)

active_page = st.navigation(
    [discover_page, atlas_page, target_page, ai_lab_page],
    position="top",
)


def _navigate_tour_step(step_index: int) -> None:
    """Advance the Guided Tour and switch cleanly to the step's workbench page."""
    step = tour.TOUR_STEPS[step_index]
    st.session_state["tour_step"] = step_index
    st.session_state["selected_accession"] = step.accession
    dest = page_registry[step.page_key]
    if step.page_key == "target":
        st.switch_page(dest, query_params={"accession": step.accession})
    st.switch_page(dest)


def _render_tour_shell() -> None:
    """Render either the compact tour launch bar or the inverted Guided Tour ribbon."""
    step_idx = st.session_state.get("tour_step")
    if step_idx is None:
        _, btn_col = st.columns([5.6, 1.2], vertical_alignment="center")
        if btn_col.button("Take 90-Second Tour", key="tour_start_btn", width="stretch"):
            _navigate_tour_step(0)
        return

    step = tour.TOUR_STEPS[int(step_idx)]
    primitives.tour_ribbon(
        f"Guided Tour | {tour.progress_label(int(step_idx))} | {step.page_label}",
        step.title,
        step.narration,
    )
    _, col_back, col_next, col_exit = st.columns([4.2, 0.9, 1.0, 0.9])
    if not tour.is_first_step(int(step_idx)) and col_back.button(
        "Back", key="tour_back_btn", width="stretch"
    ):
        _navigate_tour_step(int(step_idx) - 1)
    next_lbl = "Finish" if tour.is_last_step(int(step_idx)) else "Next"
    if col_next.button(next_lbl, type="primary", key="tour_next_btn", width="stretch"):
        if tour.is_last_step(int(step_idx)):
            st.session_state["tour_step"] = None
            st.rerun()
        else:
            _navigate_tour_step(int(step_idx) + 1)
    if col_exit.button("Exit Tour", key="tour_exit_btn", width="stretch"):
        st.session_state["tour_step"] = None
        st.rerun()


# 3. Route root ?accession=... deep links directly to Target Deep-Dive.
url_accession = st.query_params.get("accession")
if active_page == discover_page and isinstance(url_accession, str) and url_accession.strip():
    state.open_target(url_accession.strip())

_render_tour_shell()
active_page.run()
