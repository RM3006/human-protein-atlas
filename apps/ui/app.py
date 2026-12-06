"""Protein Atlas v2: Therapeutic Target Intelligence and Druggability Workbench.

Entry point configuring wide layout, Apple cool-neutral global CSS tokens,
top-level st.navigation across the four workbench pages, and backward-compatible
?accession=... deep-link routing into Target Deep-Dive.
"""

import sys
from pathlib import Path

import streamlit as st

# 1. Ensure repository root is importable when launched via streamlit run apps/ui/app.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.ui import state, theme  # noqa: E402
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

page_registry = {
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

# 3. Route root ?accession=... deep links directly to Target Deep-Dive.
url_accession = st.query_params.get("accession")
if active_page == discover_page and isinstance(url_accession, str) and url_accession.strip():
    state.open_target(url_accession.strip())

active_page.run()
