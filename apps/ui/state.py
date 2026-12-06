"""Shared Streamlit resource cache, session state, and cross-page navigation."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import duckdb
import streamlit as st

from apps.ui import data

DEFAULT_ACCESSION: str = "P00533"
_PAGES_KEY: str = "_atlas_nav_pages"
_ACCESSION_KEY: str = "selected_accession"


@lru_cache(maxsize=1)
def _load_local_env() -> dict[str, str]:
    """Read key=value pairs from gitignored repo-root .env.local for local dev."""
    env_path = Path(__file__).resolve().parents[2] / ".env.local"
    if not env_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        cleaned_key = key.strip()
        cleaned_val = value.strip().strip('"').strip("'")
        if cleaned_key:
            parsed[cleaned_key] = cleaned_val
    return parsed


def optional_secret(name: str) -> str | None:
    """Read an optional credential from st.secrets, process env, or .env.local."""
    try:
        value = st.secrets[name]
        return str(value) if value is not None else None
    except Exception:
        return os.environ.get(name) or _load_local_env().get(name)


@st.cache_resource(ttl="6h")
def get_conn() -> duckdb.DuckDBPyConnection:
    """Open and cache the read-only serving DuckDB connection for 6 hours."""
    return data.connect_serving(optional_secret)


def register_pages(pages: dict[str, Any]) -> None:
    """Store st.Page handles in session state for programmatic cross-page routing."""
    st.session_state[_PAGES_KEY] = pages


def current_accession() -> str:
    """Resolve the active UniProt accession from URL query params or session state."""
    from_url = st.query_params.get("accession")
    if isinstance(from_url, str) and from_url.strip():
        cleaned = from_url.strip()
        st.session_state[_ACCESSION_KEY] = cleaned
        return cleaned
    stored = st.session_state.get(_ACCESSION_KEY)
    if isinstance(stored, str) and stored.strip():
        return stored.strip()
    st.session_state[_ACCESSION_KEY] = DEFAULT_ACCESSION
    return DEFAULT_ACCESSION


def open_target(accession: str) -> None:
    """Navigate to Page 3 Target Deep-Dive for the requested UniProt accession."""
    cleaned = accession.strip()
    st.session_state[_ACCESSION_KEY] = cleaned
    raw_pages = st.session_state.get(_PAGES_KEY)
    if isinstance(raw_pages, dict):
        pages = cast(dict[str, Any], raw_pages)
        if "target" in pages:
            st.switch_page(pages["target"], query_params={"accession": cleaned})
    st.query_params["accession"] = cleaned
    st.rerun()
