"""Page 3: Target Deep-Dive (full scientific dossier for a single protein).

Placeholder shell wired for Checkpoint 1 deep-link verification (?accession=...);
full 4-tab scientific dossier and 3D AlphaFold viewer will be built in Checkpoint 3.
"""

import streamlit as st

from apps.ui import data, state
from apps.ui.components import primitives


def render() -> None:
    """Render the Target Deep-Dive page shell with live accession resolution."""
    accession = state.current_accession()
    st.query_params["accession"] = accession
    card = data.fetch_story_card(state.get_conn(), accession)
    gene = primitives.fmt_value(card.get("gene_symbol")) if card else accession
    name = primitives.fmt_value(card.get("protein_name")) if card else "Unknown target"
    primitives.page_header(
        "Target Deep-Dive",
        f"{gene} ({accession})",
        name,
        badges=[(accession, "neutral")],
    )
    primitives.empty_state(
        "Checkpoint 3 in progress",
        (
            "Deep-link routing is active for this target. The 4-tab dossier "
            "(3D AlphaFold structure, 8-channel evidence, faceted ChEMBL "
            "pharmacology, and HPA/STRING panels) will be built in Checkpoint 3."
        ),
    )
