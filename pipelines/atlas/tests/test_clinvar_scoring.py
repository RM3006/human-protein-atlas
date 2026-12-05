"""Correctness tests for ESM-2 variant scoring helpers and cohort stratification."""

from datetime import UTC, datetime

import polars as pl
import pytest

from atlas.assets.ml.clinvar_scoring import (
    build_variant_score_df,
    select_stratified_variant_cohort,
)
from atlas.assets.ml.modal_esm2 import MAX_SEQ_LEN, extract_centered_window


def test_extract_centered_window_short_sequence() -> None:
    seq = "MKTLLV"
    win, local_pos, windowed = extract_centered_window(seq, 4, max_len=10)
    assert win == seq
    assert local_pos == 4
    assert windowed is False


def test_extract_centered_window_long_sequence_middle_and_edges() -> None:
    seq = "".join("A" if i != 1200 else "R" for i in range(1, 2001))
    win, local_pos, windowed = extract_centered_window(seq, 1200, max_len=MAX_SEQ_LEN)
    assert len(win) == MAX_SEQ_LEN
    assert windowed is True
    assert win[local_pos - 1] == "R"

    # 1. Verify clamping at the N-terminus and C-terminus preserves exact residue.
    seq_edge = "M" + ("G" * 1498) + "W"
    win_start, pos_start, w1 = extract_centered_window(seq_edge, 1, max_len=100)
    assert len(win_start) == 100
    assert pos_start == 1
    assert win_start[pos_start - 1] == "M"
    assert w1 is True

    win_end, pos_end, w2 = extract_centered_window(seq_edge, 1500, max_len=100)
    assert len(win_end) == 100
    assert pos_end == 100
    assert win_end[pos_end - 1] == "W"
    assert w2 is True


def test_extract_centered_window_invalid_position_raises() -> None:
    with pytest.raises(ValueError, match="out of bounds"):
        extract_centered_window("ACDE", 0)
    with pytest.raises(ValueError, match="out of bounds"):
        extract_centered_window("ACDE", 5)


def test_select_stratified_variant_cohort_prioritizes_balanced_genes_and_stars() -> None:
    rows: list[dict[str, object]] = []
    # 1. Gene P00001 has 6 pathogenic + 6 benign (qualifies for tier 1).
    for i in range(6):
        rows.append(
            {
                "uniprot_accession": "P00001",
                "protein_pos": i + 1,
                "ref_aa": "A",
                "alt_aa": "V",
                "clinical_label": "pathogenic",
                "review_stars": 2,
                "sequence": "A" * 20,
            }
        )
        rows.append(
            {
                "uniprot_accession": "P00001",
                "protein_pos": i + 10,
                "ref_aa": "A",
                "alt_aa": "G",
                "clinical_label": "benign",
                "review_stars": 2,
                "sequence": "A" * 20,
            }
        )
    # 2. Gene P00002 has 0-star noise that must be filtered out, plus 1-star pathogenic.
    rows.append(
        {
            "uniprot_accession": "P00002",
            "protein_pos": 1,
            "ref_aa": "M",
            "alt_aa": "L",
            "clinical_label": "pathogenic",
            "review_stars": 0,
            "sequence": "M" * 10,
        }
    )
    rows.append(
        {
            "uniprot_accession": "P00002",
            "protein_pos": 2,
            "ref_aa": "M",
            "alt_aa": "V",
            "clinical_label": "pathogenic",
            "review_stars": 3,
            "sequence": "M" * 10,
        }
    )
    df = pl.DataFrame(rows)

    cohort = select_stratified_variant_cohort(df, limit=13, min_review_stars=1)
    assert cohort.height == 13
    assert cohort.filter(pl.col("review_stars") == 0).height == 0
    assert cohort.filter(pl.col("uniprot_accession") == "P00001").height == 12


def test_build_variant_score_df_schema_and_values() -> None:
    now = datetime(2026, 12, 4, tzinfo=UTC)
    df = build_variant_score_df(
        [
            {
                "uniprot_accession": "P04637",
                "protein_pos": 175,
                "ref_aa": "R",
                "alt_aa": "H",
                "esm2_llr": -6.42,
                "log_p_ref": -0.15,
                "log_p_alt": -6.57,
                "was_windowed": False,
            }
        ],
        now,
    )
    assert df.height == 1
    assert df["esm2_llr"][0] == pytest.approx(-6.42, abs=1e-5)
    assert df["was_windowed"][0] is False


def test_select_stratified_variant_cohort_samples_uniformly_by_hash() -> None:
    rows: list[dict[str, object]] = []
    # 1. Create one balanced gene spanning positions 1..400 and many genes A..Z.
    for pos in range(1, 201):
        rows.append(
            {
                "uniprot_accession": "P00001",
                "protein_pos": pos,
                "ref_aa": "A",
                "alt_aa": "V",
                "clinical_label": "pathogenic",
                "review_stars": 2,
                "sequence": "A" * 400,
            }
        )
        rows.append(
            {
                "uniprot_accession": "P00001",
                "protein_pos": pos + 200,
                "ref_aa": "A",
                "alt_aa": "G",
                "clinical_label": "benign",
                "review_stars": 2,
                "sequence": "A" * 400,
            }
        )
    for idx in range(60):
        prefix = "A" if idx < 30 else "Z"
        rows.append(
            {
                "uniprot_accession": f"{prefix}{idx:05d}",
                "protein_pos": 10,
                "ref_aa": "M",
                "alt_aa": "L",
                "clinical_label": "pathogenic",
                "review_stars": 2,
                "sequence": "M" * 20,
            }
        )

    df = pl.DataFrame(rows)
    cohort = select_stratified_variant_cohort(df, limit=130, max_per_gene_tier1=100)

    # 2. Verify positional coverage reaches the C-terminal half and Z-prefixed genes are sampled.
    cohort_tier1 = select_stratified_variant_cohort(df, limit=100, max_per_gene_tier1=100)
    p1_path_positions = cohort_tier1.filter(
        (pl.col("uniprot_accession") == "P00001") & (pl.col("clinical_label") == "pathogenic")
    )["protein_pos"].to_list()
    assert len(p1_path_positions) == 50
    assert max(p1_path_positions) > 150
    assert min(p1_path_positions) < 50

    tier2_accs = cohort.filter(pl.col("uniprot_accession") != "P00001")[
        "uniprot_accession"
    ].to_list()
    assert any(acc.startswith("A") for acc in tier2_accs)
    assert any(acc.startswith("Z") for acc in tier2_accs)
