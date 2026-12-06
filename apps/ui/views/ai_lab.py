"""Page 4: AI Lab and Open Targets Release Tracker.

Organized into 4 clean tabs:
Tab 1: Whitened ESM-2 Druggability Transfer (sequence-homology hypothesis generator)
Tab 2: ClinVar Zero-Shot Benchmark (global_2star_plus ROC/PR + per-gene scatter)
Tab 3: Open Targets Release Tracker (epoch-safe mart_release_diff + 26.03 migration note)
Tab 4: Honest LLM Faithfulness Audit (93% faithfulness, same-model caveat, real failures)
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import plotly.graph_objects as go  # pyright: ignore[reportMissingTypeStubs]
import streamlit as st

from apps.ui import data, state, theme
from apps.ui.components import primitives


@st.cache_data(ttl="6h", show_spinner=False)
def _load_transfer_areas() -> list[str]:
    return data.fetch_transfer_therapeutic_areas(state.get_conn())


@st.cache_data(ttl="6h", show_spinner=False)
def _load_transfer_rows(
    clinical_status: str,
    therapeutic_area: str | None,
    min_sim: float,
    exclude_truncated: bool,
) -> list[dict[str, Any]]:
    return data.fetch_druggability_transfer(
        state.get_conn(),
        clinical_status=clinical_status,
        therapeutic_area=therapeutic_area,
        min_similarity=min_sim,
        exclude_truncated=exclude_truncated,
    )


@st.cache_data(ttl="6h", show_spinner=False)
def _load_benchmark() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return data.fetch_variant_benchmark(state.get_conn())


@st.cache_data(ttl="6h", show_spinner=False)
def _load_release_diff() -> list[dict[str, Any]]:
    return data.fetch_release_diff(state.get_conn())


@st.cache_data(ttl="6h", show_spinner=False)
def _load_llm_eval() -> list[dict[str, Any]]:
    return data.fetch_llm_eval_summary(state.get_conn())


def build_transfer_scatter(rows: Sequence[Mapping[str, Any]]) -> go.Figure:
    """Plot whitened ESM-2 similarity vs. human genetic support for transfer candidates."""
    fig = go.Figure()
    for status, color in (
        ("Undrugged", theme.CHROME.ink_primary),
        ("Early Clinical (Ph1-2)", theme.SEMANTIC.protein),
    ):
        pts = [r for r in rows if r.get("candidate_clinical_status") == status]
        if not pts:
            continue
        xs = [float(r["esm2_similarity"]) for r in pts]
        ys = [
            min(
                1.0,
                float(r.get("max_genetic_score") or 0.0) + float(r.get("max_somatic_score") or 0.0),
            )
            for r in pts
        ]
        custom = [
            [
                primitives.fmt_value(r.get("gene_symbol")),
                str(r["undrugged_accession"]),
                primitives.fmt_value(r.get("top_disease_name")),
                primitives.fmt_value(r.get("neighbor_gene_symbol")),
                primitives.fmt_value(r.get("neighbor_top_drug_name")),
                primitives.fmt_number(r.get("esm2_similarity"), decimals=3),
                primitives.fmt_number(r.get("neighbor_drug_pchembl"), decimals=2),
                primitives.fmt_value(r.get("neighbor_drug_pchembl_type")),
            ]
            for r in pts
        ]
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scattergl(
                name=f"{status} ({len(pts):,})",
                x=xs,
                y=ys,
                mode="markers",
                customdata=custom,
                marker={"size": 7.5, "color": color, "opacity": 0.78},
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "Disease: %{customdata[2]}<br>"
                    "Drugged Neighbor: %{customdata[3]} via %{customdata[4]}<br>"
                    "Whitened ESM-2 Sim: %{customdata[5]} | "
                    "Neighbor pChEMBL: %{customdata[6]} (%{customdata[7]})"
                    "<extra></extra>"
                ),
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=350,
        legend_mode="top",
        grid_axis="both",
        x_title="Whitened ESM-2 Cosine Similarity (>= 0.70 calibrated; p50 = 0.628)",
        y_title="Human Genetic Support (Germline + Somatic)",
    )
    theme.add_reference_line(fig, axis="x", value=0.70, label="Calibrated cutoff (0.70)")
    return fig


def build_roc_curve_chart(curves: Sequence[Mapping[str, Any]], roc_auc: float | None) -> go.Figure:
    """Build monochrome ROC curve with random-classifier diagonal baseline."""
    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Scatter(
            name="Random baseline (0.50)",
            x=[0.0, 1.0],
            y=[0.0, 1.0],
            mode="lines",
            line={"color": theme.CHROME.border_subtle, "width": 1.2, "dash": "dash"},
            hoverinfo="skip",
        )
    )
    if curves:
        auc_txt = primitives.fmt_number(roc_auc, decimals=3)
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name=f"ESM-2 Zero-Shot (AUROC {auc_txt})",
                x=[float(c["fpr"]) for c in curves],
                y=[float(c["tpr"]) for c in curves],
                mode="lines",
                line={"color": theme.CHROME.ink_primary, "width": 2.2},
                hovertemplate="FPR: %{x:.3f}<br>TPR: %{y:.3f}<extra></extra>",
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=330,
        legend_mode="top",
        grid_axis="both",
        x_title="False Positive Rate (1 - Specificity)",
        y_title="True Positive Rate (Sensitivity)",
    )
    fig.update_xaxes(range=[0.0, 1.0])  # pyright: ignore[reportUnknownMemberType]
    fig.update_yaxes(range=[0.0, 1.02])  # pyright: ignore[reportUnknownMemberType]
    return fig


def build_pr_curve_chart(
    curves: Sequence[Mapping[str, Any]], pr_auc: float | None, prevalence: float
) -> go.Figure:
    """Build monochrome Precision-Recall curve with prevalence reference line."""
    fig = go.Figure()
    if curves:
        pr_txt = primitives.fmt_number(pr_auc, decimals=3)
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name=f"ESM-2 Zero-Shot (PR-AUC {pr_txt})",
                x=[float(c["recall_val"]) for c in curves],
                y=[float(c["precision_val"]) for c in curves],
                mode="lines",
                line={"color": theme.CHROME.ink_primary, "width": 2.2},
                hovertemplate="Recall: %{x:.3f}<br>Precision: %{y:.3f}<extra></extra>",
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=330,
        legend_mode="top",
        grid_axis="both",
        x_title="Recall (Sensitivity)",
        y_title="Precision (Positive Predictive Value)",
    )
    fig.update_xaxes(range=[0.0, 1.0])  # pyright: ignore[reportUnknownMemberType]
    fig.update_yaxes(range=[0.0, 1.02])  # pyright: ignore[reportUnknownMemberType]
    theme.add_reference_line(
        fig, axis="y", value=prevalence, label=f"Prevalence ({prevalence:.2f})"
    )
    return fig


def build_per_gene_scatter(
    per_gene_rows: Sequence[Mapping[str, Any]], median_auc: float | None
) -> go.Figure:
    """Plot per-gene ROC-AUC against ClinVar variant count across qualifying genes."""
    fig = go.Figure()
    if per_gene_rows:
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Scatter(
                name="Qualifying Gene",
                x=[int(r["n_variants"]) for r in per_gene_rows],
                y=[float(r["roc_auc"]) for r in per_gene_rows],
                mode="markers",
                customdata=[
                    [
                        primitives.fmt_value(r.get("gene_symbol")),
                        str(r["uniprot_accession"]),
                        int(r["n_pathogenic"]),
                        int(r["n_benign"]),
                        primitives.fmt_number(r.get("roc_auc"), decimals=3),
                        primitives.fmt_number(r.get("pr_auc"), decimals=3),
                    ]
                    for r in per_gene_rows
                ],
                marker={"size": 7.5, "color": theme.SEMANTIC.protein, "opacity": 0.82},
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "ROC-AUC: %{customdata[4]} | PR-AUC: %{customdata[5]}<br>"
                    "Pathogenic: %{customdata[2]} | Benign: %{customdata[3]}<extra></extra>"
                ),
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=320,
        legend_mode="none",
        grid_axis="both",
        x_title="Evaluated ClinVar Missense Variants per Gene",
        y_title="Per-Gene ROC-AUC",
    )
    fig.update_yaxes(range=[0.45, 1.03])  # pyright: ignore[reportUnknownMemberType]
    if median_auc is not None:
        theme.add_reference_line(
            fig, axis="y", value=median_auc, label=f"Median per-gene ({median_auc:.3f})"
        )
    return fig


def build_release_shift_chart(disease_shifts: Sequence[Mapping[str, Any]]) -> go.Figure:
    """Plot histogram of material Open Targets disease evidence shifts (|delta| >= 0.15)."""
    deltas = [float(r["score_delta"]) for r in disease_shifts if r.get("score_delta") is not None]
    gains = [d for d in deltas if d > 0]
    drops = [d for d in deltas if d < 0]

    fig = go.Figure()
    if drops:
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Histogram(
                name=f"Score Reduced ({len(drops):,})",
                x=drops,
                marker_color=theme.SEMANTIC.disease,
                opacity=0.82,
                hovertemplate="Delta bin: %{x:.2f}<br>Pairs: %{y:,}<extra></extra>",
            )
        )
    if gains:
        fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
            go.Histogram(
                name=f"Score Increased ({len(gains):,})",
                x=gains,
                marker_color=theme.SEMANTIC.drug,
                opacity=0.82,
                hovertemplate="Delta bin: %{x:.2f}<br>Pairs: %{y:,}<extra></extra>",
            )
        )
    theme.apply_editorial_layout(
        fig,
        height=310,
        legend_mode="top",
        grid_axis="y",
        zero_axis="x",
        x_title="Association Score Delta (release_to - release_from, |delta| >= 0.15)",
        y_title="Protein-Disease Pair Count",
    )
    return fig


def build_llm_bucket_chart(eval_rows: Sequence[Mapping[str, Any]]) -> go.Figure:
    """Plot LLM rewrite faithfulness rate by UniProt function text length bucket."""
    by_bucket: dict[str, list[bool]] = defaultdict(list)
    for r in eval_rows:
        by_bucket[str(r["length_bucket"])].append(bool(r["is_faithful"]))

    buckets = sorted(by_bucket.keys())
    rates = [
        round(sum(1 for ok in by_bucket[b] if ok) / len(by_bucket[b]) * 100.0, 1) for b in buckets
    ]
    counts = [len(by_bucket[b]) for b in buckets]
    overall = (
        sum(1 for r in eval_rows if bool(r["is_faithful"])) / len(eval_rows) * 100.0
        if eval_rows
        else 0.0
    )

    fig = go.Figure()
    fig.add_trace(  # pyright: ignore[reportUnknownMemberType]
        go.Bar(
            x=buckets,
            y=rates,
            customdata=counts,
            marker_color=theme.CHROME.ink_primary,
            hovertemplate=(
                "<b>%{x}</b><br>Faithfulness: %{y:.1f}%<br>"
                "Sample size: %{customdata} proteins<extra></extra>"
            ),
        )
    )
    theme.apply_editorial_layout(
        fig,
        height=300,
        legend_mode="none",
        grid_axis="y",
        x_title="Source UniProt Function Length Bucket",
        y_title="Faithfulness Rate (%)",
    )
    fig.update_yaxes(range=[0.0, 105.0])  # pyright: ignore[reportUnknownMemberType]
    theme.add_reference_line(fig, axis="y", value=overall, label=f"Overall ({overall:.1f}%)")
    return fig


@st.fragment
def _render_tab_transfer() -> None:
    """Tab 1: Whitened ESM-2 Druggability Transfer explorer."""
    areas = _load_transfer_areas()
    with st.container(key="atlas_filter_bar"):
        c1, c2, c3, c4 = st.columns([2.0, 2.0, 1.8, 1.4], vertical_alignment="bottom")
        with c1:
            status_choice = st.segmented_control(
                "Candidate Clinical Status",
                options=("Undrugged", "Early Clinical (Ph1-2)", "All"),
                default="Undrugged",
                key="ai_tr_status",
                help="Defaults strictly to Undrugged proteins with zero clinical drug trials.",
            )
        with c2:
            area_choice = st.selectbox(
                "Therapeutic Area",
                options=["All therapeutic areas", *areas],
                index=0,
                key="ai_tr_area",
            )
        with c3:
            min_sim = st.slider(
                "Min Whitened ESM-2 Sim",
                min_value=0.70,
                max_value=0.95,
                value=0.70,
                step=0.02,
                key="ai_tr_sim",
                help=(
                    "All-but-the-top PCA-whitened cosine (PCs=3 removed). Calibrated cutoff "
                    ">= 0.70 yields 77.8% raw same-Pfam precision; proteome median p50 = 0.628."
                ),
            )
        with c4:
            excl_trunc = st.checkbox(
                "Exclude truncated",
                value=False,
                key="ai_tr_trunc",
                help="Hide candidate or neighbor pairs where sequence_length > 1,022 aa.",
            )

    rows = _load_transfer_rows(
        str(status_choice or "Undrugged"),
        None if area_choice == "All therapeutic areas" else area_choice,
        min_sim,
        excl_trunc,
    )

    unique_cands = len({r["undrugged_accession"] for r in rows})
    n_same_pfam = sum(1 for r in rows if bool(r.get("same_pfam_family")))
    sims = sorted(float(r["esm2_similarity"]) for r in rows)
    med_sim = sims[len(sims) // 2] if sims else None

    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Transfer Hypotheses",
                value=primitives.fmt_number(len(rows), decimals=0),
                caption="Candidate-neighbor pairs",
                help_text=(
                    "Genetically supported candidates paired with Phase 3+ non-withdrawn "
                    "small-molecule targets."
                ),
            ),
            primitives.KpiItem(
                label="Unique Candidates",
                value=primitives.fmt_number(unique_cands, decimals=0),
                caption=f"Scope: {status_choice or 'Undrugged'}",
                help_text="Distinct undrugged or early-clinical human proteins surfaced.",
            ),
            primitives.KpiItem(
                label="Shared Pfam Domain",
                value=primitives.fmt_number(n_same_pfam, decimals=0),
                caption="Full pfam_ids list overlap",
                help_text=(
                    "Pairs sharing at least one Pfam domain across their full "
                    "multi-domain architecture."
                ),
            ),
            primitives.KpiItem(
                label="Median Whitened Sim",
                value=primitives.fmt_number(med_sim, decimals=3),
                caption="Proteome baseline p50 = 0.628",
                help_text=(
                    "PCA-whitened ESM-2 cosine similarity (PCs=3 removed to correct "
                    "embedding anisotropy)."
                ),
            ),
        ]
    )

    if not rows:
        primitives.empty_state(
            "No druggability transfer hypotheses match these filters",
            "Lower the whitened similarity threshold or switch Therapeutic Area to All.",
        )
        return

    primitives.section_eyebrow("Sequence-Homology Hypothesis Landscape")
    st.caption(
        "Each dot pairs a genetically supported candidate with its closest Phase 3+ small-molecule "
        "drugged neighbor in whitened ESM-2 space."
    )
    st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
        build_transfer_scatter(rows),
        width="stretch",
        config=theme.plotly_config(interactive=True),
    )

    primitives.section_eyebrow("Candidate Transfer Hypotheses")
    tbl = [
        {
            "Candidate": primitives.fmt_value(r.get("gene_symbol")),
            "UniProt ID": str(r["undrugged_accession"]),
            "Status": str(r["candidate_clinical_status"]),
            "Top Disease": primitives.fmt_value(r.get("top_disease_name")),
            "Genetics": round(
                min(
                    1.0,
                    float(r.get("max_genetic_score") or 0.0)
                    + float(r.get("max_somatic_score") or 0.0),
                ),
                2,
            ),
            "Whitened Sim": r.get("esm2_similarity"),
            "Shared Pfam": ", ".join(r["shared_pfam_ids"]) if r.get("shared_pfam_ids") else "-",
            "Drugged Neighbor": primitives.fmt_value(r.get("neighbor_gene_symbol")),
            "Representative Drug": primitives.fmt_value(r.get("neighbor_top_drug_name")),
            "pChEMBL": r.get("neighbor_drug_pchembl"),
            "Endpoint": primitives.fmt_value(r.get("neighbor_drug_pchembl_type")),
            "Action": primitives.fmt_value(r.get("neighbor_top_action_type")),
            "Truncated": (
                "Yes"
                if bool(r.get("candidate_was_truncated")) or bool(r.get("neighbor_was_truncated"))
                else "No"
            ),
        }
        for r in rows[:500]
    ]
    st.dataframe(
        tbl,
        hide_index=True,
        height=theme.SPACING.table_height_px,
        width="stretch",
        column_config={
            "Genetics": st.column_config.NumberColumn("Genetics", format="%.2f"),
            "Whitened Sim": st.column_config.NumberColumn("Whitened Sim", format="%.3f"),
            "pChEMBL": st.column_config.NumberColumn("pChEMBL", format="%.2f"),
        },
    )

    dl, dr = st.columns([3.8, 1.4], vertical_alignment="bottom")
    opts = [
        (
            f"{primitives.fmt_value(r.get('gene_symbol'))} ({r['undrugged_accession']}) <- "
            f"{primitives.fmt_value(r.get('neighbor_gene_symbol'))} "
            f"({primitives.fmt_number(r.get('esm2_similarity'), decimals=3)})"
        )
        for r in rows[:200]
    ]
    picked = dl.selectbox(
        "Inspect candidate in Target Deep-Dive", options=opts, index=0, key="ai_tr_pick"
    )
    picked_acc = str(rows[opts.index(picked)]["undrugged_accession"])
    picked_gene = primitives.fmt_value(rows[opts.index(picked)].get("gene_symbol"))
    if dr.button(f"Open {picked_gene} Deep-Dive", type="primary", key="ai_tr_go", width="stretch"):
        state.open_target(picked_acc)

    primitives.disclosure_note(
        "Hypothesis generator only: whitened ESM-2 similarity (>= 0.70, proteome p50 = 0.628) "
        "identifies global sequence homology, NOT guaranteed ligand binding. Caveats: "
        "(1) Pseudokinases share kinase folds without functional ATP pockets; "
        "(2) Shared non-catalytic adaptor domains such as SH2 (PF00017) do not transfer "
        "catalytic-pocket druggability; (3) A neighbor drug's inhibitor action does not "
        "confirm whether the candidate requires GoF inhibition or LoF rescue.",
        label="Scientific Caveats",
    )


@st.fragment
def _render_tab_benchmark() -> None:
    """Tab 2: ESM-2 Zero-Shot ClinVar ROC/PR Benchmark."""
    bench_rows, curve_rows = _load_benchmark()
    by_scope = {r["benchmark_scope"]: r for r in bench_rows if r["benchmark_scope"] != "per_gene"}
    per_gene = [r for r in bench_rows if r["benchmark_scope"] == "per_gene"]
    global_row = by_scope.get("global_2star_plus")
    mean_row = by_scope.get("macro_per_gene_mean")
    med_row = by_scope.get("macro_per_gene_median")

    global_curves = [c for c in curve_rows if c["benchmark_scope"] == "global_2star_plus"]
    prevalence = (
        float(global_row["n_pathogenic"]) / float(global_row["n_variants"])
        if global_row and int(global_row["n_variants"]) > 0
        else 0.5
    )

    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Global ROC-AUC (2+ Stars)",
                value=primitives.fmt_number(
                    global_row["roc_auc"] if global_row else None, decimals=3
                ),
                caption=f"n = {int(global_row['n_variants']):,} missense variants"
                if global_row
                else "-",
                help_text=(
                    "Pooled ROC-AUC of zero-shot ESM-2 masked-marginal LLR on 2+ star "
                    "ClinVar missense variants."
                ),
            ),
            primitives.KpiItem(
                label="Global PR-AUC (2+ Stars)",
                value=primitives.fmt_number(
                    global_row["pr_auc"] if global_row else None, decimals=3
                ),
                caption=f"Pathogenic prevalence: {prevalence:.1%}",
                help_text=(
                    "Area under the Precision-Recall curve across the global 2+ star "
                    "ClinVar cohort."
                ),
            ),
            primitives.KpiItem(
                label="Per-Gene Median ROC-AUC",
                value=primitives.fmt_number(med_row["roc_auc"] if med_row else None, decimals=3),
                caption=f"{len(per_gene):,} qualifying genes",
                help_text=(
                    "Median within-gene ROC-AUC across genes with sufficient pathogenic "
                    "and benign 2+ star variants."
                ),
            ),
            primitives.KpiItem(
                label="Per-Gene Mean ROC-AUC",
                value=primitives.fmt_number(mean_row["roc_auc"] if mean_row else None, decimals=3),
                caption="Macro-averaged across genes",
                help_text=(
                    "Unweighted mean within-gene ROC-AUC preventing high-volume genes "
                    "from dominating."
                ),
            ),
        ]
    )

    c_roc, c_pr = st.columns(2, gap="large", vertical_alignment="top")
    with c_roc:
        primitives.section_eyebrow("Global ROC Curve (2+ Stars)")
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_roc_curve_chart(
                global_curves, float(global_row["roc_auc"]) if global_row else None
            ),
            width="stretch",
            config=theme.plotly_config(interactive=False),
        )
    with c_pr:
        primitives.section_eyebrow("Global Precision-Recall Curve (2+ Stars)")
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_pr_curve_chart(
                global_curves,
                float(global_row["pr_auc"]) if global_row else None,
                prevalence,
            ),
            width="stretch",
            config=theme.plotly_config(interactive=False),
        )

    st.divider()
    pg_l, pg_r = st.columns([1.05, 1.0], gap="large", vertical_alignment="top")
    with pg_l:
        primitives.section_eyebrow(f"Per-Gene Performance ({len(per_gene):,} Genes)")
        st.caption(
            "Each point shows one human gene's within-gene ROC-AUC vs. evaluated variant count."
        )
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_per_gene_scatter(per_gene, float(med_row["roc_auc"]) if med_row else None),
            width="stretch",
            config=theme.plotly_config(interactive=True),
        )
    with pg_r:
        primitives.section_eyebrow("Per-Gene Benchmark Table")
        st.caption("Sorted by within-gene ROC-AUC descending.")
        pg_tbl = [
            {
                "Gene": primitives.fmt_value(r.get("gene_symbol")),
                "UniProt ID": str(r["uniprot_accession"]),
                "Variants": int(r["n_variants"]),
                "Pathogenic": int(r["n_pathogenic"]),
                "Benign": int(r["n_benign"]),
                "ROC-AUC": float(r["roc_auc"]),
                "PR-AUC": float(r["pr_auc"]),
            }
            for r in per_gene
        ]
        st.dataframe(
            pg_tbl,
            hide_index=True,
            height=320,
            width="stretch",
            column_config={
                "ROC-AUC": st.column_config.NumberColumn("ROC-AUC", format="%.3f"),
                "PR-AUC": st.column_config.NumberColumn("PR-AUC", format="%.3f"),
            },
        )

    primitives.disclosure_note(
        "Non-clinical research benchmark only: zero-shot ESM-2 masked-marginal log-likelihood "
        "ratios measure evolutionary sequence conservation and are NOT validated for clinical "
        "genetic diagnosis, ACMG/AMP variant interpretation, or patient management.",
        label="Non-Clinical Research Disclaimer",
    )


@st.fragment
def _render_tab_release_tracker() -> None:
    """Tab 3: Epoch-safe Open Targets multi-release change tracker."""
    diffs = _load_release_diff()
    disease_shifts = [d for d in diffs if d["diff_type"] == "disease_evidence_shift"]
    drug_changes = [d for d in diffs if d["diff_type"] == "drug_phase_change"]

    n_gains = sum(1 for d in disease_shifts if float(d.get("score_delta") or 0.0) > 0.0)
    n_drops = sum(1 for d in disease_shifts if float(d.get("score_delta") or 0.0) < 0.0)
    drug_pairs = sorted(
        {f"{d['release_from']} -> {d['release_to']} ({d['schema_epoch']})" for d in drug_changes}
    )
    drug_caption = ", ".join(drug_pairs) if drug_pairs else "Same-epoch pairs only"

    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Material Disease Shifts",
                value=primitives.fmt_number(len(disease_shifts), decimals=0),
                caption="|score_delta| >= 0.15",
                help_text=(
                    "Protein-disease pairs with a material Open Targets score change "
                    "across consecutive releases."
                ),
            ),
            primitives.KpiItem(
                label="Evidence Gains",
                value=primitives.fmt_number(n_gains, decimals=0),
                caption="delta >= +0.15",
                help_text=(
                    "Target-disease links gaining >= 0.15 association score between releases."
                ),
            ),
            primitives.KpiItem(
                label="Evidence Reductions",
                value=primitives.fmt_number(n_drops, decimals=0),
                caption="delta <= -0.15",
                help_text=(
                    "Target-disease links losing >= 0.15 association score between releases."
                ),
            ),
            primitives.KpiItem(
                label="Same-Epoch Drug Shifts",
                value=primitives.fmt_number(len(drug_changes), decimals=0),
                caption=drug_caption,
                help_text=(
                    "Clinical phase transitions computed strictly within compatible "
                    "Open Targets schema epochs."
                ),
            ),
        ]
    )

    if disease_shifts:
        primitives.section_eyebrow("Material Disease Evidence Shift Distribution")
        st.caption("Distribution of Open Targets association score changes with |delta| >= 0.15.")
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_release_shift_chart(disease_shifts),
            width="stretch",
            config=theme.plotly_config(interactive=False),
        )

    c_dis, c_drg = st.columns([1.2, 1.0], gap="large", vertical_alignment="top")
    with c_dis:
        primitives.section_eyebrow(f"Disease Evidence Shifts ({len(disease_shifts):,})")
        if disease_shifts:
            ds_tbl = [
                {
                    "Releases": f"{d['release_from']} -> {d['release_to']}",
                    "Gene": primitives.fmt_value(d.get("gene_symbol")),
                    "Disease": primitives.fmt_value(d.get("disease_name")),
                    "Old": d.get("score_old"),
                    "New": d.get("score_new"),
                    "Delta": d.get("score_delta"),
                    "Change": str(d["change_label"]),
                }
                for d in disease_shifts[:400]
            ]
            st.dataframe(
                ds_tbl,
                hide_index=True,
                height=340,
                width="stretch",
                column_config={
                    "Old": st.column_config.NumberColumn("Old", format="%.2f"),
                    "New": st.column_config.NumberColumn("New", format="%.2f"),
                    "Delta": st.column_config.NumberColumn("Delta", format="%+.2f"),
                },
            )
        else:
            primitives.empty_state(
                "No material disease shifts recorded", "Run multi-release ingestion to populate."
            )
    with c_drg:
        primitives.section_eyebrow(f"Same-Epoch Drug Phase Changes ({len(drug_changes):,})")
        if drug_changes:
            dr_tbl = [
                {
                    "Releases": f"{d['release_from']} -> {d['release_to']}",
                    "Epoch": str(d["schema_epoch"]),
                    "Gene": primitives.fmt_value(d.get("gene_symbol")),
                    "Drug": primitives.fmt_value(d.get("drug_name") or d.get("chembl_id")),
                    "Old Ph": d.get("phase_old"),
                    "New Ph": d.get("phase_new"),
                    "Label": str(d["change_label"]),
                }
                for d in drug_changes[:400]
            ]
            st.dataframe(dr_tbl, hide_index=True, height=340, width="stretch")
        else:
            primitives.empty_state(
                "No same-epoch drug phase transitions in current slice",
                (
                    "Transitions appear once two releases exist within the same "
                    "Open Targets schema epoch."
                ),
            )

    primitives.disclosure_note(
        "Open Targets 26.03 Schema Migration Callout: Open Targets retired the legacy known_drug "
        "table (25.03 / 25.09 / 25.12) and introduced clinical_target in release 26.03. "
        "mart_release_diff strictly partitions drug phase diffs by schema_epoch so cross-epoch "
        "25.x -> 26.03 breaks are never misreported as clinical advancements or failures.",
        label="Schema Epoch Boundary Note",
    )


@st.fragment
def _render_tab_llm_audit() -> None:
    """Tab 4: Honest LLM Faithfulness Audit Card."""
    eval_rows = _load_llm_eval()
    if not eval_rows:
        primitives.empty_state(
            "No LLM faithfulness audit rows available",
            "Materialize llm_rewrite_eval and mart_llm_eval_summary to inspect audit metrics.",
        )
        return

    n_total = len(eval_rows)
    n_faith = sum(1 for r in eval_rows if bool(r["is_faithful"]))
    n_acc = sum(1 for r in eval_rows if bool(r["is_accessible"]))
    n_det = sum(1 for r in eval_rows if bool(r["deterministic_pass"]))
    model_id = primitives.fmt_value(eval_rows[0].get("eval_model_id"))

    primitives.kpi_strip(
        [
            primitives.KpiItem(
                label="Stratified Sample",
                value=primitives.fmt_number(n_total, decimals=0),
                caption="Short, medium, long text",
                help_text=(
                    "Stratified sample of reviewed human proteins audited against "
                    "source UniProt function_raw."
                ),
            ),
            primitives.KpiItem(
                label="Faithfulness Rate",
                value=f"{n_faith / n_total * 100.0:.1f}%",
                caption=f"{n_faith} / {n_total} zero unsupported claims",
                help_text=(
                    "Share of plain-English rewrites introducing zero invented biological claims."
                ),
            ),
            primitives.KpiItem(
                label="Accessibility Rate",
                value=f"{n_acc / n_total * 100.0:.1f}%",
                caption=f"{n_acc} / {n_total} plain-English pass",
                help_text="Share of rewrites rated clear and accessible without jargon.",
            ),
            primitives.KpiItem(
                label="Deterministic Rules",
                value=f"{n_det / n_total * 100.0:.1f}%",
                caption="Null parity, length, formatting",
                help_text=(
                    "Automated checks verifying zero em-dashes, zero tag leaks, "
                    "tagline length, and NULL parity."
                ),
            ),
        ]
    )

    c_bar, c_fail = st.columns([0.95, 1.35], gap="large", vertical_alignment="top")
    with c_bar:
        primitives.section_eyebrow("Faithfulness by Source Text Length")
        st.caption(f"Evaluated with {model_id}.")
        st.plotly_chart(  # pyright: ignore[reportUnknownMemberType]
            build_llm_bucket_chart(eval_rows),
            width="stretch",
            config=theme.plotly_config(interactive=False),
        )
    with c_fail:
        failures = [r for r in eval_rows if not bool(r["is_faithful"])]
        primitives.section_eyebrow(f"Audited Failure Cases ({len(failures):,})")
        st.caption(
            "Real rewrites flagged for unsupported claims, shown transparently rather than hidden."
        )
        if failures:
            fail_tbl = [
                {
                    "Gene": primitives.fmt_value(r.get("gene_symbol")),
                    "UniProt ID": str(r["uniprot_accession"]),
                    "Bucket": str(r["length_bucket"]),
                    "Unsupported Claims": primitives.fmt_value(r.get("unsupported_claims_json")),
                    "Judge Rationale": primitives.fmt_value(r.get("rationale")),
                }
                for r in failures
            ]
            st.dataframe(fail_tbl, hide_index=True, height=300, width="stretch")
        else:
            primitives.empty_state(
                "Zero faithfulness failures in this sample",
                "Every evaluated rewrite matched source UniProt function_raw.",
            )

    primitives.disclosure_note(
        "Same-Model Judge Caveat: Faithfulness auditing used the same LLM family as generation, "
        "which can under-report subtle hallucinations compared with domain-expert review. "
        "Target Deep-Dive therefore always displays authoritative UniProt function_raw as "
        "primary text and places the plain-English AI summary in a labeled expander.",
        label="Evaluation Methodology Caveat",
    )


def render() -> None:
    """Render Page 4: AI Lab and Release Tracker."""
    primitives.page_header(
        "AI Lab and Releases",
        "ML Validation and Open Targets Release Tracker",
        (
            "Inspect whitened ESM-2 druggability transfer hypotheses, zero-shot ClinVar "
            "benchmarks, epoch-safe release changes, and our 93% LLM faithfulness audit."
        ),
    )
    tab_tr, tab_bm, tab_rel, tab_llm = st.tabs(
        [
            "Druggability Transfer",
            "ClinVar Benchmark",
            "Release Tracker",
            "LLM Faithfulness Audit",
        ]
    )
    with tab_tr:
        _render_tab_transfer()
    with tab_bm:
        _render_tab_benchmark()
    with tab_rel:
        _render_tab_release_tracker()
    with tab_llm:
        _render_tab_llm_audit()
