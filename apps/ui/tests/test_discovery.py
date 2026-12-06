"""Value-checking tests for Page 1 Target Discovery queries, scoring, and charts."""

import csv
import io
from collections.abc import Iterator
from decimal import Decimal
from typing import Any, cast

import duckdb
import pytest

from apps.ui import data, scoring, theme
from apps.ui.views import discover

_V2_DISCOVERY_FIXTURE_SQL = """
CREATE TABLE dim_protein (
    uniprot_accession VARCHAR,
    gene_symbol VARCHAR,
    protein_name VARCHAR,
    sequence_length BIGINT,
    pfam_id VARCHAR,
    function_raw VARCHAR,
    subcellular_location VARCHAR,
    top_tissue VARCHAR
);
INSERT INTO dim_protein VALUES
('P00533', 'EGFR', 'Epidermal growth factor receptor', 1210, 'PF07714',
 'Receptor tyrosine kinase binding EGF ligands.', 'Plasma membrane', 'placenta'),
('Q99999', 'NOVEL1', 'Novel immune kinase', 540, 'PF00069',
 'Putative lymphoid signaling kinase.', 'Cytosol', 'spleen'),
('Q88888', 'EARLY1', 'Early-stage cardiac target', 420, 'PF00001',
 'Cardiac G-protein coupled receptor.', 'Plasma membrane', 'heart muscle');

CREATE TABLE dim_disease (
    efo_id VARCHAR,
    disease_name VARCHAR,
    therapeutic_area VARCHAR,
    therapeutic_areas VARCHAR[],
    ontology_depth INTEGER
);
INSERT INTO dim_disease VALUES
('EFO_0000305', 'breast carcinoma', 'cancer or benign tumor',
 ['cancer or benign tumor', 'reproductive system or breast disease'], 2),
('EFO_0000685', 'rheumatoid arthritis', 'immune system disease',
 ['immune system disease', 'musculoskeletal or connective tissue disease'], 2);

CREATE TABLE dim_drug (
    chembl_id VARCHAR,
    drug_name VARCHAR,
    max_phase SMALLINT,
    modality VARCHAR,
    has_been_withdrawn BOOLEAN,
    has_black_box_warning BOOLEAN
);
INSERT INTO dim_drug VALUES
('CHEMBL939', 'Gefitinib', 4, 'Small molecule', FALSE, FALSE),
('CHEMBL555', 'WithdrawnAgent', 4, 'Small molecule', TRUE, TRUE),
('CHEMBL777', 'EarlyProbe', 2, 'Small molecule', FALSE, FALSE);

CREATE TABLE fact_drug_target_disease (
    chembl_id VARCHAR,
    uniprot_accession VARCHAR,
    efo_id VARCHAR,
    target_max_phase SMALLINT,
    mechanism_of_action VARCHAR,
    action_type VARCHAR
);
INSERT INTO fact_drug_target_disease VALUES
('CHEMBL939', 'P00533', 'EFO_0000305', 4, 'EGFR inhibitor', 'INHIBITOR'),
('CHEMBL555', 'P00533', 'EFO_0000305', 4, 'Withdrawn EGFR blocker', 'INHIBITOR'),
('CHEMBL777', 'Q88888', 'EFO_0000685', 2, 'Experimental agonist', 'AGONIST');

CREATE TABLE fact_target_safety (
    uniprot_accession VARCHAR,
    safety_event VARCHAR,
    event_id VARCHAR,
    datasource VARCHAR,
    effect_direction VARCHAR,
    affected_biosystems VARCHAR
);
INSERT INTO fact_target_safety VALUES
('P00533', 'Skin rash', 'EFO_1', 'Force', 'Inhibition', 'skin'),
('P00533', 'Interstitial lung disease', 'EFO_2', 'Force', 'Inhibition', 'lung');

CREATE TABLE mart_target_prioritization (
    uniprot_accession VARCHAR,
    gene_symbol VARCHAR,
    protein_name VARCHAR,
    family_group VARCHAR,
    efo_id VARCHAR,
    disease_name VARCHAR,
    therapeutic_area VARCHAR,
    therapeutic_areas VARCHAR[],
    overall_score DECIMAL(10, 6),
    genetic_score DECIMAL(10, 6),
    somatic_score DECIMAL(10, 6),
    known_drug_score DECIMAL(10, 6),
    functional_score DECIMAL(10, 6),
    animal_model_score DECIMAL(10, 6),
    rna_score DECIMAL(10, 6),
    literature_score DECIMAL(10, 6),
    pathway_score DECIMAL(10, 6),
    chembl_target_id VARCHAR,
    pdb_count INTEGER,
    has_experimental_structure BOOLEAN,
    loeuf_score DOUBLE,
    pli_score DOUBLE,
    max_tissue_ntpm DOUBLE,
    tissue_specificity_tau DOUBLE,
    top_tissue VARCHAR,
    is_vital_organ_top_tissue BOOLEAN,
    subcellular_compartment VARCHAR,
    sm_tractability_tier VARCHAR,
    ab_tractability_tier VARCHAR,
    has_protac_tractability BOOLEAN,
    has_other_clinical_modality BOOLEAN,
    is_druggable_sm BOOLEAN,
    is_druggable_ab BOOLEAN,
    has_safety_liability BOOLEAN,
    total_partners INTEGER,
    total_diseases INTEGER,
    total_drugs_any_phase INTEGER,
    total_drugs_phase3plus INTEGER,
    max_drug_phase SMALLINT,
    top_action_type VARCHAR,
    nearest_drugged_neighbor_sim DOUBLE
);
INSERT INTO mart_target_prioritization VALUES
('P00533', 'EGFR', 'Epidermal growth factor receptor', 'Enzymes',
 'EFO_0000305', 'breast carcinoma', 'cancer or benign tumor',
 ['cancer or benign tumor', 'reproductive system or breast disease'],
 0.880000, 0.250000, 0.720000, 0.900000, 0.400000, 0.200000, 0.150000, 0.850000, 0.600000,
 'CHEMBL203', 142, TRUE, 0.30, 0.99, 85.0, 0.45, 'placenta', FALSE, 'Plasma membrane',
 'Clinical Precedence', 'Clinical Precedence', TRUE, FALSE, TRUE, TRUE, TRUE,
 503, 180, 79, 32, 4, 'INHIBITOR', 0.84),
('P00533', 'EGFR', 'Epidermal growth factor receptor', 'Enzymes',
 'EFO_0000685', 'rheumatoid arthritis', 'immune system disease',
 ['immune system disease', 'musculoskeletal or connective tissue disease'],
 0.210000, 0.050000, NULL, NULL, NULL, NULL, NULL, 0.200000, NULL,
 'CHEMBL203', 142, TRUE, 0.30, 0.99, 85.0, 0.45, 'placenta', FALSE, 'Plasma membrane',
 'Clinical Precedence', 'Clinical Precedence', TRUE, FALSE, TRUE, TRUE, TRUE,
 503, 180, 79, 32, 4, 'INHIBITOR', 0.84),
('Q99999', 'NOVEL1', 'Novel immune kinase', 'Enzymes',
 'EFO_0000685', 'rheumatoid arthritis', 'immune system disease',
 ['immune system disease', 'musculoskeletal or connective tissue disease'],
 0.620000, 0.750000, NULL, NULL, 0.350000, NULL, NULL, 0.100000, 0.400000,
 NULL, 0, FALSE, NULL, NULL, 42.0, 0.88, 'spleen', FALSE, 'Intracellular',
 'None', 'None', FALSE, FALSE, FALSE, FALSE, FALSE,
 14, 5, 0, 0, NULL, NULL, 0.74),
('Q88888', 'EARLY1', 'Early-stage cardiac target', 'Receptors',
 'EFO_0000685', 'rheumatoid arthritis', 'immune system disease',
 ['immune system disease', 'musculoskeletal or connective tissue disease'],
 0.550000, 0.500000, NULL, 0.200000, NULL, NULL, NULL, 0.300000, NULL,
 'CHEMBL9999', 2, TRUE, 1.80, 0.01, 120.0, 0.80, 'heart muscle', TRUE, 'Plasma membrane',
 'Predicted Tractable', 'Predicted High-Conf Surface/Secreted', FALSE, FALSE, TRUE, TRUE, FALSE,
 22, 9, 1, 0, 2, 'AGONIST', 0.63);
"""


@pytest.fixture
def v2_conn() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(":memory:")
    connection.execute(_V2_DISCOVERY_FIXTURE_SQL)
    yield connection
    connection.close()


def test_priority_score_null_renormalization_and_rounding() -> None:
    # 1. Verify missing LOEUF and missing Tau are excluded from denominator, not zero-imputed.
    row = {
        "genetic_score": 0.80,
        "somatic_score": None,
        "overall_score": 0.60,
        "loeuf_score": None,
        "has_safety_liability": False,
        "tissue_specificity_tau": None,
        "is_vital_organ_top_tissue": False,
        "sm_tractability_tier": "None",
        "ab_tractability_tier": "None",
        "has_protac_tractability": False,
        "has_other_clinical_modality": False,
        "nearest_drugged_neighbor_sim": 0.74,
    }
    weights = scoring.PriorityWeights(
        evidence=0.50,
        safety=0.25,
        specificity=0.15,
        tractability=0.10,
        evidence_mode="human_genetics",
    )
    breakdown = scoring.compute_priority_breakdown(row, weights)
    # Active weights: evidence (0.50 * 0.80) + tractability (0.10 * 0.45) / (0.50 + 0.10) = 0.7417
    assert breakdown.available_axes == 2
    assert breakdown.safety_score is None
    assert breakdown.specificity_score is None
    assert breakdown.tractability_score == 0.45
    assert breakdown.priority_score == 0.74


def test_loeuf_clipping_safety_penalty_and_vital_organ_tau() -> None:
    # 1. Verify LOEUF > 1.5 clips to 1.0 and vital-organ Tau attenuates by 0.75.
    row = {
        "genetic_score": Decimal("0.50"),
        "somatic_score": Decimal("0.20"),
        "overall_score": Decimal("0.60"),
        "loeuf_score": 2.40,
        "has_safety_liability": False,
        "tissue_specificity_tau": 0.80,
        "is_vital_organ_top_tissue": True,
        "sm_tractability_tier": "Predicted Tractable",
        "ab_tractability_tier": "None",
        "has_protac_tractability": False,
        "has_other_clinical_modality": False,
        "nearest_drugged_neighbor_sim": 0.63,
    }
    weights = scoring.PriorityWeights()
    clean = scoring.compute_priority_breakdown(row, weights)
    assert clean.evidence_score == 0.70
    assert clean.safety_score == 1.00
    assert clean.specificity_score == 0.60
    assert clean.tractability_score == 0.55

    # 2. Verify Open Targets safety liability halves the LOEUF safety component.
    flagged = dict(row, has_safety_liability=True)
    penalized = scoring.compute_priority_breakdown(flagged, weights)
    assert penalized.safety_score == 0.50
    assert penalized.priority_score is not None and clean.priority_score is not None
    assert penalized.priority_score < clean.priority_score

    # 3. Verify whitened ESM-2 threshold uses 0.70, not legacy 0.85.
    assert scoring.is_whitened_druggable_neighbor(0.70) is True
    assert scoring.is_whitened_druggable_neighbor(0.699) is False
    assert scoring.is_whitened_druggable_neighbor(None) is False
    assert scoring.format_top_organ_label("heart muscle", True) == "heart muscle (Vital)"
    assert scoring.format_top_organ_label(None, False) == "-"


def test_discovery_queries_multi_label_area_and_three_way_clinical_filter(
    v2_conn: duckdb.DuckDBPyConnection,
) -> None:
    # 1. Verify uncapped workbench summary and filter options.
    summary = data.fetch_workbench_summary(v2_conn)
    assert summary == {
        "total_proteins": 3,
        "total_diseases": 2,
        "total_drugs": 3,
        "total_associations": 4,
    }
    opts = data.fetch_discovery_filter_options(v2_conn)
    assert "reproductive system or breast disease" in opts["therapeutic_areas"]
    assert opts["tissues"] == ["heart muscle", "placenta", "spleen"]

    # 2. Verify multi-label list_contains(therapeutic_areas, area) matches secondary area.
    repro_rows, repro_total = data.fetch_discovery_targets(
        v2_conn, therapeutic_area="reproductive system or breast disease"
    )
    assert repro_total == 1
    assert repro_rows[0]["uniprot_accession"] == "P00533"
    assert isinstance(repro_rows[0]["overall_score"], float)

    # 3. Verify 3-way clinical filter separates No Approved/Ph3+ from No Clinical Drug.
    no_ph3_rows, no_ph3_total = data.fetch_discovery_targets(v2_conn, clinical_status="no_ph3plus")
    assert no_ph3_total == 2
    assert {r["uniprot_accession"] for r in no_ph3_rows} == {"Q99999", "Q88888"}

    no_clin_rows, no_clin_total = data.fetch_discovery_targets(
        v2_conn, clinical_status="no_clinical"
    )
    assert no_clin_total == 1
    assert no_clin_rows[0]["uniprot_accession"] == "Q99999"

    # 4. Verify deduplication collapses multi-disease hits to 1 row per protein when efo_id=None.
    all_rows, all_total = data.fetch_discovery_targets(v2_conn)
    assert all_total == 3
    egfr_rows = [r for r in all_rows if r["uniprot_accession"] == "P00533"]
    assert len(egfr_rows) == 1
    assert egfr_rows[0]["efo_id"] == "EFO_0000305"

    # 5. Verify authoritative ab_tractability_tier filter and comparison details.
    ab_rows, _ = data.fetch_discovery_targets(
        v2_conn, ab_tiers=("Predicted High-Conf Surface/Secreted",)
    )
    assert [r["uniprot_accession"] for r in ab_rows] == ["Q88888"]

    details = data.fetch_target_comparison_details(v2_conn, ("P00533", "Q99999"))
    assert details["P00533"]["safety_liability_count"] == 2
    assert details["P00533"]["has_withdrawn_drug"] is True
    assert details["P00533"]["has_black_box_drug"] is True
    assert details["Q99999"]["safety_liability_count"] == 0
    assert details["Q99999"]["has_withdrawn_drug"] is False


def test_comparison_rows_csv_export_and_editorial_chart(
    v2_conn: duckdb.DuckDBPyConnection,
) -> None:
    rows, _ = data.fetch_discovery_targets(v2_conn)
    ranked = scoring.score_and_rank_targets(rows, scoring.PriorityWeights())
    assert len(ranked) == 3
    details = data.fetch_target_comparison_details(
        v2_conn, (ranked[0]["uniprot_accession"], ranked[1]["uniprot_accession"])
    )

    # 1. Verify comparison table uses '-' for NULL fields.
    cmp_rows = scoring.build_comparison_rows(
        ranked[0],
        ranked[1],
        detail_a=details.get(ranked[0]["uniprot_accession"]),
        detail_b=details.get(ranked[1]["uniprot_accession"]),
    )
    assert any(r["Attribute"] == "Priority Score" for r in cmp_rows)
    assert any("-" in r.values() for r in cmp_rows)

    # 2. Verify CSV serialization produces valid header and row count.
    csv_text = scoring.targets_to_csv_bytes(ranked).decode("utf-8")
    parsed = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(parsed) == 3
    assert parsed[0]["uniprot_accession"] == ranked[0]["uniprot_accession"]

    # 3. Verify hero and comparison Plotly figures obey editorial chart grammar.
    scatter_tau, n_tau, zoomed_tau = discover.build_opportunity_scatter(
        ranked, x_mode="tau", evidence_mode="human_genetics"
    )
    assert n_tau == 3
    assert zoomed_tau is False
    scatter_loeuf, n_loeuf, zoomed_loeuf = discover.build_opportunity_scatter(
        ranked, x_mode="loeuf", evidence_mode="overall"
    )
    assert n_loeuf == 2  # Q99999 has NULL LOEUF and must never be fabricated
    assert zoomed_loeuf is False
    top_fig = discover.build_top_candidates_chart(ranked, top_n=15)
    cmp_fig = discover.build_comparison_chart(ranked[0], ranked[1])

    # 4. Verify default disease picks Breast carcinoma when unscoped and All when area-scoped.
    opts = data.fetch_discovery_filter_options(v2_conn)
    assert discover.default_disease_index(opts["diseases"], area_selected=False) >= 1
    assert discover.default_disease_index(opts["diseases"], area_selected=True) == 0

    for fig in (scatter_tau, scatter_loeuf, top_fig, cmp_fig):
        fig_dict = cast(dict[str, Any], fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
        assert fig_dict["layout"]["paper_bgcolor"] == "rgba(0,0,0,0)"
        assert fig_dict["layout"]["hoverlabel"]["bgcolor"] == theme.CHROME.canvas_bg
        for trace in fig_dict["data"]:
            assert "<extra></extra>" in trace["hovertemplate"]

    # 4. Verify stacked Priority Score contributions sum cleanly to priority_score.
    for item in ranked:
        part_sum = (
            item["evidence_contrib"]
            + item["safety_contrib"]
            + item["specificity_contrib"]
            + item["tractability_contrib"]
        )
        assert abs(part_sum - item["priority_score"]) <= 0.01
