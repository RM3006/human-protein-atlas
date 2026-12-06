"""Pure fold-enrichment calculations for Page 2 Proteome Atlas cluster profiling.

Computes fold enrichment of a lasso/box-selected protein cluster against the
full human proteome background (gated strictly on selection count >= 3 so
small-sample noise is never presented as biological enrichment).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MIN_CLUSTER_CATEGORY_COUNT: int = 3


@dataclass(frozen=True)
class EnrichmentRow:
    """Single category fold-enrichment statistic for a selected protein cluster."""

    category: str
    selected_count: int
    selected_pct: float
    background_count: int
    background_pct: float
    fold_enrichment: float


def _clean_category(value: Any) -> str | None:
    """Normalize category label, excluding NULL and unmapped placeholders."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "unknown", "unmapped", "unclassified"}:
        return None
    return text


def compute_cluster_enrichment(
    background_rows: Sequence[Mapping[str, Any]],
    selected_rows: Sequence[Mapping[str, Any]],
    *,
    field: str,
    min_count: int = MIN_CLUSTER_CATEGORY_COUNT,
    top_n: int = 12,
) -> list[EnrichmentRow]:
    """Compute fold-enrichment vs. proteome background for ``field`` (gated n >= 3)."""
    n_bg = len(background_rows)
    n_sel = len(selected_rows)
    if n_bg == 0 or n_sel == 0:
        return []

    # 1. Count non-null category occurrences across full proteome and selected cluster.
    bg_counts: Counter[str] = Counter()
    for row in background_rows:
        cat = _clean_category(row.get(field))
        if cat is not None:
            bg_counts[cat] += 1

    sel_counts: Counter[str] = Counter()
    for row in selected_rows:
        cat = _clean_category(row.get(field))
        if cat is not None:
            sel_counts[cat] += 1

    # 2. Compute fold enrichment strictly for categories with at least min_count hits.
    results: list[EnrichmentRow] = []
    for cat, k in sel_counts.items():
        if k < min_count:
            continue
        bg_k = bg_counts.get(cat, 0)
        if bg_k == 0:
            continue
        sel_rate = k / n_sel
        bg_rate = bg_k / n_bg
        fold = sel_rate / bg_rate
        results.append(
            EnrichmentRow(
                category=cat,
                selected_count=k,
                selected_pct=round(sel_rate * 100.0, 1),
                background_count=bg_k,
                background_pct=round(bg_rate * 100.0, 1),
                fold_enrichment=round(fold, 2),
            )
        )

    # 3. Rank by fold enrichment descending, breaking ties by selected count and name.
    results.sort(key=lambda r: (-r.fold_enrichment, -r.selected_count, r.category))
    return results[:top_n]
