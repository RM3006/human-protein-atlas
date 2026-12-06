"""Page 3: Target Deep-Dive (Full Scientific Dossier for a Single Protein).

Persistent header with UniProt function_raw primary + collapsed 93%-audited AI summary
and true uncapped KPI strip (<= 5 KPIs), followed by strictly isolated 4-tab dossier:
Tab 1: Structure & Variants (3D AlphaFold pLDDT/ClinVar, 1D LLR track, precursor ref)
Tab 2: Disease & Evidence (Separated 8-channel evidence breakdown + full disease table)
Tab 3: Pharmacology & Safety (Withdrawn/black-box alerts, faceted ChEMBL, safety table)
Tab 4: Expression & Network (HPA bulk mRNA nTPM with 1.0 floor + STRING physical toggle)
"""

import math
from collections.abc import Mapping, Sequence
from typing import Any

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import streamlit as st

from apps.ui import data, state, theme
from apps.ui.components import primitives, structure_3d

_QUICK_TARGETS: tuple[tuple[str, str], ...] = (
    ("EGFR (P00533)", "P00533"),
    ("TP53 (P04637)", "P04637"),
    ("DRD2 (P14416)", "P14416"),
    ("KRAS (P01116)", "P01116"),
    ("BRCA2 (P51587)", "P51587"),
    ("INS (P01308)", "P01308"),
)

_AA_MW: dict[str, float] = {
    "A": 89.09,
    "R": 174.20,
    "N": 132.12,
    "D": 133.10,
    "C": 121.16,
    "E": 147.13,
    "Q": 146.15,
    "G": 75.07,
    "H": 155.16,
    "I": 131.17,
    "L": 131.17,
    "K": 146.19,
    "M": 149.21,
    "F": 165.19,
    "P": 115.13,
    "S": 105.09,
    "T": 119.12,
    "W": 204.23,
    "Y": 181.19,
    "V": 117.15,
}
_KYTE_DOOLITTLE: dict[str, float] = {
    "A": 1.8,
    "R": -4.5,
    "N": -3.5,
    "D": -3.5,
    "C": 2.5,
    "E": -3.5,
    "Q": -3.5,
    "G": -0.4,
    "H": -3.2,
    "I": 4.5,
    "L": 3.8,
    "K": -3.9,
    "M": 1.9,
    "F": 2.8,
    "P": -1.6,
    "S": -0.8,
    "T": -0.7,
    "W": -0.9,
    "Y": -1.3,
    "V": 4.2,
}

_EVIDENCE_CHANNELS: tuple[tuple[str, str], ...] = (
    ("genetic_score", "Human Germline Genetics"),
    ("somatic_score", "Somatic Cancer Genetics"),
    ("known_drug_score", "Known Clinical Drugs"),
    ("functional_score", "Functional CRISPR / Screen"),
    ("pathway_score", "Reactome Pathway"),
    ("animal_model_score", "Animal Models (IMPC)"),
    ("rna_score", "Bulk RNA Expression"),
    ("literature_score", "Text-Mined Literature"),
)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_profile(accession: str) -> dict[str, Any] | None:
    return data.fetch_target_profile_v2(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_variants(accession: str, min_stars: int) -> list[dict[str, Any]]:
    return data.fetch_target_variants(state.get_conn(), accession, min_stars=min_stars)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_diseases(accession: str) -> list[dict[str, Any]]:
    return data.fetch_target_disease_evidence(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_drugs(accession: str) -> list[dict[str, Any]]:
    return data.fetch_target_drugs(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_bioactivity(
    accession: str,
    include_probes: bool,
    standard_type: str | None,
    assay_type: str | None,
) -> list[dict[str, Any]]:
    return data.fetch_target_bioactivity(
        state.get_conn(),
        accession,
        include_probes=include_probes,
        standard_type=standard_type,
        assay_type=assay_type,
    )


@st.cache_data(ttl="6h", show_spinner=False)
def _load_safety(accession: str) -> list[dict[str, Any]]:
    return data.fetch_target_safety(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_tissues(accession: str) -> list[dict[str, Any]]:
    return data.fetch_target_tissues(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_interactions(accession: str, physical_only: bool, min_score: int) -> list[dict[str, Any]]:
    return data.fetch_target_interactions_v2(
        state.get_conn(),
        accession,
        physical_only=physical_only,
        min_score=min_score,
    )


@st.cache_data(ttl="6h", show_spinner=False)
def _load_composition(accession: str) -> list[dict[str, Any]]:
    return data.fetch_composition(state.get_conn(), accession)


@st.cache_data(ttl="6h", show_spinner=False)
def _load_search_hits(query: str) -> list[dict[str, Any]]:
    return data.search_proteins(state.get_conn(), query)


def compute_precursor_biophysics(sequence: str) -> dict[str, float]:
    """Compute molecular weight (kDa), gravy hydropathy, and approximate pI."""
    seq = "".join(ch for ch in sequence.upper() if ch in _AA_MW)
    if not seq:
        return {"mw_kda": 0.0, "gravy": 0.0, "pi": 7.0}
    mw_da = sum(_AA_MW[ch] for ch in seq) - 18.015 * max(0, len(seq) - 1)
    gravy = sum(_KYTE_DOOLITTLE[ch] for ch in seq) / len(seq)

    # 1. Solve net charge = 0 via bisection over pH [0, 14] for theoretical pI.
    n_k, n_r, n_h = seq.count("K"), seq.count("R"), seq.count("H")
    n_d, n_e, n_c, n_y = seq.count("D"), seq.count("E"), seq.count("C"), seq.count("Y")

    def _net_charge(ph: float) -> float:
        pos = (
            1.0 / (1.0 + 10.0 ** (ph - 9.69))
            + n_k / (1.0 + 10.0 ** (ph - 10.5))
            + n_r / (1.0 + 10.0 ** (ph - 12.4))
            + n_h / (1.0 + 10.0 ** (ph - 6.0))
        )
        neg = (
            1.0 / (1.0 + 10.0 ** (2.34 - ph))
            + n_d / (1.0 + 10.0 ** (3.9 - ph))
            + n_e / (1.0 + 10.0 ** (4.3 - ph))
            + n_c / (1.0 + 10.0 ** (8.3 - ph))
            + n_y / (1.0 + 10.0 ** (10.1 - ph))
        )
        return pos - neg

    lo, hi = 0.0, 14.0
    for _ in range(32):
        mid = (lo + hi) / 2.0
        if _net_charge(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    return {
        "mw_kda": round(mw_da / 1000.0, 2),
        "gravy": round(gravy, 2),
        "pi": round((lo + hi) / 2.0, 2),
    }


def build_variant_track_chart(
    variants: Sequence[Mapping[str, Any]], sequence_length: int
) -> go.Figure:
    """Build 1D primary sequence track plotting ClinVar variants vs. ESM-2 LLR."""
    fig = go.Figure()
    for label, name, color in (
        ("benign", "ClinVar Benign / Likely Benign", theme.CLINVAR_BENIGN_COLOR),
        ("pathogenic", "ClinVar Pathogenic / Likely Pathogenic", theme.SEMANTIC.clinvar_pathogenic),
    ):
        pts = [
            v
            for v in variants
            if v.get("clinical_label") == label and v.get("esm2_llr") is not None
        ]
        if not pts:
            continue
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name=f"{name} ({len(pts)})",
                x=[int(v["protein_pos"]) for v in pts],
                y=[float(v["esm2_llr"]) for v in pts],
                mode="markers",
                customdata=[
                    [
                        primitives.fmt_value(v.get("hgvs_p")),
                        int(v["protein_pos"]),
                        primitives.fmt_number(v.get("esm2_llr"), decimals=2),
                        int(v.get("review_stars") or 0),
                        primitives.fmt_value(v.get("phenotype_list"))[:90],
                    ]
                    for v in pts
                ],
                marker={"size": 7.5, "color": color, "opacity": 0.85},
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (pos %{customdata[1]})<br>"
                    "ESM-2 LLR: %{customdata[2]} | Review Stars: %{customdata[3]}<br>"
                    "Phenotype: %{customdata[4]}<extra></extra>"
                ),
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=310,
        legend_mode="top",
        grid_axis="y",
        x_title=f"Amino-Acid Residue Position (1 to {sequence_length:,})",
        y_title="ESM-2 LLR (negative = deleterious)",
    )
    fig.update_xaxes(range=[1, max(sequence_length, 10)])  # pyright: ignore[reportUnknownMemberType]
    theme.add_reference_line(fig, axis="y", value=0.0, label="Neutral (0.0)")
    return fig


def build_evidence_channel_chart(disease_row: Mapping[str, Any]) -> go.Figure:
    """Build separated 8-channel Open Targets evidence breakdown chart."""
    channels = list(reversed(_EVIDENCE_CHANNELS))
    names = [label for _, label in channels]
    vals = [float(disease_row.get(col) or 0.0) for col, _ in channels]
    display_vals = [primitives.fmt_number(disease_row.get(col), decimals=3) for col, _ in channels]
    colors = [theme.EVIDENCE_CHANNEL_COLORS[col] for col, _ in channels]

    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            y=names,
            x=vals,
            orientation="h",
            customdata=display_vals,
            marker_color=colors,
            hovertemplate="<b>%{y}</b><br>Channel Score: %{customdata}<extra></extra>",
        )
    )
    theme.apply_editorial_layout(
        fig,
        height=320,
        legend_mode="none",
        grid_axis="x",
        x_title="Open Targets Direct Channel Score (0 to 1)",
    )
    fig.update_xaxes(range=[0.0, 1.05])  # pyright: ignore[reportUnknownMemberType]
    return fig


def build_bioactivity_chart(rows: Sequence[Mapping[str, Any]]) -> go.Figure:
    """Build potency vs. selectivity scatter for ChEMBL compounds."""
    fig = go.Figure()
    for is_clin, name, color in (
        (False, "Chemical Probe (assay_count >= 2)", theme.CHROME.ink_primary),
        (True, "Clinical Drug", theme.SEMANTIC.drug),
    ):
        pts = [
            r
            for r in rows
            if bool(r.get("is_clinical_drug")) is is_clin and r.get("median_pchembl") is not None
        ]
        if not pts:
            continue
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name=f"{name} ({len(pts)})",
                x=[int(r.get("n_active_targets") or 1) for r in pts],
                y=[float(r["median_pchembl"]) for r in pts],
                mode="markers",
                customdata=[
                    [
                        primitives.fmt_value(r.get("drug_name") or r.get("chembl_id")),
                        str(r["chembl_id"]),
                        f"{r['standard_type']} ({r['assay_type']})",
                        primitives.fmt_number(r.get("median_pchembl"), decimals=2),
                        primitives.fmt_number(r.get("median_value_nm"), decimals=1),
                        int(r.get("assay_count") or 0),
                        int(r.get("n_active_targets") or 1),
                    ]
                    for r in pts
                ],
                marker={"size": 9 if is_clin else 7, "color": color, "opacity": 0.85},
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "Endpoint: %{customdata[2]} | pChEMBL: %{customdata[3]} "
                    "(%{customdata[4]} nM)<br>"
                    "Assays: %{customdata[5]} | Active Targets (<=1 uM): %{customdata[6]}"
                    "<extra></extra>"
                ),
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=320,
        legend_mode="top",
        grid_axis="both",
        x_title="Active Human Targets at <= 1 uM (lower = more selective)",
        y_title="Median Potency (pChEMBL; higher = more potent)",
    )
    theme.add_reference_line(fig, axis="y", value=6.0, label="1 uM (pChEMBL 6.0)")
    return fig


def build_tissue_expression_chart(
    tissues: Sequence[Mapping[str, Any]], *, top_n: int = 20
) -> go.Figure:
    """Build monochrome HPA bulk mRNA (nTPM) bar chart with 1.0 nTPM floor."""
    subset = list(tissues[:top_n])
    subset.reverse()

    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            y=[str(r["tissue_name"]) for r in subset],
            x=[float(r.get("ntpm") or 0.0) for r in subset],
            orientation="h",
            marker_color=theme.CHROME.ink_primary,
            hovertemplate="<b>%{y}</b><br>Consensus RNA: %{x:,.1f} nTPM<extra></extra>",
        )
    )
    theme.apply_editorial_layout(
        fig,
        height=400,
        legend_mode="none",
        grid_axis="x",
        x_title="HPA Consensus Bulk mRNA Expression (nTPM)",
    )
    fig.update_xaxes(rangemode="tozero")  # pyright: ignore[reportUnknownMemberType]
    theme.add_reference_line(
        fig, axis="x", value=1.0, label="Detection floor (1.0 nTPM)", position="bottom right"
    )
    return fig


def build_ppi_network_chart(center_label: str, partners: Sequence[Mapping[str, Any]]) -> go.Figure:
    """Build radial STRING ego-network strictly using Slate Blue for protein partners."""
    fig = go.Figure()
    n = len(partners)
    if n > 0:
        radius = 1.0
        xs: list[float] = []
        ys: list[float] = []
        for idx, partner in enumerate(partners):
            angle = -math.pi / 2.0 + (2.0 * math.pi * idx / n)
            px = radius * math.cos(angle)
            py = radius * math.sin(angle)
            xs.append(px)
            ys.append(py)
            is_phys = bool(partner.get("is_physical_interaction"))
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scatter(
                    x=[0.0, px],
                    y=[0.0, py],
                    mode="lines",
                    line={
                        "color": theme.CHROME.ink_secondary
                        if is_phys
                        else theme.CHROME.border_subtle,
                        "width": 2.0 if is_phys else 1.1,
                        "dash": "solid" if is_phys else "dot",
                    },
                    hoverinfo="skip",
                    showlegend=False,
                )
            )
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name="STRING Partner",
                x=xs,
                y=ys,
                mode="markers+text",
                text=[
                    primitives.fmt_value(p.get("gene_symbol") or p["uniprot_accession"])
                    for p in partners
                ],
                textposition=["top center" if y >= 0.0 else "bottom center" for y in ys],
                textfont={"size": 10, "color": theme.CHROME.ink_primary},
                customdata=[
                    [
                        primitives.fmt_value(p.get("gene_symbol")),
                        str(p["uniprot_accession"]),
                        primitives.fmt_value(p.get("protein_name")),
                        int(p.get("combined_score") or 0),
                        primitives.fmt_number(p.get("physical_score"), decimals=0),
                        "Physical + Functional"
                        if p.get("is_physical_interaction")
                        else "Functional only",
                    ]
                    for p in partners
                ],
                marker={
                    "size": [
                        12 + (int(p.get("combined_score") or 700) - 700) / 30.0 for p in partners
                    ],
                    "color": theme.SEMANTIC.protein,
                    "opacity": 0.9,
                    "line": {"width": 1.2, "color": theme.CHROME.canvas_bg},
                },
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "%{customdata[2]}<br>"
                    "Combined Score: %{customdata[3]} | Physical Score: %{customdata[4]}<br>"
                    "Edge Type: %{customdata[5]}<extra></extra>"
                ),
            )
        )

    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Scatter(
            name=center_label,
            x=[0.0],
            y=[0.0],
            mode="markers+text",
            text=[center_label],
            textposition="middle center",
            textfont={"size": 11, "color": theme.CHROME.canvas_bg},
            marker={"size": 38, "color": theme.CHROME.ink_primary},
            hovertemplate=f"<b>{center_label}</b> (Selected target)<extra></extra>",
            showlegend=False,
        )
    )
    theme.apply_editorial_layout(fig, height=400, legend_mode="none", grid_axis="none")
    fig.update_xaxes(visible=False, scaleanchor="y", scaleratio=1)  # pyright: ignore[reportUnknownMemberType]
    fig.update_yaxes(visible=False)  # pyright: ignore[reportUnknownMemberType]
    return fig


def _render_target_switcher(current_acc: str) -> None:
    """Render a compact 1-row target switcher bar on a darker tonal tray."""
    with st.container(key="atlas_filter_bar"):
        c_search, c_match, c_quick, c_go = st.columns(
            [2.0, 2.6, 1.8, 1.0], vertical_alignment="bottom"
        )
        with c_search:
            query = st.text_input(
                "Switch Human Protein",
                placeholder="Type gene, UniProt ID, or name...",
                key="target_switch_query",
            )
        hits = _load_search_hits(query.strip()) if query.strip() else []
        with c_match:
            if hits:
                hit_labels = [
                    f"{primitives.fmt_value(h.get('gene_symbol'))} ({h['uniprot_accession']}) | "
                    f"{primitives.fmt_value(h.get('protein_name'))}"
                    for h in hits
                ]
                chosen_hit = st.selectbox(
                    "Search Results",
                    options=hit_labels,
                    index=0,
                    key="target_switch_hit",
                )
                target_to_open: str | None = str(
                    hits[hit_labels.index(chosen_hit)]["uniprot_accession"]
                )
            else:
                st.selectbox(
                    "Search Results",
                    options=[f"Active target: {current_acc}"],
                    index=0,
                    disabled=True,
                    key="target_switch_empty",
                )
                target_to_open = None
        with c_quick:
            quick_labels = ["Jump to iconic target...", *[lbl for lbl, _ in _QUICK_TARGETS]]
            quick_pick = st.selectbox(
                "Iconic Examples",
                options=quick_labels,
                index=0,
                key="target_quick_pick",
            )
            quick_map = dict(_QUICK_TARGETS)
            if quick_pick in quick_map:
                target_to_open = quick_map[quick_pick]
        with c_go:
            if (
                st.button(
                    "Load Target",
                    type="primary",
                    key="target_switch_go",
                    disabled=target_to_open is None or target_to_open == current_acc,
                    width="stretch",
                )
                and target_to_open
            ):
                state.open_target(target_to_open)


@st.fragment
def _render_tab_structure_variants(profile: Mapping[str, Any]) -> None:
    """Tab 1: Strictly isolated AlphaFold 3D pLDDT / ClinVar viewer and 1D LLR track."""
    acc = str(profile["uniprot_accession"])
    seq_len = int(profile.get("sequence_length") or 0)

    c_left, c_right = st.columns([1.05, 1.0], gap="large", vertical_alignment="top")
    with c_left:
        sh_l, sh_r = st.columns([1.2, 1.8], vertical_alignment="bottom")
        with sh_l:
            primitives.section_eyebrow("3D AlphaFold Structure")
        with sh_r:
            color_choice = st.segmented_control(
                "3D Color Mode",
                options=("pLDDT Confidence", "ClinVar Variants"),
                default="pLDDT Confidence",
                key=f"t3d_color_{acc}",
                label_visibility="collapsed",
            )
        star_choice = st.segmented_control(
            "ClinVar Review Confidence",
            options=("1+ Stars (Default)", "2+ Stars", "All"),
            default="1+ Stars (Default)",
            key=f"t3d_stars_{acc}",
            help="Filter ClinVar missense variants by minimum assertion review star rating.",
        )
        min_stars = (
            2 if star_choice == "2+ Stars" else (1 if star_choice == "1+ Stars (Default)" else 0)
        )
        variants = _load_variants(acc, min_stars)
        path_pos = [
            int(v["protein_pos"]) for v in variants if v.get("clinical_label") == "pathogenic"
        ]
        ben_pos = [int(v["protein_pos"]) for v in variants if v.get("clinical_label") == "benign"]
        mode: structure_3d.ColorMode = "clinvar" if color_choice == "ClinVar Variants" else "plddt"

        structure_3d.render_structure_viewer(
            acc,
            color_mode=mode,
            pathogenic_positions=path_pos,
            benign_positions=ben_pos,
            height=410,
        )
        if mode == "plddt":
            st.caption(
                "AlphaFold 4-band pLDDT: Dark blue (>90 very high), Light blue (70-90 confident), "
                "Yellow (50-70 low), Orange (<50 very low / disordered)."
            )
        else:
            st.caption(
                f"ClinVar GRCh38 missense overlay (stars >= {min_stars}): "
                f"Crimson spheres = Pathogenic ({len(set(path_pos))} sites), "
                f"Blue spheres = Benign ({len(set(ben_pos))} sites)."
            )

    with c_right:
        primitives.section_eyebrow("1D ClinVar + ESM-2 LLR Track")
        st.caption(
            "Zero-shot ESM-2 masked-marginal log-likelihood ratio across residue positions "
            "(more negative indicates stronger evolutionary intolerance)."
        )
        if variants and any(v.get("esm2_llr") is not None for v in variants):
            st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
                build_variant_track_chart(variants, seq_len),
                width="stretch",
                config=theme.plotly_config(interactive=True),
            )
        else:
            primitives.empty_state(
                "No scored ClinVar missense variants at this review-star threshold",
                (
                    "Lower the review star filter or inspect a curated clinical disease "
                    "gene such as EGFR, TP53, or BRCA2."
                ),
            )

        primitives.section_eyebrow("Top Deleterious Missense Hotspots")
        if variants:
            var_rows = [
                {
                    "HGVS": primitives.fmt_value(v.get("hgvs_p")),
                    "Pos": int(v["protein_pos"]),
                    "Label": str(v["clinical_label"]).title(),
                    "Stars": int(v.get("review_stars") or 0),
                    "ESM-2 LLR": v.get("esm2_llr"),
                    "Phenotype": primitives.fmt_value(v.get("phenotype_list")),
                }
                for v in variants[:200]
            ]
            st.dataframe(
                var_rows,
                hide_index=True,
                height=240,
                width="stretch",
                column_config={
                    "ESM-2 LLR": st.column_config.NumberColumn("ESM-2 LLR", format="%.2f"),
                },
            )

    with st.expander(
        "Precursor Biophysical Reference (MW, pI, Hydropathy, AA Composition)", expanded=False
    ):
        seq = str(profile.get("sequence") or "")
        bio = compute_precursor_biophysics(seq)
        st.caption(
            f"Precursor polypeptide ({seq_len:,} aa): MW {bio['mw_kda']:.2f} kDa | "
            f"Theoretical pI {bio['pi']:.2f} | Kyte-Doolittle GRAVY {bio['gravy']:.2f}. "
            "Computed on the unprocessed UniProt precursor sequence (includes signal peptides)."
        )
        comp = _load_composition(acc)
        if comp:
            comp_rows = [
                {
                    "AA": r["amino_acid_code"],
                    "Name": r["name"],
                    "Category": r["category"],
                    "Count": int(r["count"]),
                    "% of Sequence": float(r["pct_of_sequence"]),
                }
                for r in comp
            ]
            st.dataframe(
                comp_rows,
                hide_index=True,
                height=260,
                width="stretch",
                column_config={
                    "% of Sequence": st.column_config.NumberColumn(
                        "% of Sequence", format="%.2f%%"
                    ),
                },
            )

    primitives.disclosure_note(
        "AlphaFold DB displays predicted apo monomer structures of the full UniProt precursor "
        "sequence. pLDDT reflects local structural confidence, NOT binding-pocket druggability "
        "or holo conformational states. Refer to the experimental PDB structure count above for "
        "ligand-bound crystal or cryo-EM complexes.",
        label="Structural Biology Caveat",
    )


@st.fragment
def _render_tab_disease_evidence(profile: Mapping[str, Any]) -> None:
    """Tab 2: Separated 8-channel Open Targets evidence breakdown and full disease table."""
    acc = str(profile["uniprot_accession"])
    diseases = _load_diseases(acc)
    if not diseases:
        primitives.empty_state(
            "No direct Open Targets disease associations above 0.10",
            (
                "This protein currently has zero direct target-disease associations "
                "clearing the 0.10 score floor."
            ),
        )
        return

    disease_labels = [
        (
            f"{d['disease_name']} ({d['efo_id']}) | "
            f"Overall {primitives.fmt_number(d.get('overall_score'), decimals=2)}"
        )
        for d in diseases
    ]
    selected_lbl = st.selectbox(
        "Inspect 8-Channel Evidence Breakdown for Disease",
        options=disease_labels,
        index=0,
        key=f"tdis_pick_{acc}",
    )
    selected_row = diseases[disease_labels.index(selected_lbl)]

    primitives.section_eyebrow("8-Channel Evidence Breakdown")
    st.caption(
        "Dark charcoal = human causal genetics (germline/somatic), Emerald = known clinical drugs, "
        "Medium gray = functional/pathway, Light gray = correlative/literature."
    )
    st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
        build_evidence_channel_chart(selected_row),
        width="stretch",
        config=theme.plotly_config(interactive=False),
    )

    primitives.section_eyebrow(f"All Direct Disease Associations ({len(diseases):,} shown)")
    dis_rows = [
        {
            "Disease": primitives.fmt_value(d.get("disease_name")),
            "EFO ID": str(d["efo_id"]),
            "Therapeutic Area": primitives.fmt_value(d.get("therapeutic_area")),
            "Overall": d.get("overall_score"),
            "Germline": d.get("genetic_score"),
            "Somatic": d.get("somatic_score"),
            "Known Drug": d.get("known_drug_score"),
            "Functional": d.get("functional_score"),
            "Pathway": d.get("pathway_score"),
            "Animal": d.get("animal_model_score"),
            "RNA": d.get("rna_score"),
            "Literature": d.get("literature_score"),
        }
        for d in diseases
    ]
    st.dataframe(
        dis_rows,
        hide_index=True,
        height=theme.SPACING.table_height_px,
        width="stretch",
        column_config={
            col: st.column_config.NumberColumn(col, format="%.2f")
            for col in (
                "Overall",
                "Germline",
                "Somatic",
                "Known Drug",
                "Functional",
                "Pathway",
                "Animal",
                "RNA",
                "Literature",
            )
        },
    )


@st.fragment
def _render_tab_pharmacology_safety(profile: Mapping[str, Any]) -> None:
    """Tab 3: Clinical drugs, faceted ChEMBL bioactivity, and Open Targets safety table."""
    acc = str(profile["uniprot_accession"])
    drugs = _load_drugs(acc)
    safety_rows = _load_safety(acc)

    # 1. Surface withdrawn and black-box warning badges prominently at the top of Tab 3.
    warn_badges: list[tuple[str, primitives.BadgeTone]] = []
    n_withdrawn = sum(1 for d in drugs if bool(d.get("has_been_withdrawn")))
    n_blackbox = sum(1 for d in drugs if bool(d.get("has_black_box_warning")))
    if n_withdrawn > 0:
        warn_badges.append((f"{n_withdrawn} Withdrawn Drug(s)", "danger"))
    if n_blackbox > 0:
        warn_badges.append((f"{n_blackbox} Black-Box Warning Drug(s)", "danger"))
    if safety_rows:
        warn_badges.append((f"{len(safety_rows)} OT Safety Liabilities", "danger"))
    if warn_badges:
        primitives.badge_row(warn_badges)

    # 2. Render faceted ChEMBL bioactivity panel (visual first, table below).
    c_h, c_ep, c_as, c_pr = st.columns([1.8, 1.3, 1.4, 1.5], vertical_alignment="bottom")
    with c_h:
        primitives.section_eyebrow("Faceted ChEMBL Bioactivity")
    with c_ep:
        endpoint = st.selectbox(
            "Endpoint",
            options=("All", "IC50", "Ki", "Kd", "EC50"),
            index=0,
            key=f"tchem_ep_{acc}",
        )
    with c_as:
        assay_choice = st.selectbox(
            "Assay Type",
            options=("All", "Binding (B)", "Functional (F)"),
            index=0,
            key=f"tchem_as_{acc}",
        )
    with c_pr:
        include_probes = st.checkbox(
            "Include probes (assays >= 2)",
            value=False,
            key=f"tchem_probes_{acc}",
            help=(
                "Default shows clinical drugs only. Toggle on to include "
                "well-replicated chemical probes."
            ),
        )

    assay_code = (
        "B"
        if assay_choice == "Binding (B)"
        else ("F" if assay_choice == "Functional (F)" else None)
    )
    ep_code = None if endpoint == "All" else endpoint
    bio_rows = _load_bioactivity(acc, include_probes, ep_code, assay_code)

    if bio_rows:
        st.caption(
            "Potency (median pChEMBL) vs. off-target promiscuity (active targets at <= 1 uM). "
            "Top-left marks potent, selective compounds."
        )
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_bioactivity_chart(bio_rows),
            width="stretch",
            config=theme.plotly_config(interactive=True),
        )
        bio_tbl = [
            {
                "ChEMBL ID": str(r["chembl_id"]),
                "Drug Name": primitives.fmt_value(r.get("drug_name")),
                "Class": "Clinical Drug" if r.get("is_clinical_drug") else "Chemical Probe",
                "Endpoint": str(r["standard_type"]),
                "Assay": "Binding (B)" if r["assay_type"] == "B" else "Functional (F)",
                "Median pChEMBL": r.get("median_pchembl"),
                "Median (nM)": r.get("median_value_nm"),
                "Assays": int(r.get("assay_count") or 0),
                "Conf": int(r.get("max_confidence_score") or 0),
                "Active Targets": int(r.get("n_active_targets") or 1),
            }
            for r in bio_rows
        ]
        st.dataframe(
            bio_tbl,
            hide_index=True,
            height=300,
            width="stretch",
            column_config={
                "Median pChEMBL": st.column_config.NumberColumn("Median pChEMBL", format="%.2f"),
                "Median (nM)": st.column_config.NumberColumn("Median (nM)", format="%.1f"),
            },
        )
    else:
        primitives.empty_state(
            "No matching ChEMBL bioactivity records",
            "Toggle 'Include probes (assays >= 2)' or relax the Endpoint / Assay Type facet.",
        )

    # 3. Render Clinical Drugs and Structured Safety Liabilities side by side below.
    st.divider()
    d_col, s_col = st.columns([1.2, 1.0], gap="large", vertical_alignment="top")
    with d_col:
        primitives.section_eyebrow(f"Clinical Drugs ({len(drugs):,})")
        if drugs:
            drug_tbl = [
                {
                    "Drug": primitives.fmt_value(d.get("drug_name")),
                    "ChEMBL ID": str(d["chembl_id"]),
                    "Target Phase": d.get("target_max_phase"),
                    "Max Phase": d.get("max_phase"),
                    "Modality": primitives.fmt_value(d.get("modality")),
                    "Action": primitives.fmt_value(d.get("action_type")),
                    "Withdrawn": "Yes" if d.get("has_been_withdrawn") else "No",
                    "Black-Box": "Yes" if d.get("has_black_box_warning") else "No",
                }
                for d in drugs
            ]
            st.dataframe(drug_tbl, hide_index=True, height=300, width="stretch")
        else:
            primitives.empty_state(
                "No clinical drugs directly targeting this protein",
                "Zero Open Targets clinical_target drug records exist for this UniProt accession.",
            )
    with s_col:
        primitives.section_eyebrow(f"Target Safety Liabilities ({len(safety_rows):,})")
        if safety_rows:
            saf_tbl = [
                {
                    "Safety Event": primitives.fmt_value(s.get("safety_event")),
                    "Direction": primitives.fmt_value(s.get("effect_direction")),
                    "Biosystems": primitives.fmt_value(s.get("affected_biosystems")),
                    "Datasource": primitives.fmt_value(s.get("datasource")),
                }
                for s in safety_rows
            ]
            st.dataframe(saf_tbl, hide_index=True, height=300, width="stretch")
        else:
            primitives.empty_state(
                "No Open Targets safety liabilities recorded",
                (
                    "Absence of records does not guarantee clinical safety; check gnomAD "
                    "LOEUF and organ expression."
                ),
            )


@st.fragment
def _render_tab_expression_network(profile: Mapping[str, Any]) -> None:
    """Tab 4: HPA bulk mRNA organ expression and STRING Functional/Physical network."""
    acc = str(profile["uniprot_accession"])
    gene = primitives.fmt_value(profile.get("gene_symbol") or acc)
    tissues = _load_tissues(acc)

    e_col, n_col = st.columns([1.0, 1.05], gap="large", vertical_alignment="top")
    with e_col:
        primitives.section_eyebrow("HPA Bulk mRNA Organ Expression (nTPM)")
        tau_txt = primitives.fmt_number(profile.get("tissue_specificity_tau"), decimals=2)
        top_org = primitives.fmt_value(profile.get("top_tissue"))
        st.caption(
            f"Top organ: {top_org} | Yanai Tau specificity: {tau_txt} | "
            f"Compartment (HPA IF): {primitives.fmt_value(profile.get('subcellular_compartment'))}"
        )
        expr_badges: list[tuple[str, primitives.BadgeTone]] = []
        if str(profile.get("subcellular_compartment") or "") == "Secreted":
            expr_badges.append(("Secreted Protein", "neutral"))
        if bool(profile.get("is_vital_organ_top_tissue")):
            expr_badges.append(("Vital Organ Top Expression", "caution"))
        if expr_badges:
            primitives.badge_row(expr_badges)

        if tissues:
            st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
                build_tissue_expression_chart(tissues, top_n=20),
                width="stretch",
                config=theme.plotly_config(interactive=False),
            )
        else:
            primitives.empty_state(
                "No HPA consensus RNA expression data",
                "This protein was not mapped in Human Protein Atlas rna_tissue_consensus.",
            )

    with n_col:
        nh_l, nh_r = st.columns([1.4, 1.4], vertical_alignment="bottom")
        with nh_l:
            primitives.section_eyebrow("STRING Functional Association Network")
        with nh_r:
            phys_only = st.checkbox(
                "Physical-Only (score >= 700)",
                value=False,
                key=f"tppi_phys_{acc}",
                help="Restrict STRING functional associations to direct physical complex edges.",
            )
        min_score = st.slider(
            "Minimum STRING Combined Score",
            min_value=700,
            max_value=990,
            value=700,
            step=10,
            key=f"tppi_score_{acc}",
        )
        partners = _load_interactions(acc, phys_only, min_score)
        st.caption(
            f"Showing {len(partners)} partners (total uncapped degree: "
            f"{int(profile.get('total_partners') or 0):,} functional / "
            f"{int(profile.get('physical_partners') or 0):,} physical). "
            "Solid lines = physical interaction; dotted = functional association."
        )
        if partners:
            st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
                build_ppi_network_chart(gene, partners[:24]),
                width="stretch",
                config=theme.plotly_config(interactive=True),
            )
            partner_tbl = [
                {
                    "Gene": primitives.fmt_value(p.get("gene_symbol")),
                    "UniProt ID": str(p["uniprot_accession"]),
                    "Protein": primitives.fmt_value(p.get("protein_name")),
                    "Combined": int(p.get("combined_score") or 0),
                    "Physical": p.get("physical_score"),
                    "Type": "Physical" if p.get("is_physical_interaction") else "Functional",
                }
                for p in partners
            ]
            st.dataframe(partner_tbl, hide_index=True, height=240, width="stretch")

            pl, pr = st.columns([2.6, 1.2], vertical_alignment="bottom")
            p_opts = [
                f"{primitives.fmt_value(p.get('gene_symbol'))} ({p['uniprot_accession']})"
                for p in partners
            ]
            pick_p = pl.selectbox(
                "Jump to interaction partner",
                options=p_opts,
                index=0,
                key=f"tppi_jump_{acc}",
            )
            p_acc = str(partners[p_opts.index(pick_p)]["uniprot_accession"])
            if pr.button("Open Partner", key=f"tppi_go_{acc}", width="stretch"):
                state.open_target(p_acc)
        else:
            primitives.empty_state(
                "No STRING partners match this threshold",
                "Turn off Physical-Only or lower the minimum combined score.",
            )


def render() -> None:
    """Render Page 3: Target Deep-Dive."""
    accession = state.current_accession()
    st.query_params["accession"] = accession
    _render_target_switcher(accession)

    profile = _load_profile(accession)
    if profile is None:
        primitives.empty_state(
            f"Protein {accession} not found",
            "Use the search bar above to load any reviewed human Swiss-Prot protein.",
        )
        return

    gene = primitives.fmt_value(profile.get("gene_symbol"))
    name = primitives.fmt_value(profile.get("protein_name"))
    seq_len = int(profile.get("sequence_length") or 0)
    pdb_count = int(profile.get("pdb_count") or 0)

    # 1. Render persistent scientific header with authoritative UniProt metadata and badges.
    header_badges: list[tuple[str, primitives.BadgeTone]] = [
        (
            f"AB: {primitives.fmt_value(profile.get('ab_tractability_tier'))}",
            "clinical"
            if profile.get("ab_tractability_tier") == "Clinical Precedence"
            else "neutral",
        ),
        (
            f"SM: {primitives.fmt_value(profile.get('sm_tractability_tier'))}",
            "clinical"
            if profile.get("sm_tractability_tier") == "Clinical Precedence"
            else "neutral",
        ),
        (
            f"{pdb_count:,} Exp. PDB Structures" if pdb_count > 0 else "AlphaFold Model Only",
            "clinical" if pdb_count > 0 else "neutral",
        ),
    ]
    if seq_len > 1022:
        header_badges.append(("ESM-2 Truncated (>1,022 aa)", "caution"))
    if bool(profile.get("is_vital_organ_top_tissue")):
        header_badges.append(("Vital Organ Top Expression", "caution"))
    if bool(profile.get("has_safety_liability")):
        header_badges.append(("OT Safety Liability", "danger"))

    eyebrow = (
        f"{accession} | {primitives.fmt_value(profile.get('family_group'))} | "
        f"{seq_len:,} aa | Pfam {primitives.fmt_value(profile.get('pfam_id'))} | "
        f"ChEMBL {primitives.fmt_value(profile.get('chembl_target_id'))}"
    )
    primitives.page_header(eyebrow, f"{gene}: {name}", badges=header_badges)

    # 2. Show authoritative UniProt function_raw first; tuck 93%-audited AI summary into expander.
    st.write(primitives.fmt_value(profile.get("function_raw")))
    with st.expander("Plain-English AI Summary (93% audited)", expanded=False):
        st.write(f"**{primitives.fmt_value(profile.get('tagline'))}**")
        st.write(primitives.fmt_value(profile.get("function_friendly")))
        st.caption(
            "Generated from UniProt function text and audited on a 200-protein stratified sample "
            "(93% faithfulness; inspect full failure cases on the AI Lab and Releases page)."
        )

    # 3. Render true uncapped 5-KPI strip with '?' hover tooltips.
    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Clinical Drugs",
                value=f"{int(profile.get('total_drugs_phase3plus') or 0):,} / "
                f"{int(profile.get('total_drugs_any_phase') or 0):,}",
                caption="Ph3+ / Any clinical phase",
                help_text=(
                    "True uncapped distinct drugs targeting this protein (Ph3+ includes "
                    "historical withdrawn Phase 3+ agents)."
                ),
            ),
            primitives.KpiItem(
                label="Disease Associations",
                value=primitives.fmt_number(profile.get("total_diseases"), decimals=0),
                caption="Direct OT score >= 0.10",
                help_text="Uncapped count of direct Open Targets target-disease associations.",
            ),
            primitives.KpiItem(
                label="STRING Partners",
                value=primitives.fmt_number(profile.get("total_partners"), decimals=0),
                caption=f"{int(profile.get('physical_partners') or 0):,} physical complex edges",
                help_text="Uncapped STRING v12 high-confidence (>= 700) interaction degree.",
            ),
            primitives.KpiItem(
                label="ClinVar Missense",
                value=primitives.fmt_number(profile.get("total_variants"), decimals=0),
                caption=f"{int(profile.get('pathogenic_variants') or 0):,} pathogenic",
                help_text=(
                    "GRCh38 ClinVar pathogenic and benign missense variants mapped to this protein."
                ),
            ),
            primitives.KpiItem(
                label="Gene Tolerance (LOEUF)",
                value=primitives.fmt_number(profile.get("loeuf_score"), decimals=2),
                caption=f"pLI: {primitives.fmt_number(profile.get('pli_score'), decimals=2)}",
                help_text=(
                    "gnomAD v4.1 LOEUF upper bound (lower = higher loss-of-function intolerance)."
                ),
            ),
        ]
    )

    # 4. Enforce strict 4-tab visual isolation so Tab 1 pLDDT/Benign palettes never leak.
    tab_struct, tab_dis, tab_pharm, tab_expr = st.tabs(
        [
            "Structure & Variants",
            "Disease & Evidence",
            "Pharmacology & Safety",
            "Expression & Network",
        ]
    )
    with tab_struct:
        _render_tab_structure_variants(profile)
    with tab_dis:
        _render_tab_disease_evidence(profile)
    with tab_pharm:
        _render_tab_pharmacology_safety(profile)
    with tab_expr:
        _render_tab_expression_network(profile)
