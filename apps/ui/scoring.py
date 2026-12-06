"""Pure target prioritization scoring and comparison transforms for Page 1.

Implements the transparent, user-adjustable Target Priority Score with strict
NULL renormalization (missing gnomAD LOEUF or unexpressed HPA Tau is omitted
from the denominator rather than imputed) and whitened ESM-2 neighbor
calibration (threshold >= 0.70, proteome p50 = 0.628).
"""

import csv
import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from apps.ui.components import primitives

EvidenceMode = Literal["human_genetics", "overall"]

LOEUF_CLIP_MAX: float = 1.5
WHITENED_SIM_THRESHOLD: float = 0.70
WHITENED_SIM_P50: float = 0.628
VITAL_ORGAN_TAU_MULTIPLIER: float = 0.75
SAFETY_LIABILITY_MULTIPLIER: float = 0.50
SAFETY_LIABILITY_NO_LOEUF_SCORE: float = 0.25

SM_TIER_SCORES: dict[str, float] = {
    "Clinical Precedence": 1.00,
    "Discovery Precedence": 0.80,
    "Predicted Tractable": 0.55,
    "None": 0.00,
}

AB_TIER_SCORES: dict[str, float] = {
    "Clinical Precedence": 1.00,
    "Predicted High-Conf Surface/Secreted": 0.75,
    "Predicted Med/Low-Conf": 0.35,
    "None": 0.00,
}


@dataclass(frozen=True)
class PriorityWeights:
    """User-adjustable axis weights and evidence mode for Target Discovery."""

    evidence: float = 0.40
    safety: float = 0.25
    specificity: float = 0.20
    tractability: float = 0.15
    evidence_mode: EvidenceMode = "human_genetics"


@dataclass(frozen=True)
class PriorityBreakdown:
    """Computed priority score, raw sub-scores, and renormalized bar contributions."""

    priority_score: float | None
    evidence_score: float | None
    safety_score: float | None
    specificity_score: float | None
    tractability_score: float | None
    evidence_contrib: float
    safety_contrib: float
    specificity_contrib: float
    tractability_contrib: float
    available_axes: int


def _clean_float(value: Any) -> float | None:
    """Coerce numeric input to a finite float, or None when missing."""
    if value is None:
        return None
    numeric = float(value)
    if math.isnan(numeric) or math.isinf(numeric):
        return None
    return numeric


def human_genetics_score(row: Mapping[str, Any]) -> float:
    """Combine germline genetic and somatic scores, capped at 1.0."""
    genetic = _clean_float(row.get("genetic_score")) or 0.0
    somatic = _clean_float(row.get("somatic_score")) or 0.0
    return min(1.0, max(0.0, genetic + somatic))


def is_whitened_druggable_neighbor(sim: float | None) -> bool:
    """Return True when whitened ESM-2 drugged-neighbor cosine clears >= 0.70."""
    cleaned = _clean_float(sim)
    return cleaned is not None and cleaned >= WHITENED_SIM_THRESHOLD


def _evidence_component(row: Mapping[str, Any], mode: EvidenceMode) -> float | None:
    # 1. Use human germline plus somatic channels or the overall Open Targets score.
    if mode == "human_genetics":
        return human_genetics_score(row)
    overall = _clean_float(row.get("overall_score"))
    if overall is None:
        return None
    return min(1.0, max(0.0, overall))


def _safety_component(row: Mapping[str, Any]) -> float | None:
    # 1. Clip gnomAD LOEUF to [0, 1.5] so higher LoF tolerance maps toward 1.0.
    loeuf = _clean_float(row.get("loeuf_score"))
    loeuf_norm = (
        (min(max(loeuf, 0.0), LOEUF_CLIP_MAX) / LOEUF_CLIP_MAX) if loeuf is not None else None
    )
    has_liability = bool(row.get("has_safety_liability"))
    # 2. Penalize known Open Targets safety liabilities; preserve NULL when unmeasured.
    if has_liability:
        if loeuf_norm is None:
            return SAFETY_LIABILITY_NO_LOEUF_SCORE
        return loeuf_norm * SAFETY_LIABILITY_MULTIPLIER
    return loeuf_norm


def _specificity_component(row: Mapping[str, Any]) -> float | None:
    # 1. Preserve NULL when gene is below HPA 1.0 nTPM detection floor.
    tau = _clean_float(row.get("tissue_specificity_tau"))
    if tau is None:
        return None
    clamped = min(1.0, max(0.0, tau))
    # 2. Attenuate specificity credit when top organ is a vital toxicity organ.
    if bool(row.get("is_vital_organ_top_tissue")):
        return clamped * VITAL_ORGAN_TAU_MULTIPLIER
    return clamped


def _tractability_component(row: Mapping[str, Any]) -> float:
    # 1. Score tiered small-molecule and antibody tractability from Open Targets.
    sm_tier = str(row.get("sm_tractability_tier") or "None")
    ab_tier = str(row.get("ab_tractability_tier") or "None")
    sm_val = SM_TIER_SCORES.get(sm_tier, 0.0)
    ab_val = AB_TIER_SCORES.get(ab_tier, 0.0)
    # 2. Add modality and whitened ESM-2 homology floors when pockets are unannotated.
    modality_floor = (
        0.50
        if bool(row.get("has_protac_tractability")) or bool(row.get("has_other_clinical_modality"))
        else 0.0
    )
    esm_floor = (
        0.45 if is_whitened_druggable_neighbor(row.get("nearest_drugged_neighbor_sim")) else 0.0
    )
    return max(sm_val, ab_val, modality_floor, esm_floor)


def compute_priority_breakdown(
    row: Mapping[str, Any], weights: PriorityWeights
) -> PriorityBreakdown:
    """Compute NULL-renormalized Target Priority Score rounded to 2 decimals."""
    # 1. Compute each normalized axis sub-score while keeping genuinely missing axes NULL.
    ev = _evidence_component(row, weights.evidence_mode)
    sf = _safety_component(row)
    sp = _specificity_component(row)
    tr = _tractability_component(row)

    # 2. Renormalize strictly across non-null components with positive weight.
    axis_pairs: tuple[tuple[str, float, float | None], ...] = (
        ("evidence", weights.evidence, ev),
        ("safety", weights.safety, sf),
        ("specificity", weights.specificity, sp),
        ("tractability", weights.tractability, tr),
    )
    active = [(name, w, val) for name, w, val in axis_pairs if w > 0.0 and val is not None]

    contribs: dict[str, float] = {
        "evidence": 0.0,
        "safety": 0.0,
        "specificity": 0.0,
        "tractability": 0.0,
    }
    if not active:
        score: float | None = None
    else:
        total_w = sum(w for _, w, _ in active)
        raw = 0.0
        for name, w, val in active:
            part = (w / total_w) * val
            contribs[name] = round(part, 3)
            raw += part
        score = round(raw, 2)

    return PriorityBreakdown(
        priority_score=score,
        evidence_score=round(ev, 2) if ev is not None else None,
        safety_score=round(sf, 2) if sf is not None else None,
        specificity_score=round(sp, 2) if sp is not None else None,
        tractability_score=round(tr, 2),
        evidence_contrib=contribs["evidence"],
        safety_contrib=contribs["safety"],
        specificity_contrib=contribs["specificity"],
        tractability_contrib=contribs["tractability"],
        available_axes=len(active),
    )


def clinical_status_bucket(row: Mapping[str, Any]) -> str:
    """Return plain-English clinical development status for a human protein."""
    if int(row.get("total_drugs_phase3plus") or 0) > 0:
        return "Approved / Phase 3+"
    if int(row.get("total_drugs_any_phase") or 0) > 0:
        return "Early Clinical (Phase 1-2)"
    return "Untapped (No Clinical Drug)"


def score_and_rank_targets(
    rows: Sequence[Mapping[str, Any]], weights: PriorityWeights
) -> list[dict[str, Any]]:
    """Attach priority breakdowns to target rows and sort highest priority first."""
    scored: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        breakdown = compute_priority_breakdown(item, weights)
        item["priority_score"] = breakdown.priority_score
        item["human_genetics_score"] = round(human_genetics_score(item), 3)
        item["evidence_subscore"] = breakdown.evidence_score
        item["safety_subscore"] = breakdown.safety_score
        item["specificity_subscore"] = breakdown.specificity_score
        item["tractability_subscore"] = breakdown.tractability_score
        item["evidence_contrib"] = breakdown.evidence_contrib
        item["safety_contrib"] = breakdown.safety_contrib
        item["specificity_contrib"] = breakdown.specificity_contrib
        item["tractability_contrib"] = breakdown.tractability_contrib
        item["available_axes"] = breakdown.available_axes
        item["clinical_status_bucket"] = clinical_status_bucket(item)
        scored.append(item)

    # 1. Sort deterministically by priority, genetics, overall score, and accession.
    scored.sort(
        key=lambda r: (
            r["priority_score"] if r["priority_score"] is not None else -1.0,
            r["human_genetics_score"],
            _clean_float(r.get("overall_score")) or 0.0,
            str(r.get("uniprot_accession") or ""),
        ),
        reverse=True,
    )
    return scored


def format_top_organ_label(top_tissue: str | None, is_vital: bool | None) -> str:
    """Format top expressed organ with an explicit vital-organ suffix when flagged."""
    organ = primitives.fmt_value(top_tissue)
    if organ == primitives.NULL_PLACEHOLDER:
        return organ
    return f"{organ} (Vital)" if is_vital else organ


def build_comparison_rows(
    target_a: Mapping[str, Any],
    target_b: Mapping[str, Any],
    *,
    detail_a: Mapping[str, Any] | None = None,
    detail_b: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build aligned attribute comparison rows for two targets with '-' for NULL."""
    da = detail_a or {}
    db = detail_b or {}
    label_a = (
        f"{primitives.fmt_value(target_a.get('gene_symbol'))} ({target_a['uniprot_accession']})"
    )
    label_b = (
        f"{primitives.fmt_value(target_b.get('gene_symbol'))} ({target_b['uniprot_accession']})"
    )

    def _pair(metric: str, val_a: str, val_b: str) -> dict[str, str]:
        return {"Attribute": metric, label_a: val_a, label_b: val_b}

    def _bool_label(val: Any) -> str:
        if val is None:
            return primitives.NULL_PLACEHOLDER
        return "Yes" if bool(val) else "No"

    return [
        _pair(
            "Priority Score",
            primitives.fmt_number(target_a.get("priority_score"), decimals=2),
            primitives.fmt_number(target_b.get("priority_score"), decimals=2),
        ),
        _pair(
            "Matched Disease",
            primitives.fmt_value(target_a.get("disease_name")),
            primitives.fmt_value(target_b.get("disease_name")),
        ),
        _pair(
            "Human Genetics (Germline + Somatic)",
            primitives.fmt_number(target_a.get("human_genetics_score"), decimals=2),
            primitives.fmt_number(target_b.get("human_genetics_score"), decimals=2),
        ),
        _pair(
            "Overall OT Association",
            primitives.fmt_number(target_a.get("overall_score"), decimals=2),
            primitives.fmt_number(target_b.get("overall_score"), decimals=2),
        ),
        _pair(
            "gnomAD LOEUF (lower = more constrained)",
            primitives.fmt_number(target_a.get("loeuf_score"), decimals=2),
            primitives.fmt_number(target_b.get("loeuf_score"), decimals=2),
        ),
        _pair(
            "gnomAD pLI",
            primitives.fmt_number(target_a.get("pli_score"), decimals=2),
            primitives.fmt_number(target_b.get("pli_score"), decimals=2),
        ),
        _pair(
            "Open Targets Safety Liabilities",
            primitives.fmt_number(da.get("safety_liability_count"), decimals=0)
            if "safety_liability_count" in da
            else _bool_label(target_a.get("has_safety_liability")),
            primitives.fmt_number(db.get("safety_liability_count"), decimals=0)
            if "safety_liability_count" in db
            else _bool_label(target_b.get("has_safety_liability")),
        ),
        _pair(
            "HPA Tau Specificity",
            primitives.fmt_number(target_a.get("tissue_specificity_tau"), decimals=2),
            primitives.fmt_number(target_b.get("tissue_specificity_tau"), decimals=2),
        ),
        _pair(
            "Top Organ (HPA Consensus)",
            format_top_organ_label(
                target_a.get("top_tissue"), target_a.get("is_vital_organ_top_tissue")
            ),
            format_top_organ_label(
                target_b.get("top_tissue"), target_b.get("is_vital_organ_top_tissue")
            ),
        ),
        _pair(
            "Max Tissue Expression (nTPM)",
            primitives.fmt_number(target_a.get("max_tissue_ntpm"), decimals=1),
            primitives.fmt_number(target_b.get("max_tissue_ntpm"), decimals=1),
        ),
        _pair(
            "SM Tractability Tier",
            primitives.fmt_value(target_a.get("sm_tractability_tier")),
            primitives.fmt_value(target_b.get("sm_tractability_tier")),
        ),
        _pair(
            "AB Accessibility Tier",
            primitives.fmt_value(target_a.get("ab_tractability_tier")),
            primitives.fmt_value(target_b.get("ab_tractability_tier")),
        ),
        _pair(
            "Subcellular Compartment (HPA IF)",
            primitives.fmt_value(target_a.get("subcellular_compartment")),
            primitives.fmt_value(target_b.get("subcellular_compartment")),
        ),
        _pair(
            "PROTAC / Other Clinical Modality",
            f"{_bool_label(target_a.get('has_protac_tractability'))} / "
            f"{_bool_label(target_a.get('has_other_clinical_modality'))}",
            f"{_bool_label(target_b.get('has_protac_tractability'))} / "
            f"{_bool_label(target_b.get('has_other_clinical_modality'))}",
        ),
        _pair(
            "Experimental PDB Structures",
            primitives.fmt_number(target_a.get("pdb_count"), decimals=0),
            primitives.fmt_number(target_b.get("pdb_count"), decimals=0),
        ),
        _pair(
            "Clinical Drugs (Ph3+ / Any Phase)",
            f"{primitives.fmt_number(target_a.get('total_drugs_phase3plus'), decimals=0)} / "
            f"{primitives.fmt_number(target_a.get('total_drugs_any_phase'), decimals=0)}",
            f"{primitives.fmt_number(target_b.get('total_drugs_phase3plus'), decimals=0)} / "
            f"{primitives.fmt_number(target_b.get('total_drugs_any_phase'), decimals=0)}",
        ),
        _pair(
            "Top Drug Action Type",
            primitives.fmt_value(target_a.get("top_action_type")),
            primitives.fmt_value(target_b.get("top_action_type")),
        ),
        _pair(
            "Whitened ESM-2 Nearest Drugged Sim",
            primitives.fmt_number(target_a.get("nearest_drugged_neighbor_sim"), decimals=3),
            primitives.fmt_number(target_b.get("nearest_drugged_neighbor_sim"), decimals=3),
        ),
        _pair(
            "Uncapped Diseases / STRING Partners",
            f"{primitives.fmt_number(target_a.get('total_diseases'), decimals=0)} / "
            f"{primitives.fmt_number(target_a.get('total_partners'), decimals=0)}",
            f"{primitives.fmt_number(target_b.get('total_diseases'), decimals=0)} / "
            f"{primitives.fmt_number(target_b.get('total_partners'), decimals=0)}",
        ),
        _pair(
            "Pfam Domain / Length (aa)",
            f"{primitives.fmt_value(da.get('pfam_id'))} / "
            f"{primitives.fmt_number(da.get('sequence_length'), decimals=0)}",
            f"{primitives.fmt_value(db.get('pfam_id'))} / "
            f"{primitives.fmt_number(db.get('sequence_length'), decimals=0)}",
        ),
    ]


_CSV_EXPORT_COLUMNS: tuple[str, ...] = (
    "priority_score",
    "uniprot_accession",
    "gene_symbol",
    "protein_name",
    "family_group",
    "efo_id",
    "disease_name",
    "therapeutic_area",
    "human_genetics_score",
    "overall_score",
    "genetic_score",
    "somatic_score",
    "known_drug_score",
    "functional_score",
    "pathway_score",
    "animal_model_score",
    "rna_score",
    "literature_score",
    "loeuf_score",
    "pli_score",
    "has_safety_liability",
    "tissue_specificity_tau",
    "top_tissue",
    "is_vital_organ_top_tissue",
    "max_tissue_ntpm",
    "sm_tractability_tier",
    "ab_tractability_tier",
    "subcellular_compartment",
    "has_protac_tractability",
    "has_other_clinical_modality",
    "pdb_count",
    "total_drugs_phase3plus",
    "total_drugs_any_phase",
    "max_drug_phase",
    "top_action_type",
    "nearest_drugged_neighbor_sim",
    "total_diseases",
    "total_partners",
)


def targets_to_csv_bytes(rows: Sequence[Mapping[str, Any]]) -> bytes:
    """Serialize ranked target rows to UTF-8 CSV bytes for download."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(_CSV_EXPORT_COLUMNS), extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col) for col in _CSV_EXPORT_COLUMNS})
    return buffer.getvalue().encode("utf-8")
