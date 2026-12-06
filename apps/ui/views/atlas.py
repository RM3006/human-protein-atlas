"""Page 2: Proteome Atlas (20,429-protein ESM-2 UMAP Explorer).

Visual-first layout:
1 clean control row (Color By, Search/Highlight, Clinical Scope, Map Options popover) ->
4 plain-English KPI cards (? tooltips) -> Full-width WebGL 20k UMAP with lasso/box select ->
Fold-Enrichment Cluster Profiler (bar chart + aligned table, n >= 3 vs. proteome background) ->
Selected proteins drill-down table -> Borderless Methodology and Scientific Notes.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, cast

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import streamlit as st

from apps.ui import data, enrichment, state, theme
from apps.ui.components import primitives

_COLOR_BY_OPTIONS: tuple[str, ...] = (
    "Small-Molecule Readiness",
    "Antibody Readiness",
    "Clinical Drug Phase",
    "Protein Family",
    "Top Reactome Pathway",
    "Organ Focus (HPA Tau)",
    "Gene Tolerance (LOEUF)",
    "Cell Location (HPA IF)",
)

_SCOPE_OPTIONS: tuple[str, ...] = ("All Proteins", "Drugged (Ph3+)", "Untapped")

_ENRICH_AXIS_OPTIONS: tuple[str, ...] = (
    "Reactome Pathway",
    "Protein Family",
    "SM Readiness",
    "AB Readiness",
)
_ENRICH_AXIS_FIELD: dict[str, str] = {
    "Reactome Pathway": "top_pathway_name",
    "Protein Family": "family_group",
    "SM Readiness": "sm_tractability_tier",
    "AB Readiness": "ab_tractability_tier",
}

_PRESET_CLUSTERS: tuple[str, ...] = (
    "None (use lasso/box)",
    "Enzymes",
    "Receptors",
    "Ion channels",
    "Approved / Ph3+ Drug Targets",
)


@st.cache_data(ttl="6h", show_spinner="Loading 20,429-protein atlas...")
def _load_atlas_points() -> list[dict[str, Any]]:
    return data.fetch_atlas_points_v2(state.get_conn())


def _clinical_phase_label(max_phase: Any) -> str:
    """Map numeric max_drug_phase to a plain-English clinical bucket."""
    if max_phase is None:
        return "Untapped (No Clinical Drug)"
    phase = int(max_phase)
    if phase >= 4:
        return "Approved (Phase 4)"
    if phase == 3:
        return "Late Clinical (Phase 3)"
    if phase >= 0:
        return "Early Clinical (Phase 1-2)"
    return "Untapped (No Clinical Drug)"


def _row_hover_data(row: Mapping[str, Any]) -> list[str]:
    """Assemble customdata fields for crisp UMAP hovercards."""
    return [
        str(row["uniprot_accession"]),
        primitives.fmt_value(row.get("gene_symbol")),
        primitives.fmt_value(row.get("protein_name")),
        primitives.fmt_value(row.get("family_group")),
        primitives.fmt_value(row.get("top_pathway_name")),
        primitives.fmt_value(row.get("sm_tractability_tier")),
        primitives.fmt_value(row.get("ab_tractability_tier")),
        primitives.fmt_number(row.get("total_drugs_phase3plus"), decimals=0),
        primitives.fmt_number(row.get("tissue_specificity_tau"), decimals=2),
        primitives.fmt_number(row.get("loeuf_score"), decimals=2),
        "Yes (>1,022 aa)" if row.get("was_truncated") else "No",
    ]


_UMAP_HOVER = (
    "<b>%{customdata[1]}</b> (%{customdata[0]})<br>"
    "%{customdata[2]}<br>"
    "Family: %{customdata[3]} | Pathway: %{customdata[4]}<br>"
    "SM: %{customdata[5]} | AB: %{customdata[6]}<br>"
    "Ph3+ Drugs: %{customdata[7]} | Tau: %{customdata[8]} | LOEUF: %{customdata[9]}<br>"
    "Truncated (>1,022 aa): %{customdata[10]}<extra></extra>"
)


def build_atlas_umap(
    rows: Sequence[Mapping[str, Any]],
    *,
    color_by: str,
    highlight_accessions: frozenset[str] = frozenset(),
    hide_null_overlay: bool = False,
) -> go.Figure:
    """Build WebGL UMAP scatter with strict single-overlay semantic coloring."""
    fig = go.Figure()

    # 1. Handle continuous overlays (Tau monochrome, LOEUF crimson risk) with NULL gray layer.
    if color_by in ("Organ Focus (HPA Tau)", "Gene Tolerance (LOEUF)"):
        is_tau = color_by == "Organ Focus (HPA Tau)"
        field = "tissue_specificity_tau" if is_tau else "loeuf_score"
        cb_title = "HPA Tau" if is_tau else "gnomAD LOEUF"
        colorscale = (
            list(theme.CONTINUOUS_MONOCHROME_SCALE) if is_tau else list(theme.CONTINUOUS_RISK_SCALE)
        )

        null_rows = [r for r in rows if r.get(field) is None]
        valid_rows = [r for r in rows if r.get(field) is not None]

        if null_rows and not hide_null_overlay:
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scattergl(
                    name="Unmeasured (NULL)",
                    x=[float(r["umap_x"]) for r in null_rows],
                    y=[float(r["umap_y"]) for r in null_rows],
                    mode="markers",
                    customdata=[_row_hover_data(r) for r in null_rows],
                    marker={"size": 3.5, "color": theme.SEMANTIC.null_gray, "opacity": 0.45},
                    hovertemplate=_UMAP_HOVER,
                )
            )
        if valid_rows:
            raw_vals = [float(r[field]) for r in valid_rows]
            # For LOEUF, invert so lower LOEUF (higher constraint/risk) maps toward crimson.
            if is_tau:
                color_vals = [min(max(v, 0.0), 1.0) for v in raw_vals]
                cmin, cmax = 0.0, 1.0
                reversescale = False
            else:
                color_vals = [min(max(v, 0.0), 1.5) for v in raw_vals]
                cmin, cmax = 0.0, 1.5
                reversescale = True
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scattergl(
                    name=cb_title,
                    x=[float(r["umap_x"]) for r in valid_rows],
                    y=[float(r["umap_y"]) for r in valid_rows],
                    mode="markers",
                    customdata=[_row_hover_data(r) for r in valid_rows],
                    marker={
                        "size": 4.2,
                        "color": color_vals,
                        "colorscale": colorscale,
                        "reversescale": reversescale,
                        "cmin": cmin,
                        "cmax": cmax,
                        "opacity": 0.82,
                        "colorbar": {
                            "title": cb_title,
                            "thickness": 12,
                            "len": 0.65,
                            "outlinewidth": 0,
                        },
                    },
                    hovertemplate=_UMAP_HOVER,
                )
            )
    else:
        # 2. Group categorical overlays with explicit ordered palette and neutral gray NULLs.
        groups: dict[str, list[Mapping[str, Any]]] = {}
        color_lookup: dict[str, str] = {}
        ordered_labels: list[str] = []

        if color_by == "Small-Molecule Readiness":
            ordered_labels = [
                "None",
                "Predicted Tractable",
                "Discovery Precedence",
                "Clinical Precedence",
            ]
            color_lookup = dict(theme.TRACTABILITY_COLORS)
            for r in rows:
                lbl = str(r.get("sm_tractability_tier") or "None")
                groups.setdefault(lbl, []).append(r)
        elif color_by == "Antibody Readiness":
            ordered_labels = [
                "None",
                "Predicted Med/Low-Conf",
                "Predicted High-Conf Surface/Secreted",
                "Clinical Precedence",
            ]
            color_lookup = dict(theme.TRACTABILITY_COLORS)
            for r in rows:
                lbl = str(r.get("ab_tractability_tier") or "None")
                groups.setdefault(lbl, []).append(r)
        elif color_by == "Clinical Drug Phase":
            ordered_labels = [
                "Untapped (No Clinical Drug)",
                "Early Clinical (Phase 1-2)",
                "Late Clinical (Phase 3)",
                "Approved (Phase 4)",
            ]
            color_lookup = dict(theme.CLINICAL_PHASE_COLORS)
            for r in rows:
                lbl = _clinical_phase_label(r.get("max_drug_phase"))
                groups.setdefault(lbl, []).append(r)
        else:
            field_map = {
                "Protein Family": "family_group",
                "Top Reactome Pathway": "top_pathway_name",
                "Cell Location (HPA IF)": "subcellular_compartment",
            }
            cat_field = field_map[color_by]
            counts = Counter(
                str(r.get(cat_field)).strip()
                for r in rows
                if r.get(cat_field) is not None
                and str(r.get(cat_field)).strip().lower()
                not in {"", "none", "unknown", "unclassified"}
            )
            top_cats = [name for name, _ in counts.most_common(10)]
            top_set = set(top_cats)
            for idx, name in enumerate(top_cats):
                color_lookup[name] = theme.ATLAS_CATEGORICAL_PALETTE[
                    idx % len(theme.ATLAS_CATEGORICAL_PALETTE)
                ]
            color_lookup["Other"] = theme.CHROME.ink_muted
            color_lookup["Unmapped / Unknown"] = theme.SEMANTIC.null_gray
            ordered_labels = ["Unmapped / Unknown", "Other", *reversed(top_cats)]
            for r in rows:
                raw_val = r.get(cat_field)
                cleaned = str(raw_val).strip() if raw_val is not None else ""
                if not cleaned or cleaned.lower() in {"none", "unknown", "unclassified"}:
                    lbl = "Unmapped / Unknown"
                elif cleaned in top_set:
                    lbl = cleaned
                else:
                    lbl = "Other"
                groups.setdefault(lbl, []).append(r)

        null_buckets = {"None", "Untapped (No Clinical Drug)", "Unmapped / Unknown"}
        for lbl in ordered_labels:
            pts = groups.get(lbl)
            if not pts:
                continue
            if hide_null_overlay and lbl in null_buckets:
                continue
            is_bg = lbl in null_buckets
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scattergl(
                    name=f"{lbl} ({len(pts):,})",
                    x=[float(r["umap_x"]) for r in pts],
                    y=[float(r["umap_y"]) for r in pts],
                    mode="markers",
                    customdata=[_row_hover_data(r) for r in pts],
                    marker={
                        "size": 3.4 if is_bg else 4.4,
                        "color": color_lookup.get(lbl, theme.SEMANTIC.null_gray),
                        "opacity": 0.42 if is_bg else 0.84,
                    },
                    hovertemplate=_UMAP_HOVER,
                )
            )

    # 3. Overlay crisp charcoal ring markers for searched or highlighted proteins.
    if highlight_accessions:
        hi_rows = [r for r in rows if str(r["uniprot_accession"]) in highlight_accessions]
        if hi_rows:
            fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
                go.Scattergl(
                    name=f"Highlighted ({len(hi_rows)})",
                    x=[float(r["umap_x"]) for r in hi_rows],
                    y=[float(r["umap_y"]) for r in hi_rows],
                    mode="markers",
                    customdata=[_row_hover_data(r) for r in hi_rows],
                    marker={
                        "size": 11,
                        "color": theme.CHROME.canvas_bg,
                        "line": {"width": 2.4, "color": theme.CHROME.ink_primary},
                    },
                    hovertemplate=_UMAP_HOVER,
                )
            )

    legend_mode = (
        "none" if color_by in ("Organ Focus (HPA Tau)", "Gene Tolerance (LOEUF)") else "right"
    )
    theme.apply_editorial_layout(
        fig,
        height=540,
        legend_mode=legend_mode,
        grid_axis="none",
        x_title="ESM-2 UMAP 1",
        y_title="ESM-2 UMAP 2",
    )
    fig.update_layout(dragmode="lasso")  # pyright: ignore[reportUnknownMemberType]
    fig.update_xaxes(showticklabels=False)  # pyright: ignore[reportUnknownMemberType]
    fig.update_yaxes(showticklabels=False)  # pyright: ignore[reportUnknownMemberType]
    return fig


def build_enrichment_chart(rows: Sequence[enrichment.EnrichmentRow]) -> go.Figure:
    """Build horizontal fold-enrichment bar chart with 1.0x proteome baseline."""
    subset = list(rows[:10])
    subset.reverse()

    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            y=[r.category for r in subset],
            x=[r.fold_enrichment for r in subset],
            orientation="h",
            customdata=[
                [r.selected_count, r.selected_pct, r.background_pct, r.fold_enrichment]
                for r in subset
            ],
            marker_color=theme.CHROME.ink_primary,
            hovertemplate=(
                "<b>%{y}</b><br>"
                "Fold Enrichment: %{customdata[3]:.2f}x<br>"
                "Cluster: %{customdata[0]} proteins (%{customdata[1]:.1f}%)<br>"
                "Proteome Baseline: %{customdata[2]:.1f}%<extra></extra>"
            ),
        )
    )
    theme.apply_editorial_layout(
        fig,
        height=340,
        legend_mode="none",
        grid_axis="x",
        x_title="Fold Enrichment vs. Full Human Proteome (x)",
    )
    theme.add_reference_line(
        fig, axis="x", value=1.0, label="Baseline (1.0x)", position="bottom right"
    )
    return fig


def _extract_selected_accessions(event: Any) -> list[str]:
    """Extract UniProt accessions from a Plotly lasso, box, or point click event."""
    selection = getattr(event, "selection", None)
    if not isinstance(selection, Mapping):
        return []
    selection_map = cast(Mapping[str, Any], selection)
    points = selection_map.get("points")
    if not isinstance(points, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for pt in cast(list[Any], points):
        if not isinstance(pt, Mapping):
            continue
        custom = cast(Mapping[str, Any], pt).get("customdata")
        if isinstance(custom, list) and custom:
            custom_list = cast(list[Any], custom)
            acc = str(custom_list[0])
            if acc not in seen:
                seen.add(acc)
                out.append(acc)
    return out


@st.fragment
def _render_atlas_workbench(all_points: list[dict[str, Any]]) -> None:
    """Isolated fragment for UMAP overlays, lasso enrichment, and protein drill-down."""
    families = sorted(
        {
            str(r["family_group"])
            for r in all_points
            if r.get("family_group") is not None and str(r["family_group"]).strip()
        }
    )

    # 1. Render ONE single high-contrast control row plus 'Map Options' popover.
    with st.container(key="atlas_filter_bar"):
        c_color, c_scope, c_search, c_opts = st.columns(
            [2.4, 2.0, 2.0, 1.3], vertical_alignment="bottom"
        )
        with c_color:
            color_by = st.selectbox(
                "Color Map By",
                options=_COLOR_BY_OPTIONS,
                index=0,
                key="atlas_color_by",
                help=(
                    "Overlay one biological dimension at a time. Cell Location uses HPA "
                    "cell-line immunofluorescence (incomplete primary tissue coverage)."
                ),
            )
        with c_scope:
            scope_choice = st.segmented_control(
                "Clinical Scope",
                options=_SCOPE_OPTIONS,
                default="All Proteins",
                key="atlas_scope",
                help="Filter visible points to all proteins, Phase 3+ drugged, or untapped.",
            )
        with c_search:
            search_text = st.text_input(
                "Highlight Protein",
                placeholder="EGFR, TP53, P00533...",
                key="atlas_search",
            )
        with c_opts, st.popover("Map Options", width="stretch"):
            primitives.section_eyebrow("Display Options")
            family_filter = st.multiselect(
                "Restrict to Protein Families",
                options=families,
                default=[],
                placeholder="All families",
                key="atlas_family_filter",
            )
            hide_null = st.checkbox(
                "Hide unmeasured / None background points",
                value=False,
                key="atlas_hide_null",
            )
            only_truncated = st.checkbox(
                "Show only truncated sequences (>1,022 aa)",
                value=False,
                key="atlas_only_trunc",
            )

    # 2. Filter visible points without mutating the full background needed for enrichment.
    visible = all_points
    if scope_choice == "Drugged (Ph3+)":
        visible = [r for r in visible if int(r.get("total_drugs_phase3plus") or 0) > 0]
    elif scope_choice == "Untapped":
        visible = [r for r in visible if int(r.get("total_drugs_phase3plus") or 0) == 0]
    if family_filter:
        fam_set = set(family_filter)
        visible = [r for r in visible if str(r.get("family_group") or "") in fam_set]
    if only_truncated:
        visible = [r for r in visible if bool(r.get("was_truncated"))]

    query = search_text.strip().lower()
    highlight_accs: set[str] = set()
    if query:
        for r in visible:
            gene = str(r.get("gene_symbol") or "").lower()
            acc = str(r.get("uniprot_accession") or "").lower()
            name = str(r.get("protein_name") or "").lower()
            if query in gene or query in acc or query in name:
                highlight_accs.add(str(r["uniprot_accession"]))

    # 3. Display 4 plain-English KPI cards with '?' tooltips.
    n_visible = len(visible)
    n_drugged = sum(1 for r in visible if int(r.get("total_drugs_phase3plus") or 0) > 0)
    n_truncated = sum(1 for r in visible if bool(r.get("was_truncated")))
    trunc_pct = (n_truncated / n_visible * 100.0) if n_visible else 0.0

    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Visible Human Proteins",
                value=primitives.fmt_number(n_visible, decimals=0),
                caption=f"Out of {len(all_points):,} mapped in ESM-2",
                help_text=(
                    "Reviewed human Swiss-Prot proteins positioned in 2D UMAP space from "
                    "1,280-dim ESM-2 sequence embeddings."
                ),
            ),
            primitives.KpiItem(
                label="Clinically Drugged (Ph3+)",
                value=primitives.fmt_number(n_drugged, decimals=0),
                caption="Phase 3 or approved agents",
                help_text=(
                    "Visible proteins targeted by at least one Phase 3 or approved clinical drug."
                ),
            ),
            primitives.KpiItem(
                label="Truncated (>1,022 aa)",
                value=f"{n_truncated:,} ({trunc_pct:.1f}%)",
                caption="ESM-2 context window limit",
                help_text=(
                    "Proteins longer than 1,022 amino acids were truncated to their N-terminal "
                    "1,022 residues during ESM-2 embedding (was_truncated = TRUE)."
                ),
            ),
            primitives.KpiItem(
                label="Search Matches",
                value=primitives.fmt_number(len(highlight_accs), decimals=0) if query else "-",
                caption="Ring-highlighted on map" if query else "Type a gene or UniProt ID",
                help_text=(
                    "Proteins matching your search query are outlined with a dark ring on the UMAP."
                ),
            ),
        ]
    )

    if not visible:
        primitives.empty_state(
            "No proteins match the active map filters",
            "Reset the clinical scope, family filter, or truncation toggle to restore the map.",
        )
        return

    # 4. Render interactive WebGL 20k UMAP front-and-center.
    primitives.section_eyebrow("ESM-2 Sequence Embedding Map")
    st.caption(
        "Drag with Lasso or Box Select to profile any cluster's biological enrichment against the "
        "full human proteome, or click a dot to inspect that protein."
    )
    umap_fig = build_atlas_umap(
        visible,
        color_by=color_by,
        highlight_accessions=frozenset(highlight_accs),
        hide_null_overlay=hide_null,
    )
    event = st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
        umap_fig,
        width="stretch",
        on_select="rerun",
        selection_mode=("points", "box", "lasso"),
        config=theme.plotly_config(interactive=True),
        key="atlas_umap_chart",
    )

    selected_accs = _extract_selected_accessions(event)
    by_acc = {str(r["uniprot_accession"]): r for r in all_points}

    # 5. Render Fold-Enrichment Cluster Profiler directly below the map.
    st.divider()
    prof_l, prof_r = st.columns([2.2, 2.0], vertical_alignment="bottom")
    with prof_l:
        primitives.section_eyebrow("Cluster Enrichment Profiler")
        st.subheader("What Is Enriched in This Cluster?")
    with prof_r:
        preset_choice = st.selectbox(
            "Quick cluster preset (or drag lasso/box on map above)",
            options=_PRESET_CLUSTERS,
            index=0,
            key="atlas_preset_cluster",
        )

    cluster_rows: list[dict[str, Any]]
    cluster_source_label: str
    if selected_accs:
        cluster_rows = [by_acc[a] for a in selected_accs if a in by_acc]
        cluster_source_label = f"Lasso / box selection ({len(cluster_rows):,} proteins)"
    elif preset_choice == "Approved / Ph3+ Drug Targets":
        cluster_rows = [r for r in all_points if int(r.get("total_drugs_phase3plus") or 0) > 0]
        cluster_source_label = (
            f"Preset: Approved / Ph3+ Drug Targets ({len(cluster_rows):,} proteins)"
        )
    elif preset_choice != "None (use lasso/box)":
        cluster_rows = [r for r in all_points if str(r.get("family_group") or "") == preset_choice]
        cluster_source_label = f"Preset: {preset_choice} ({len(cluster_rows):,} proteins)"
    elif highlight_accs:
        cluster_rows = [by_acc[a] for a in highlight_accs if a in by_acc]
        cluster_source_label = f"Search matches ({len(cluster_rows):,} proteins)"
    else:
        cluster_rows = []
        cluster_source_label = ""

    if len(cluster_rows) < enrichment.MIN_CLUSTER_CATEGORY_COUNT:
        if len(cluster_rows) > 0:
            single = cluster_rows[0]
            gene = primitives.fmt_value(single.get("gene_symbol"))
            acc = str(single["uniprot_accession"])
            c_info, c_btn = st.columns([3.5, 1.3], vertical_alignment="center")
            c_info.caption(
                f"Selected {gene} ({acc}) - {primitives.fmt_value(single.get('protein_name'))}. "
                "Select at least 3 proteins with Lasso or Box Select to compute fold enrichment."
            )
            if c_btn.button(
                f"Open {gene} Deep-Dive",
                type="primary",
                key="atlas_single_open",
                width="stretch",
            ):
                state.open_target(acc)
        else:
            primitives.empty_state(
                "Drag a lasso or box on the map (or choose a quick preset above)",
                (
                    "Enrichment compares any selected group of 3 or more proteins against the "
                    "full human proteome baseline so large families do not dominate raw counts."
                ),
            )
    else:
        el_col, er_col = st.columns([1.05, 1.0], gap="large", vertical_alignment="top")
        with el_col:
            eh_l, eh_r = st.columns([1.2, 2.0], vertical_alignment="bottom")
            with eh_l:
                primitives.section_eyebrow("Fold Enrichment")
            with eh_r:
                enrich_axis = st.segmented_control(
                    "Enrichment Dimension",
                    options=_ENRICH_AXIS_OPTIONS,
                    default="Reactome Pathway",
                    key="atlas_enrich_axis",
                    label_visibility="collapsed",
                )
            axis_field = _ENRICH_AXIS_FIELD.get(
                str(enrich_axis or "Reactome Pathway"), "top_pathway_name"
            )
            enriched = enrichment.compute_cluster_enrichment(
                all_points, cluster_rows, field=axis_field
            )
            st.caption(
                f"{cluster_source_label} vs. {len(all_points):,}-protein background "
                "(categories with n >= 3)."
            )
            if enriched:
                st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
                    build_enrichment_chart(enriched),
                    width="stretch",
                    config=theme.plotly_config(interactive=False),
                )
            else:
                primitives.empty_state(
                    "No categories meet the n >= 3 enrichment threshold",
                    "Expand your selection or switch the enrichment dimension.",
                )

        with er_col:
            primitives.section_eyebrow("Enrichment Breakdown")
            st.caption(
                "Fold Enrichment = (Cluster Share) / (Full Proteome Share). "
                "Values > 1.0x are over-represented."
            )
            if enriched:
                enrich_table = [
                    {
                        "Category": r.category,
                        "Cluster (n)": r.selected_count,
                        "Cluster %": r.selected_pct,
                        "Proteome %": r.background_pct,
                        "Fold (x)": r.fold_enrichment,
                    }
                    for r in enriched
                ]
                st.dataframe(
                    cast(list[dict[str, Any]], enrich_table),
                    hide_index=True,
                    height=340,
                    width="stretch",
                    column_config={
                        "Cluster %": st.column_config.NumberColumn("Cluster %", format="%.1f%%"),
                        "Proteome %": st.column_config.NumberColumn("Proteome %", format="%.1f%%"),
                        "Fold (x)": st.column_config.NumberColumn("Fold (x)", format="%.2fx"),
                    },
                )

    # 6. Render reference table and 1-click drill-down for active cluster or search matches.
    table_source = cluster_rows if cluster_rows else visible[:200]
    st.divider()
    primitives.section_eyebrow("Cluster and Atlas Reference")
    st.subheader(
        f"Selected Proteins ({len(cluster_rows):,})"
        if cluster_rows
        else "Browse Mapped Proteins (Top 200 Shown)"
    )

    ref_rows = [
        {
            "Gene": primitives.fmt_value(r.get("gene_symbol")),
            "UniProt ID": str(r["uniprot_accession"]),
            "Protein": primitives.fmt_value(r.get("protein_name")),
            "Family": primitives.fmt_value(r.get("family_group")),
            "Top Pathway": primitives.fmt_value(r.get("top_pathway_name")),
            "SM Readiness": primitives.fmt_value(r.get("sm_tractability_tier")),
            "AB Readiness": primitives.fmt_value(r.get("ab_tractability_tier")),
            "Cell Location": primitives.fmt_value(r.get("subcellular_compartment")),
            "Ph3+ Drugs": int(r.get("total_drugs_phase3plus") or 0),
            "Tau": r.get("tissue_specificity_tau"),
            "LOEUF": r.get("loeuf_score"),
            "Truncated": "Yes" if r.get("was_truncated") else "No",
        }
        for r in table_source[:500]
    ]
    st.dataframe(
        ref_rows,
        hide_index=True,
        height=380,
        width="stretch",
        column_config={
            "Tau": st.column_config.NumberColumn("Tau", format="%.2f"),
            "LOEUF": st.column_config.NumberColumn("LOEUF", format="%.2f"),
        },
    )

    drill_l, drill_r = st.columns([3.8, 1.4], vertical_alignment="bottom")
    pick_pool = table_source[:250]
    pick_labels = [
        f"{primitives.fmt_value(r.get('gene_symbol'))} ({r['uniprot_accession']}) | "
        f"{primitives.fmt_value(r.get('protein_name'))}"
        for r in pick_pool
    ]
    with drill_l:
        picked = st.selectbox(
            "Inspect a protein in Target Deep-Dive",
            options=pick_labels,
            index=0,
            key="atlas_drill_select",
        )
    picked_row = pick_pool[pick_labels.index(picked)]
    picked_acc = str(picked_row["uniprot_accession"])
    picked_gene = primitives.fmt_value(picked_row.get("gene_symbol"))
    with drill_r:
        if st.button(
            f"Open {picked_gene} Deep-Dive",
            type="primary",
            key="atlas_open_target",
            width="stretch",
        ):
            state.open_target(picked_acc)

    # 7. Render borderless Methodology and Scientific Notes at bottom.
    primitives.disclosure_note(
        "UMAP coordinates project 1,280-dimensional ESM-2 protein language model embeddings "
        "into 2D; spatial proximity reflects amino-acid sequence and domain homology rather than "
        "physical co-localization or shared disease etiology. Approximately 11.3% of reviewed "
        "human proteins exceed ESM-2's 1,022-residue window (was_truncated = TRUE) and are "
        "embedded from their N-terminal 1,022 residues. Cell Location reflects HPA cell-line "
        "immunofluorescence coverage, which does not span all primary human tissues. Missing "
        "LOEUF or Tau values render in neutral gray and are never imputed.",
        label="Methodology and Scientific Notes",
    )


def render() -> None:
    """Render Page 2: Proteome Atlas."""
    points = _load_atlas_points()
    primitives.page_header(
        "Proteome Atlas",
        f"Map of All {len(points):,} Human Proteins",
        (
            "Every dot is a human protein positioned by amino-acid sequence similarity "
            "(ESM-2 UMAP). Color the map by drug readiness, organ focus, or Reactome pathway, "
            "and drag a lasso or box to profile biological enrichment."
        ),
    )
    _render_atlas_workbench(points)
