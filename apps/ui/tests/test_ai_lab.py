"""Value-checking tests for Page 4 AI Lab and Release Tracker queries and charts."""

from collections.abc import Iterator
from typing import Any, cast

import duckdb
import pytest

from apps.ui import data, theme
from apps.ui.views import ai_lab

_AI_LAB_FIXTURE_SQL = """
CREATE TABLE mart_druggability_transfer (
    undrugged_accession VARCHAR, gene_symbol VARCHAR, protein_name VARCHAR,
    family_group VARCHAR, pfam_id VARCHAR, candidate_clinical_status VARCHAR,
    sm_tractability_tier VARCHAR, subcellular_compartment VARCHAR,
    candidate_was_truncated BOOLEAN, loeuf_score DOUBLE, pli_score DOUBLE,
    tissue_specificity_tau DOUBLE, top_tissue VARCHAR, is_druggable_sm BOOLEAN,
    is_druggable_ab BOOLEAN, has_safety_liability BOOLEAN, top_efo_id VARCHAR,
    top_disease_name VARCHAR, top_therapeutic_area VARCHAR,
    max_overall_score DOUBLE, max_genetic_score DOUBLE, max_somatic_score DOUBLE,
    drugged_neighbor_accession VARCHAR, neighbor_gene_symbol VARCHAR,
    neighbor_protein_name VARCHAR, neighbor_pfam_id VARCHAR,
    neighbor_was_truncated BOOLEAN, neighbor_max_phase SMALLINT,
    neighbor_drug_count INTEGER, neighbor_top_drug_chembl_id VARCHAR,
    neighbor_top_drug_name VARCHAR, neighbor_top_modality VARCHAR,
    neighbor_top_moa VARCHAR, neighbor_top_action_type VARCHAR,
    neighbor_drug_pchembl DOUBLE, neighbor_drug_pchembl_type VARCHAR,
    esm2_similarity DOUBLE, neighbor_rank INTEGER,
    shared_pfam_ids VARCHAR[], same_pfam_family BOOLEAN
);
INSERT INTO mart_druggability_transfer VALUES
('Q99999','NOVELK','Novel kinase','Enzymes','PF07714','Undrugged','Predicted Tractable',
 'Intracellular',FALSE,0.85,0.2,0.75,'spleen',TRUE,FALSE,FALSE,'EFO_1','rheumatoid arthritis',
 'immune system disease',0.65,0.55,0.0,'P00533','EGFR','EGFR','PF07714',TRUE,4,32,
 'CHEMBL939','Gefitinib','Small molecule','EGFR inhibitor','INHIBITOR',8.2,'IC50 (B)',
 0.78,1,['PF07714'],TRUE),
('Q88888','EARLYK','Early kinase','Enzymes','PF07714',
 'Early Clinical (Ph1-2)','Predicted Tractable',
 'Intracellular',FALSE,0.90,0.1,0.60,'liver',TRUE,FALSE,FALSE,'EFO_2','breast carcinoma',
 'cancer or benign tumor',0.70,0.40,0.20,'P00533','EGFR','EGFR','PF07714',TRUE,4,32,
 'CHEMBL939','Gefitinib','Small molecule','EGFR inhibitor','INHIBITOR',8.2,'IC50 (B)',
 0.73,2,['PF07714'],TRUE);

CREATE TABLE mart_variant_benchmark (
    benchmark_scope VARCHAR, uniprot_accession VARCHAR, gene_symbol VARCHAR,
    n_variants INTEGER, n_pathogenic INTEGER, n_benign INTEGER,
    roc_auc DOUBLE, pr_auc DOUBLE, median_llr_pathogenic DOUBLE, median_llr_benign DOUBLE
);
INSERT INTO mart_variant_benchmark VALUES
('global_2star_plus','ALL','ALL',28000,14000,14000,0.910,0.915,-6.2,-1.1),
('macro_per_gene_mean','ALL_PER_GENE','ALL',140,70,70,0.920,0.910,-6.0,-1.0),
('macro_per_gene_median','ALL_PER_GENE','ALL',140,70,70,0.943,0.935,-6.1,-1.0),
('per_gene','P04637','TP53',250,150,100,0.960,0.970,-7.5,-0.9);

CREATE TABLE mart_variant_benchmark_curves (
    benchmark_scope VARCHAR, point_idx INTEGER, threshold_llr DOUBLE,
    fpr DOUBLE, tpr DOUBLE, precision_val DOUBLE, recall_val DOUBLE
);
INSERT INTO mart_variant_benchmark_curves VALUES
('global_2star_plus',0,-10.0,0.0,0.0,1.0,0.0),
('global_2star_plus',1,-4.0,0.1,0.85,0.90,0.85),
('global_2star_plus',2,2.0,1.0,1.0,0.50,1.0);

CREATE TABLE mart_release_diff (
    diff_type VARCHAR, release_from VARCHAR, release_to VARCHAR, schema_epoch VARCHAR,
    uniprot_accession VARCHAR, gene_symbol VARCHAR, efo_id VARCHAR, disease_name VARCHAR,
    therapeutic_area VARCHAR, chembl_id VARCHAR, drug_name VARCHAR,
    score_old DOUBLE, score_new DOUBLE, score_delta DOUBLE,
    phase_old SMALLINT, phase_new SMALLINT, change_label VARCHAR
);
INSERT INTO mart_release_diff VALUES
('disease_evidence_shift','25.09','26.03','associations','P00533','EGFR','EFO_1','lung cancer',
 'cancer or benign tumor',NULL,NULL,0.60,0.85,0.25,NULL,NULL,'Score Increased'),
('drug_phase_change','25.03','25.09','known_drug','P00533','EGFR',NULL,NULL,NULL,
 'CHEMBL939','Gefitinib',NULL,NULL,NULL,3,4,'Phase Advanced');

CREATE TABLE mart_llm_eval_summary (
    uniprot_accession VARCHAR, gene_symbol VARCHAR, length_bucket VARCHAR,
    has_source_text BOOLEAN, null_parity_ok BOOLEAN, tagline_word_count INTEGER,
    tagline_length_ok BOOLEAN, no_em_dash_ok BOOLEAN, no_tag_leak_ok BOOLEAN,
    deterministic_pass BOOLEAN, is_faithful BOOLEAN, is_accessible BOOLEAN,
    unsupported_claims_json VARCHAR, rationale VARCHAR, eval_model_id VARCHAR
);
INSERT INTO mart_llm_eval_summary VALUES
('P00533','EGFR','long',TRUE,TRUE,6,TRUE,TRUE,TRUE,TRUE,TRUE,TRUE,
 '[]','Accurate summary.','claude-haiku'),
('Q99999','NOVELK','short',TRUE,TRUE,5,TRUE,TRUE,TRUE,TRUE,FALSE,TRUE,
 '["Added unverified pathway"]','Inferred pathway.','claude-haiku');
"""


@pytest.fixture
def ai_conn() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(":memory:")
    connection.execute(_AI_LAB_FIXTURE_SQL)
    yield connection
    connection.close()


def test_ai_lab_queries_and_default_undrugged_filter(ai_conn: duckdb.DuckDBPyConnection) -> None:
    # 1. Verify druggability transfer defaults strictly to Undrugged and preserves endpoint type.
    undrugged = data.fetch_druggability_transfer(
        ai_conn, clinical_status="Undrugged", min_similarity=0.70
    )
    assert [r["undrugged_accession"] for r in undrugged] == ["Q99999"]
    assert undrugged[0]["neighbor_drug_pchembl_type"] == "IC50 (B)"

    all_tr = data.fetch_druggability_transfer(ai_conn, clinical_status="All", min_similarity=0.70)
    assert len(all_tr) == 2

    # 2. Verify ClinVar benchmark, release diff, and LLM audit queries return exact rows.
    bench, curves = data.fetch_variant_benchmark(ai_conn)
    assert any(r["benchmark_scope"] == "global_2star_plus" for r in bench)
    assert len(curves) == 3

    diffs = data.fetch_release_diff(ai_conn)
    assert {d["diff_type"] for d in diffs} == {"disease_evidence_shift", "drug_phase_change"}

    evals = data.fetch_llm_eval_summary(ai_conn)
    assert len(evals) == 2
    assert sum(1 for r in evals if r["is_faithful"]) == 1


def test_ai_lab_charts_follow_editorial_grammar(ai_conn: duckdb.DuckDBPyConnection) -> None:
    tr_rows = data.fetch_druggability_transfer(ai_conn, clinical_status="All", min_similarity=0.70)
    bench, curves = data.fetch_variant_benchmark(ai_conn)
    per_gene = [r for r in bench if r["benchmark_scope"] == "per_gene"]
    diffs = [
        d for d in data.fetch_release_diff(ai_conn) if d["diff_type"] == "disease_evidence_shift"
    ]
    evals = data.fetch_llm_eval_summary(ai_conn)

    for fig in (
        ai_lab.build_transfer_scatter(tr_rows),
        ai_lab.build_roc_curve_chart(curves, 0.910),
        ai_lab.build_pr_curve_chart(curves, 0.915, 0.50),
        ai_lab.build_per_gene_scatter(per_gene, 0.943),
        ai_lab.build_release_shift_chart(diffs),
        ai_lab.build_llm_bucket_chart(evals),
    ):
        fig_dict = cast(dict[str, Any], fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
        assert fig_dict["layout"]["paper_bgcolor"] == "rgba(0,0,0,0)"
        assert fig_dict["layout"]["hoverlabel"]["bgcolor"] == theme.CHROME.canvas_bg
        for trace in fig_dict["data"]:
            if trace.get("hoverinfo") == "skip":
                continue
            assert "<extra></extra>" in trace["hovertemplate"]
