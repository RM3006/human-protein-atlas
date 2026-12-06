"""Page 1: Target Discovery and Multi-Omics Prioritization Workbench.

Visual-first workflow for discovering human proteins linked to disease:
1 clean filter row (darker tonal tray, pure white controls, popover for advanced
filters and priority weights) -> 4 exact KPI cards (? tooltips) ->
2 self-contained hero charts (Opportunity Landscape scatter + Top-N stacked bars) ->
Equal-height Side-by-Side Candidate Protein Comparison -> Full Ranked Table ->
Borderless Methodology and Scientific Notes.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import streamlit as st

from apps.ui import data, scoring, state, theme
from apps.ui.components import primitives

DEFAULT_DISEASE_EFO_ID: str = "EFO_0000305"
DEFAULT_DISEASE_NAME: str = "breast carcinoma"

_CLINICAL_STATUS_OPTIONS: tuple[str, ...] = ("All", "No Ph3+", "Untapped")
_CLINICAL_STATUS_MAP: dict[str, data.ClinicalStatusFilter] = {
    "All": "all",
    "No Ph3+": "no_ph3plus",
    "Untapped": "no_clinical",
}
_EVIDENCE_MODE_OPTIONS: tuple[str, ...] = ("Human Genetics", "All Evidence")
_EVIDENCE_MODE_MAP: dict[str, scoring.EvidenceMode] = {
    "Human Genetics": "human_genetics",
    "All Evidence": "overall",
}
_SCATTER_X_OPTIONS: tuple[str, ...] = ("Organ Focus", "Safety (LOEUF)")
_TOP_N_OPTIONS: tuple[str, ...] = ("Top 10", "Top 15", "Top 20")
_TOP_N_MAP: dict[str, int] = {"Top 10": 10, "Top 15": 15, "Top 20": 20}
_DEFAULT_LIMIT: int = 2000


@st.cache_data(ttl="6h", show_spinner=False)
def _load_workbench_summary() -> dict[str, int]:
    return data.fetch_workbench_summary(state.get_conn())


@st.cache_data(ttl="6h", show_spinner=False)
def _load_filter_options() -> dict[str, Any]:
    return data.fetch_discovery_filter_options(state.get_conn())


@st.cache_data(ttl="6h", show_spinner=False)
def _load_discovery_targets(
    *,
    efo_id: str | None,
    therapeutic_area: str | None,
    top_tissue: str | None,
    ab_tiers: tuple[str, ...],
    sm_tiers: tuple[str, ...],
    clinical_status: data.ClinicalStatusFilter,
    evidence_mode: Literal["human_genetics", "overall"],
    search_term: str | None,
    limit: int = _DEFAULT_LIMIT,
) -> tuple[list[dict[str, Any]], int]:
    return data.fetch_discovery_targets(
        state.get_conn(),
        efo_id=efo_id,
        therapeutic_area=therapeutic_area,
        top_tissue=top_tissue,
        ab_tiers=ab_tiers,
        sm_tiers=sm_tiers,
        clinical_status=clinical_status,
        evidence_mode=evidence_mode,
        search_term=search_term,
        limit=limit,
    )


@st.cache_data(ttl="6h", show_spinner=False)
def _load_comparison_details(accessions: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    return data.fetch_target_comparison_details(state.get_conn(), accessions)


def default_disease_index(
    disease_rows: Sequence[Mapping[str, Any]],
    *,
    area_selected: bool,
) -> int:
    """Return default selectbox index (Breast carcinoma on initial load, All when area-scoped)."""
    if area_selected or not disease_rows:
        return 0
    for idx, row in enumerate(disease_rows):
        efo = str(row.get("efo_id") or "")
        name = str(row.get("disease_name") or "").strip().lower()
        if efo == DEFAULT_DISEASE_EFO_ID or name == DEFAULT_DISEASE_NAME:
            return idx + 1
    return 1


def _target_option_label(row: Mapping[str, Any]) -> str:
    """Format a compact single-line label for candidate protein selectors."""
    gene = primitives.fmt_value(row.get("gene_symbol"))
    acc = str(row["uniprot_accession"])
    disease = primitives.fmt_value(row.get("disease_name"))
    score = primitives.fmt_number(row.get("priority_score"), decimals=2)
    return f"{gene} ({acc}) | Score {score} | {disease}"


def _build_table_rows(ranked: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Convert scored protein rows into compact reference dataframe records."""
    rows: list[dict[str, Any]] = []
    for item in ranked:
        rows.append(
            {
                "Priority": item.get("priority_score"),
                "Gene": primitives.fmt_value(item.get("gene_symbol")),
                "UniProt ID": str(item["uniprot_accession"]),
                "Protein": primitives.fmt_value(item.get("protein_name")),
                "Matched Disease": primitives.fmt_value(item.get("disease_name")),
                "Genetics": item.get("human_genetics_score"),
                "Overall": item.get("overall_score"),
                "LOEUF": item.get("loeuf_score"),
                "Tau": item.get("tissue_specificity_tau"),
                "Top Organ": scoring.format_top_organ_label(
                    item.get("top_tissue"), item.get("is_vital_organ_top_tissue")
                ),
                "SM Readiness": primitives.fmt_value(item.get("sm_tractability_tier")),
                "AB Readiness": primitives.fmt_value(item.get("ab_tractability_tier")),
                "Compartment": primitives.fmt_value(item.get("subcellular_compartment")),
                "Ph3+ Drugs": int(item.get("total_drugs_phase3plus") or 0),
                "All Drugs": int(item.get("total_drugs_any_phase") or 0),
                "Top Action": primitives.fmt_value(item.get("top_action_type")),
                "ESM-2 Sim": item.get("nearest_drugged_neighbor_sim"),
                "Safety": "Liability" if item.get("has_safety_liability") else "-",
            }
        )
    return rows


def _target_badges(
    row: Mapping[str, Any], detail: Mapping[str, Any] | None
) -> tuple[tuple[str, primitives.BadgeTone], ...]:
    """Build ordered clinical, tractability, and safety badges for a protein card."""
    badges: list[tuple[str, primitives.BadgeTone]] = []
    ph3 = int(row.get("total_drugs_phase3plus") or 0)
    any_ph = int(row.get("total_drugs_any_phase") or 0)
    if ph3 > 0:
        badges.append((f"{ph3} Approved / Ph3+ Drugs", "clinical"))
    elif any_ph > 0:
        badges.append((f"{any_ph} Early Clinical Drugs", "neutral"))
    else:
        badges.append(("Untapped (No Clinical Drug)", "neutral"))

    ab_tier = str(row.get("ab_tractability_tier") or "None")
    if ab_tier != "None":
        tone: primitives.BadgeTone = "clinical" if ab_tier == "Clinical Precedence" else "neutral"
        badges.append((f"Antibody: {ab_tier}", tone))

    if scoring.is_whitened_druggable_neighbor(row.get("nearest_drugged_neighbor_sim")):
        sim_txt = primitives.fmt_number(row.get("nearest_drugged_neighbor_sim"), decimals=2)
        badges.append((f"ESM-2 Sim {sim_txt}", "clinical"))

    if bool(row.get("is_vital_organ_top_tissue")):
        badges.append(("Vital Organ Top Expression", "caution"))

    if bool(row.get("has_safety_liability")):
        badges.append(("Safety Liability Flag", "danger"))
    if detail and bool(detail.get("has_withdrawn_drug")):
        badges.append(("Withdrawn Drug History", "danger"))
    if detail and bool(detail.get("has_black_box_drug")):
        badges.append(("Black-Box Warning", "danger"))
    return tuple(badges)


def build_opportunity_scatter(
    ranked: Sequence[Mapping[str, Any]],
    *,
    x_mode: Literal["tau", "loeuf"] = "tau",
    evidence_mode: scoring.EvidenceMode = "human_genetics",
) -> tuple[go.Figure, int, bool]:
    """Build WebGL scatter plotting Disease Evidence against Organ Focus or Safety.

    Returns ``(figure, plotted_count, is_y_zoomed)``. When all plotted Y values
    cluster tightly above 0.65 (e.g. broad 'All diseases' cap), zooms the Y-axis
    range cleanly so points remain legible instead of stacking along the top border.
    """
    # 1. Configure axis labels and reference threshold without fabricating NULLs.
    if x_mode == "tau":
        x_field = "tissue_specificity_tau"
        x_title = "Organ Focus (HPA Tau: 0 = broad, 1 = single organ)"
        x_range: list[float] = [-0.03, 1.05]
        x_ref = 0.60
        x_ref_label = "Organ-focused (0.60)"
    else:
        x_field = "loeuf_score"
        x_title = "Gene Tolerance (gnomAD LOEUF, clipped 0 to 1.5; higher = safer)"
        x_range = [-0.04, 1.56]
        x_ref = 0.60
        x_ref_label = "Tolerant (0.60)"

    y_field = "human_genetics_score" if evidence_mode == "human_genetics" else "overall_score"
    y_title = (
        "Human Genetic Evidence (0 to 1)"
        if evidence_mode == "human_genetics"
        else "Overall Disease Association (0 to 1)"
    )

    bucket_styles: tuple[tuple[str, str, float], ...] = (
        ("Untapped (No Clinical Drug)", theme.CHROME.ink_primary, 0.72),
        ("Early Clinical (Phase 1-2)", theme.SEMANTIC.protein, 0.85),
        ("Approved / Phase 3+", theme.SEMANTIC.drug, 0.85),
    )

    # 2. Group plotted proteins by clinical drug status so white-space stands out clearly.
    fig = go.Figure()
    all_ys: list[float] = []
    for bucket_name, color, opacity in bucket_styles:
        xs: list[float] = []
        ys: list[float] = []
        sizes: list[float] = []
        custom: list[list[str]] = []
        for row in ranked:
            if row.get("clinical_status_bucket") != bucket_name:
                continue
            raw_x = row.get(x_field)
            raw_y = row.get(y_field)
            if raw_x is None or raw_y is None:
                continue
            x_val = float(raw_x)
            if x_mode == "loeuf":
                x_val = min(max(x_val, 0.0), scoring.LOEUF_CLIP_MAX)
            y_val = float(raw_y)
            prio = float(row.get("priority_score") or 0.0)
            xs.append(x_val)
            ys.append(y_val)
            all_ys.append(y_val)
            sizes.append(6.5 + prio * 8.5)
            custom.append(
                [
                    primitives.fmt_value(row.get("gene_symbol")),
                    str(row["uniprot_accession"]),
                    primitives.fmt_value(row.get("disease_name")),
                    primitives.fmt_number(row.get("priority_score"), decimals=2),
                    primitives.fmt_number(raw_x, decimals=2),
                    primitives.fmt_number(raw_y, decimals=2),
                    scoring.format_top_organ_label(
                        row.get("top_tissue"), row.get("is_vital_organ_top_tissue")
                    ),
                    primitives.fmt_number(row.get("total_drugs_any_phase"), decimals=0),
                ]
            )
        if xs:
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scattergl(
                    name=bucket_name,
                    x=xs,
                    y=ys,
                    mode="markers",
                    customdata=custom,
                    marker={
                        "size": sizes,
                        "color": color,
                        "opacity": opacity,
                        "line": {"width": 0.6, "color": theme.CHROME.canvas_bg},
                    },
                    hovertemplate=(
                        "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                        "Disease: %{customdata[2]}<br>"
                        "Priority Score: %{customdata[3]}<br>"
                        "Evidence: %{customdata[5]} | X: %{customdata[4]}<br>"
                        "Top Organ: %{customdata[6]} | Clinical Drugs: %{customdata[7]}"
                        "<extra></extra>"
                    ),
                )
            )

    # 3. Auto-zoom Y-axis only when every plotted point clusters above 0.65.
    is_y_zoomed = bool(all_ys) and min(all_ys) >= 0.65
    y_min = max(0.0, round(min(all_ys) - 0.04, 2)) if is_y_zoomed else -0.04
    y_range = [y_min, 1.04]

    theme.apply_editorial_layout(
        fig,
        height=380,
        legend_mode="top",
        grid_axis="both",
        x_title=x_title,
        y_title=y_title,
    )
    fig.update_xaxes(range=x_range)  # pyright: ignore[reportUnknownMemberType]
    fig.update_yaxes(range=y_range)  # pyright: ignore[reportUnknownMemberType]
    if not is_y_zoomed:
        theme.add_reference_line(fig, axis="y", value=0.50, label="Strong evidence (0.50)")
    theme.add_reference_line(fig, axis="x", value=x_ref, label=x_ref_label)
    return fig, len(all_ys), is_y_zoomed


def build_top_candidates_chart(
    ranked: Sequence[Mapping[str, Any]], *, top_n: int = 15
) -> go.Figure:
    """Build stacked horizontal bar chart decomposing the Top N Priority Scores."""
    subset = list(ranked[:top_n])
    subset.reverse()

    labels = [
        f"{primitives.fmt_value(r.get('gene_symbol'))} ({r['uniprot_accession']})" for r in subset
    ]
    diseases = [primitives.fmt_value(r.get("disease_name")) for r in subset]
    totals = [primitives.fmt_number(r.get("priority_score"), decimals=2) for r in subset]

    series: tuple[tuple[str, str, str], ...] = (
        ("Disease Evidence", "evidence_contrib", theme.CHROME.ink_primary),
        ("Safety (LOEUF)", "safety_contrib", theme.CHROME.ink_muted),
        ("Organ Focus (Tau)", "specificity_contrib", theme.SEMANTIC.evidence_correlative),
        ("Drug Feasibility", "tractability_contrib", theme.SEMANTIC.drug),
    )

    fig = go.Figure()
    for name, field, color in series:
        vals = [float(r.get(field) or 0.0) for r in subset]
        custom = [
            [diseases[i], totals[i], primitives.fmt_number(vals[i], decimals=2)]
            for i in range(len(subset))
        ]
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Bar(
                name=name,
                y=labels,
                x=vals,
                orientation="h",
                customdata=custom,
                marker_color=color,
                hovertemplate=(
                    f"<b>%{{y}}</b><br>{name}: +%{{customdata[2]}}<br>"
                    "Total Priority: %{customdata[1]}<br>"
                    "Disease: %{customdata[0]}<extra></extra>"
                ),
            )
        )

    fig.update_layout(barmode="stack")  # pyright: ignore[reportUnknownMemberType]
    theme.apply_editorial_layout(
        fig,
        height=380,
        legend_mode="top",
        grid_axis="x",
        x_title="Weighted Priority Score Contribution (0 to 1)",
    )
    fig.update_xaxes(range=[0.0, 1.05])  # pyright: ignore[reportUnknownMemberType]
    return fig


def build_comparison_chart(target_a: Mapping[str, Any], target_b: Mapping[str, Any]) -> go.Figure:
    """Build grouped editorial bar chart comparing two candidate human proteins."""
    categories = [
        "Priority",
        "Evidence",
        "Safety",
        "Organ Focus",
        "Feasibility",
        "Germline",
        "Somatic",
        "Known Drug",
        "Pathway",
    ]

    def _vals(row: Mapping[str, Any]) -> list[float]:
        raw = [
            row.get("priority_score"),
            row.get("evidence_subscore"),
            row.get("safety_subscore"),
            row.get("specificity_subscore"),
            row.get("tractability_subscore"),
            row.get("genetic_score"),
            row.get("somatic_score"),
            row.get("known_drug_score"),
            row.get("pathway_score"),
        ]
        return [float(v) if v is not None else 0.0 for v in raw]

    def _labels(row: Mapping[str, Any]) -> list[str]:
        raw = [
            row.get("priority_score"),
            row.get("evidence_subscore"),
            row.get("safety_subscore"),
            row.get("specificity_subscore"),
            row.get("tractability_subscore"),
            row.get("genetic_score"),
            row.get("somatic_score"),
            row.get("known_drug_score"),
            row.get("pathway_score"),
        ]
        return [primitives.fmt_number(v, decimals=2) for v in raw]

    name_a = (
        f"{primitives.fmt_value(target_a.get('gene_symbol'))} ({target_a['uniprot_accession']})"
    )
    name_b = (
        f"{primitives.fmt_value(target_b.get('gene_symbol'))} ({target_b['uniprot_accession']})"
    )

    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            name=name_a,
            x=categories,
            y=_vals(target_a),
            customdata=_labels(target_a),
            marker_color=theme.CHROME.ink_primary,
            hovertemplate=f"<b>{name_a}</b><br>%{{x}}: %{{customdata}}<extra></extra>",
        )
    )
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            name=name_b,
            x=categories,
            y=_vals(target_b),
            customdata=_labels(target_b),
            marker_color=theme.SEMANTIC.protein,
            hovertemplate=f"<b>{name_b}</b><br>%{{x}}: %{{customdata}}<extra></extra>",
        )
    )
    fig.update_layout(barmode="group")  # pyright: ignore[reportUnknownMemberType]
    theme.apply_editorial_layout(
        fig,
        height=360,
        legend_mode="top",
        grid_axis="y",
        y_title="Normalized Score (0 to 1)",
    )
    fig.update_yaxes(range=[0, 1.05])  # pyright: ignore[reportUnknownMemberType]
    return fig


def _build_card_data(
    slot_label: str,
    row: Mapping[str, Any],
    detail: Mapping[str, Any] | None,
) -> primitives.ComparisonCardData:
    """Build equal-height comparison card metadata for a candidate human protein."""
    gene = primitives.fmt_value(row.get("gene_symbol"))
    acc = str(row["uniprot_accession"])
    protein = primitives.fmt_value(row.get("protein_name"))
    disease = primitives.fmt_value(row.get("disease_name"))
    score = primitives.fmt_number(row.get("priority_score"), decimals=2)
    return primitives.ComparisonCardData(
        eyebrow=f"{slot_label} | {acc} | Priority {score}",
        title=gene,
        subtitle=f"{protein} | Matched disease: {disease}",
        badges=_target_badges(row, detail),
    )


def _reset_weights() -> None:
    """Reset the four priority weight sliders to their documented defaults."""
    st.session_state["disc_w_evidence"] = 0.40
    st.session_state["disc_w_safety"] = 0.25
    st.session_state["disc_w_specificity"] = 0.20
    st.session_state["disc_w_tractability"] = 0.15


def _count_active_advanced_settings() -> int:
    """Count non-default advanced filters and custom weights inside the popover."""
    count = 0
    if st.session_state.get("disc_tissue", "All organs") != "All organs":
        count += 1
    if st.session_state.get("disc_evidence_mode", "Human Genetics") != "Human Genetics":
        count += 1
    if st.session_state.get("disc_ab_tiers"):
        count += 1
    if st.session_state.get("disc_sm_tiers"):
        count += 1
    default_weights = (
        ("disc_w_evidence", 0.40),
        ("disc_w_safety", 0.25),
        ("disc_w_specificity", 0.20),
        ("disc_w_tractability", 0.15),
    )
    if any(abs(float(st.session_state.get(k, d)) - d) > 1e-6 for k, d in default_weights):
        count += 1
    return count


@st.fragment
def _render_discovery_workbench(options: Mapping[str, Any]) -> None:
    """Isolated fragment handling single-row filters, KPIs, hero charts, comparison, and table."""
    all_diseases: list[dict[str, Any]] = options["diseases"]
    therapeutic_areas: list[str] = options["therapeutic_areas"]
    tissues: list[str] = options["tissues"]
    ab_tier_choices: list[str] = options["ab_tiers"]
    sm_tier_choices: list[str] = options["sm_tiers"]

    # 1. Render ONE single high-contrast filter row plus a 'Filters & Weights' popover.
    with st.container(key="atlas_filter_bar"):
        c_area, c_disease, c_status, c_search, c_more = st.columns(
            [1.9, 2.3, 1.9, 1.45, 1.35],
            vertical_alignment="bottom",
        )
        with c_area:
            selected_area = st.selectbox(
                "Therapeutic Area",
                options=["All therapeutic areas", *therapeutic_areas],
                index=0,
                key="disc_area",
                help=(
                    "Multi-label disease area filter using Open Targets ontology "
                    "(list_contains(therapeutic_areas, area))."
                ),
            )

        area_filter = None if selected_area == "All therapeutic areas" else selected_area
        if area_filter is not None:
            scoped_diseases = [
                d
                for d in all_diseases
                if area_filter in d.get("therapeutic_areas", [])
                or d.get("therapeutic_area") == area_filter
            ]
        else:
            scoped_diseases = all_diseases

        all_diseases_label = f"All diseases in {area_filter}" if area_filter else "All diseases"
        disease_labels = [all_diseases_label] + [
            f"{d['disease_name']} ({d['target_count']:,})" for d in scoped_diseases
        ]
        label_to_efo = {
            f"{d['disease_name']} ({d['target_count']:,})": d["efo_id"] for d in scoped_diseases
        }

        # Reset disease selection cleanly if the active therapeutic area changed.
        if st.session_state.get("_disc_prev_area") != area_filter:
            st.session_state["_disc_prev_area"] = area_filter
            default_idx = default_disease_index(
                scoped_diseases, area_selected=area_filter is not None
            )
            st.session_state["disc_disease"] = disease_labels[default_idx]
        elif st.session_state.get("disc_disease") not in disease_labels:
            default_idx = default_disease_index(
                scoped_diseases, area_selected=area_filter is not None
            )
            st.session_state["disc_disease"] = disease_labels[default_idx]

        with c_disease:
            selected_disease_label = st.selectbox(
                "Disease",
                options=disease_labels,
                key="disc_disease",
                help="Filter by direct Open Targets disease association (EFO ID).",
            )
        with c_status:
            clinical_label = st.segmented_control(
                "Drug Status",
                options=_CLINICAL_STATUS_OPTIONS,
                default="All",
                key="disc_clinical",
                help=(
                    "No Ph3+ filters total_drugs_phase3plus = 0 (note: "
                    "total_drugs_phase3plus includes historical withdrawn Phase 3+ agents). "
                    "Untapped requires total_drugs_any_phase = 0."
                ),
            )
        with c_search:
            search_term = st.text_input(
                "Search Protein",
                placeholder="EGFR, P00533...",
                key="disc_search",
            )

        adv_count = _count_active_advanced_settings()
        popover_label = f"Filters & Weights ({adv_count})" if adv_count else "Filters & Weights"
        with c_more, st.popover(popover_label, width="stretch"):
            primitives.section_eyebrow("Advanced Filters")
            selected_tissue = st.selectbox(
                "Primary Organ (HPA)",
                options=["All organs", *tissues],
                index=0,
                key="disc_tissue",
                help="Organ with highest consensus RNA expression (gated on >= 1.0 nTPM).",
            )
            evidence_label = st.segmented_control(
                "Evidence Focus",
                options=_EVIDENCE_MODE_OPTIONS,
                default="Human Genetics",
                key="disc_evidence_mode",
                help=(
                    "Human Genetics sums causal germline and somatic cancer genetics "
                    "(capped at 1.0). All Evidence uses the 8-channel Open Targets score."
                ),
            )
            selected_ab_tiers = st.multiselect(
                "Antibody Readiness",
                options=ab_tier_choices,
                default=[],
                placeholder="Any antibody tier",
                key="disc_ab_tiers",
                help=(
                    "Authoritative Open Targets antibody tractability tier. Subcellular "
                    "compartment reflects HPA cell-line immunofluorescence coverage, "
                    "which does not span all primary human tissues."
                ),
            )
            selected_sm_tiers = st.multiselect(
                "Small-Molecule Readiness",
                options=sm_tier_choices,
                default=[],
                placeholder="Any small-molecule tier",
                key="disc_sm_tiers",
                help="Open Targets small-molecule druggability tier.",
            )

            st.divider()
            primitives.section_eyebrow("Priority Score Weights (NULL-renormalized)")
            w_evidence = st.slider(
                "Disease Evidence",
                min_value=0.0,
                max_value=1.0,
                value=0.40,
                step=0.05,
                key="disc_w_evidence",
                help="Weight on Human Genetics (germline + somatic) or Overall OT score.",
            )
            w_safety = st.slider(
                "Safety & Tolerance (LOEUF)",
                min_value=0.0,
                max_value=1.0,
                value=0.25,
                step=0.05,
                key="disc_w_safety",
                help=(
                    "gnomAD LOEUF clipped to [0, 1.5] plus Open Targets safety liabilities. "
                    "Interpret cautiously in oncology where essential genes are valid targets."
                ),
            )
            w_specificity = st.slider(
                "Organ Focus (HPA Tau)",
                min_value=0.0,
                max_value=1.0,
                value=0.20,
                step=0.05,
                key="disc_w_specificity",
                help=(
                    "HPA Yanai Tau [0, 1] (NULL when max nTPM < 1.0), attenuated when "
                    "top_tissue is a vital toxicity organ (heart, liver, kidney, bone marrow, CNS)."
                ),
            )
            w_tractability = st.slider(
                "Drug Feasibility",
                min_value=0.0,
                max_value=1.0,
                value=0.15,
                step=0.05,
                key="disc_w_tractability",
                help=(
                    "Open Targets SM, AB, PROTAC, and OC tractability tiers plus whitened "
                    "ESM-2 drugged-neighbor homology (>= 0.70, proteome p50 = 0.628)."
                ),
            )
            total_w = w_evidence + w_safety + w_specificity + w_tractability
            if total_w > 0:
                st.caption(
                    f"Active share: Evidence {w_evidence / total_w:.0%}, "
                    f"Safety {w_safety / total_w:.0%}, "
                    f"Organ Focus {w_specificity / total_w:.0%}, "
                    f"Feasibility {w_tractability / total_w:.0%}."
                )
            else:
                st.caption("All weights are 0.00; raise at least one slider.")
            st.button(
                "Reset default weights",
                key="disc_reset_weights",
                on_click=_reset_weights,
                width="stretch",
            )

    # 2. Query DuckDB serving mart and compute NULL-renormalized Priority Scores.
    efo_filter = label_to_efo.get(selected_disease_label)
    tissue_filter = None if selected_tissue == "All organs" else selected_tissue
    clinical_key = _CLINICAL_STATUS_MAP.get(str(clinical_label or "All"), "all")
    evidence_key = _EVIDENCE_MODE_MAP.get(str(evidence_label or "Human Genetics"), "human_genetics")

    raw_rows, total_matches = _load_discovery_targets(
        efo_id=efo_filter,
        therapeutic_area=area_filter,
        top_tissue=tissue_filter,
        ab_tiers=tuple(selected_ab_tiers),
        sm_tiers=tuple(selected_sm_tiers),
        clinical_status=clinical_key,
        evidence_mode=evidence_key,
        search_term=search_term.strip() or None,
    )

    weights = scoring.PriorityWeights(
        evidence=w_evidence,
        safety=w_safety,
        specificity=w_specificity,
        tractability=w_tractability,
        evidence_mode=evidence_key,
    )
    ranked = scoring.score_and_rank_targets(raw_rows, weights)

    if not ranked:
        primitives.empty_state(
            "No human proteins match the active filters",
            (
                "Relax the drug status, tractability tier, organ, or search "
                "query to widen the candidate pool."
            ),
        )
        return

    # 3. Display 4 plain-English KPI cards with '?' hover definitions.
    n_genetic = sum(1 for r in ranked if float(r.get("human_genetics_score") or 0.0) >= 0.10)
    n_no_clinical = sum(1 for r in ranked if int(r.get("total_drugs_any_phase") or 0) == 0)
    n_esm_leads = sum(
        1
        for r in ranked
        if int(r.get("total_drugs_phase3plus") or 0) == 0
        and scoring.is_whitened_druggable_neighbor(r.get("nearest_drugged_neighbor_sim"))
    )
    is_capped = total_matches > len(ranked)
    pool_caption = (
        f"Showing top {len(ranked):,} loaded" if is_capped else "Complete matching cohort"
    )
    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Disease-Linked Proteins",
                value=primitives.fmt_number(total_matches, decimals=0),
                caption=pool_caption,
                help_text=(
                    "Unique human proteins with a direct Open Targets disease association "
                    "(overall_score >= 0.10) matching your active filters."
                ),
            ),
            primitives.KpiItem(
                label="Strong Genetic Evidence",
                value=primitives.fmt_number(n_genetic, decimals=0),
                caption="Human genetics >= 0.10",
                help_text=(
                    "Proteins backed by causal human germline or somatic cancer genetics "
                    "(genetic_score + somatic_score >= 0.10), not literature alone."
                ),
            ),
            primitives.KpiItem(
                label="Untapped (No Clinical Drug)",
                value=primitives.fmt_number(n_no_clinical, decimals=0),
                caption="Zero clinical trials to date",
                help_text=(
                    "Proteins with zero clinical drugs across all phases "
                    "(total_drugs_any_phase = 0): white-space drug discovery opportunities."
                ),
            ),
            primitives.KpiItem(
                label="AI-Predicted Druggable Leads",
                value=primitives.fmt_number(n_esm_leads, decimals=0),
                caption="Undrugged, ESM-2 sim >= 0.70",
                help_text=(
                    "Proteins with no Phase 3+ drug whose amino-acid sequence closely matches "
                    "a known drugged protein in whitened ESM-2 space (cosine >= 0.70; "
                    "proteome median p50 = 0.628)."
                ),
            ),
        ]
    )

    # 4. Render 2 self-contained hero charts with each local toggle directly over its chart.
    chart_l, chart_r = st.columns([1.15, 1.0], gap="large", vertical_alignment="top")
    with chart_l:
        lh_text, lh_ctrl = st.columns([1.5, 1.4], vertical_alignment="bottom")
        with lh_text:
            primitives.section_eyebrow("Opportunity Landscape")
        with lh_ctrl:
            scatter_x_choice = st.segmented_control(
                "Scatter X-Axis",
                options=_SCATTER_X_OPTIONS,
                default="Organ Focus",
                key="disc_scatter_x",
                label_visibility="collapsed",
                help="Switch horizontal axis between HPA organ focus (Tau) and gnomAD LOEUF.",
            )
        x_mode: Literal["tau", "loeuf"] = "loeuf" if scatter_x_choice == "Safety (LOEUF)" else "tau"
        scatter_fig, plotted_n, is_zoomed = build_opportunity_scatter(
            ranked, x_mode=x_mode, evidence_mode=evidence_key
        )
        axis_desc = "measured HPA Tau" if x_mode == "tau" else "measured gnomAD LOEUF"
        zoom_note = " Y-axis zoomed to data range." if is_zoomed else ""
        st.caption(
            f"Top-right marks strong-evidence, favorable proteins ({plotted_n:,} of "
            f"{len(ranked):,} with {axis_desc}).{zoom_note}"
        )
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            scatter_fig,
            width="stretch",
            config=theme.plotly_config(interactive=True),
        )

    with chart_r:
        rh_text, rh_ctrl = st.columns([1.5, 1.4], vertical_alignment="bottom")
        with rh_text:
            primitives.section_eyebrow("Top Ranked Candidates")
        with rh_ctrl:
            top_n_choice = st.segmented_control(
                "Top Candidates Count",
                options=_TOP_N_OPTIONS,
                default="Top 15",
                key="disc_top_n",
                label_visibility="collapsed",
                help="Select how many top-ranked candidate proteins to decompose.",
            )
        top_n_val = _TOP_N_MAP.get(str(top_n_choice or "Top 15"), 15)
        st.caption(
            f"Stacked bars decompose the Top {top_n_val} Priority Scores (0 to 1) "
            "across the 4 weighted axes."
        )
        top_fig = build_top_candidates_chart(ranked, top_n=top_n_val)
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            top_fig,
            width="stretch",
            config=theme.plotly_config(interactive=False),
        )

    # 5. Render Side-by-Side Candidate Protein Comparison with guaranteed alignment.
    st.divider()
    primitives.section_eyebrow("Side-by-Side Protein Comparison")
    st.subheader("Compare Two Candidate Human Proteins")
    st.caption(
        "Pick any two human proteins from the filtered pool to compare their disease genetics, "
        "safety tolerance, organ specificity, and drug readiness."
    )

    if len(ranked) < 2:
        primitives.empty_state(
            "At least two matching human proteins are needed for comparison",
            "Widen the active filters to compare two candidate proteins side by side.",
        )
    else:
        cmp_pool = ranked[:250]
        cmp_labels = [_target_option_label(r) for r in cmp_pool]
        sel_col_a, sel_col_b = st.columns(2, gap="medium")
        with sel_col_a:
            label_a = st.selectbox(
                "Candidate Protein A",
                options=cmp_labels,
                index=0,
                key="disc_cmp_a",
            )
        with sel_col_b:
            label_b = st.selectbox(
                "Candidate Protein B",
                options=cmp_labels,
                index=1,
                key="disc_cmp_b",
            )

        target_a = cmp_pool[cmp_labels.index(label_a)]
        target_b = cmp_pool[cmp_labels.index(label_b)]
        acc_a = str(target_a["uniprot_accession"])
        acc_b = str(target_b["uniprot_accession"])
        details = _load_comparison_details((acc_a, acc_b))

        primitives.comparison_pair_cards(
            _build_card_data("Candidate Protein A", target_a, details.get(acc_a)),
            _build_card_data("Candidate Protein B", target_b, details.get(acc_b)),
        )

        btn_a, btn_b = st.columns(2, gap="medium")
        gene_a = primitives.fmt_value(target_a.get("gene_symbol"))
        gene_b = primitives.fmt_value(target_b.get("gene_symbol"))
        with btn_a:
            if st.button(
                f"Inspect {gene_a} in Target Deep-Dive",
                key="disc_open_cmp_a",
                width="stretch",
            ):
                state.open_target(acc_a)
        with btn_b:
            if st.button(
                f"Inspect {gene_b} in Target Deep-Dive",
                key="disc_open_cmp_b",
                width="stretch",
            ):
                state.open_target(acc_b)

        viz_col, tbl_col = st.columns([1.0, 1.0], gap="large", vertical_alignment="top")
        with viz_col:
            primitives.section_eyebrow("Score and Evidence Profile")
            st.caption(
                "Normalized 0 to 1 comparison across priority axes and key evidence channels."
            )
            fig = build_comparison_chart(target_a, target_b)
            st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
                fig,
                width="stretch",
                config=theme.plotly_config(interactive=False),
            )
        with tbl_col:
            primitives.section_eyebrow("Attribute Breakdown")
            st.caption("Aligned multi-omics metrics and safety flags ('-' indicates unmeasured).")
            comparison_rows = scoring.build_comparison_rows(
                target_a,
                target_b,
                detail_a=details.get(acc_a),
                detail_b=details.get(acc_b),
            )
            st.dataframe(
                cast(list[dict[str, Any]], comparison_rows),
                hide_index=True,
                height=360,
                width="stretch",
            )

    # 6. Render Full Ranked Candidate Proteins Reference Table near the bottom.
    st.divider()
    primitives.section_eyebrow("Full Ranked Results")
    st.subheader("All Matching Candidate Proteins")

    bar_l, bar_r = st.columns([4.5, 1.2], vertical_alignment="center")
    scope_note = (
        "Direct Open Targets target-disease associations (overall_score >= 0.10; "
        "ontology-propagated indirect children are not pooled)."
    )
    if efo_filter is None:
        scope_note += (
            " Each protein displays its strongest matching disease association "
            "within the active filter."
        )
    bar_l.caption(scope_note)
    export_slug = efo_filter or (area_filter.replace(" ", "_") if area_filter else "all_targets")
    bar_r.download_button(
        "Export CSV",
        data=scoring.targets_to_csv_bytes(ranked),
        file_name=f"protein_atlas_{export_slug}.csv",
        mime="text/csv",
        width="stretch",
    )

    table_rows = _build_table_rows(ranked)
    st.dataframe(
        table_rows,
        hide_index=True,
        height=theme.SPACING.table_height_px,
        width="stretch",
        column_config={
            "Priority": st.column_config.NumberColumn(
                "Priority",
                format="%.2f",
                help="NULL-renormalized weighted Priority Score rounded to 2 decimals.",
            ),
            "UniProt ID": st.column_config.TextColumn("UniProt ID"),
            "Genetics": st.column_config.NumberColumn(
                "Genetics",
                format="%.2f",
                help=(
                    "Sum of Open Targets germline genetic_score and somatic_score (capped at 1.0)."
                ),
            ),
            "Overall": st.column_config.NumberColumn(
                "Overall",
                format="%.2f",
                help="Open Targets direct overall association score.",
            ),
            "LOEUF": st.column_config.NumberColumn(
                "LOEUF",
                format="%.2f",
                help=(
                    "gnomAD v4 LOEUF upper bound (lower = higher LoF intolerance; "
                    "clipped [0, 1.5])."
                ),
            ),
            "Tau": st.column_config.NumberColumn(
                "Tau",
                format="%.2f",
                help=(
                    "HPA Yanai Tau tissue specificity [0, 1]; NULL when max expression < 1.0 nTPM."
                ),
            ),
            "Top Organ": st.column_config.TextColumn(
                "Top Organ",
                help=(
                    "Highest-expressed HPA organ; (Vital) flags heart, liver, "
                    "kidney, bone marrow, or CNS."
                ),
            ),
            "AB Readiness": st.column_config.TextColumn(
                "AB Readiness",
                help="Authoritative Open Targets antibody tractability tier.",
            ),
            "Compartment": st.column_config.TextColumn(
                "Compartment",
                help=(
                    "HPA cell-line immunofluorescence coarse bucket (partial "
                    "primary tissue coverage)."
                ),
            ),
            "Ph3+ Drugs": st.column_config.NumberColumn(
                "Ph3+ Drugs",
                format="%d",
                help=(
                    "Uncapped distinct Phase 3+ drugs (includes historical "
                    "withdrawn Phase 3+ agents)."
                ),
            ),
            "All Drugs": st.column_config.NumberColumn(
                "All Drugs",
                format="%d",
                help="Uncapped distinct clinical drugs across all phases.",
            ),
            "Top Action": st.column_config.TextColumn(
                "Top Action",
                help=(
                    "Pharmacological action type of the highest-phase drug on "
                    "this protein (NULL if undrugged)."
                ),
            ),
            "ESM-2 Sim": st.column_config.NumberColumn(
                "ESM-2 Sim",
                format="%.3f",
                help=(
                    "Whitened ESM-2 cosine to nearest Phase 3+ drugged neighbor "
                    "(calibrated threshold >= 0.70; proteome p50 = 0.628)."
                ),
            ),
        },
    )

    # 7. Provide 1-click drill-down into Page 3 Target Deep-Dive below the table.
    drill_l, drill_r = st.columns([3.8, 1.4], vertical_alignment="bottom")
    option_labels = [_target_option_label(r) for r in ranked[:250]]
    with drill_l:
        chosen_inspect = st.selectbox(
            "Open full protein dossier (3D structure, ChEMBL pharmacology, expression)",
            options=option_labels,
            index=0,
            key="disc_inspect_select",
        )
    chosen_idx = option_labels.index(chosen_inspect)
    inspect_acc = str(ranked[chosen_idx]["uniprot_accession"])
    inspect_gene = primitives.fmt_value(ranked[chosen_idx].get("gene_symbol"))
    with drill_r:
        if st.button(
            f"Open {inspect_gene} Deep-Dive",
            type="primary",
            key="disc_open_deep_dive",
            width="stretch",
        ):
            state.open_target(inspect_acc)

    # 8. Render quiet borderless tonal Methodology and Scientific Notes at bottom.
    primitives.disclosure_note(
        "A drug target is a human protein linked to a disease that a medicine can bind to. "
        "Priority Scores are NULL-renormalized across non-missing components and rounded to 2 "
        "decimals (missing gnomAD LOEUF or unexpressed HPA Tau is omitted rather than imputed). "
        "Low LOEUF reflects systemic essentiality, which penalizes chronic-disease safety but "
        "often marks valid oncology targets. Top Action reports existing clinical ligands only; "
        "Open Targets genetic scores do not distinguish Gain-of-Function from Loss-of-Function "
        "therapeutic directionality.",
        label="Methodology and Scientific Notes",
    )


def render() -> None:
    """Render Page 1: Target Discovery."""
    summary = _load_workbench_summary()
    options = _load_filter_options()
    primitives.page_header(
        "Target Discovery",
        "Find Human Proteins Linked to Disease",
        (
            "A drug target is a human protein linked to a disease that a medicine can bind to. "
            f"Explore {primitives.fmt_number(summary['total_proteins'], decimals=0)} reviewed "
            f"human proteins across {primitives.fmt_number(summary['total_diseases'], decimals=0)} "
            f"diseases and {primitives.fmt_number(summary['total_drugs'], decimals=0)} clinical "
            "drugs to spot promising, under-explored candidates."
        ),
    )
    _render_discovery_workbench(options)
