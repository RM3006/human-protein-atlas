"""Value-checking tests for Page 2 Proteome Atlas queries, UMAP, and fold enrichment."""

from collections.abc import Iterator
from typing import Any, cast

import duckdb
import pytest

from apps.ui import data, enrichment, theme
from apps.ui.views import atlas

_ATLAS_FIXTURE_SQL = """
CREATE TABLE mart_atlas_points (
    uniprot_accession VARCHAR,
    gene_symbol VARCHAR,
    protein_name VARCHAR,
    family_group VARCHAR,
    umap_x DOUBLE,
    umap_y DOUBLE,
    was_truncated BOOLEAN,
    pdb_count INTEGER,
    loeuf_score DOUBLE,
    pli_score DOUBLE,
    max_tissue_ntpm DOUBLE,
    tissue_specificity_tau DOUBLE,
    top_tissue VARCHAR,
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
    total_drugs_phase3plus INTEGER,
    max_drug_phase SMALLINT,
    top_pathway_name VARCHAR
);
INSERT INTO mart_atlas_points VALUES
('P00533','EGFR','Epidermal growth factor receptor','Enzymes',1.0,2.0,TRUE,142,0.30,0.99,
 85.0,0.45,'placenta','Plasma membrane','Clinical Precedence','Clinical Precedence',
 TRUE,FALSE,TRUE,TRUE,TRUE,503,180,32,4,'Signal Transduction'),
('P04626','ERBB2','Receptor tyrosine-protein kinase erbB-2','Enzymes',1.1,2.1,TRUE,60,0.35,0.98,
 40.0,0.52,'skin','Plasma membrane','Clinical Precedence','Clinical Precedence',
 TRUE,FALSE,TRUE,TRUE,TRUE,300,150,24,4,'Signal Transduction'),
('P06213','INSR','Insulin receptor','Enzymes',1.2,2.2,TRUE,45,0.28,0.99,
 30.0,0.38,'adipose','Plasma membrane','Clinical Precedence','Clinical Precedence',
 FALSE,FALSE,TRUE,TRUE,FALSE,210,80,10,4,'Signal Transduction'),
('P01308','INS','Insulin','Secreted',-4.0,-3.0,FALSE,120,NULL,NULL,
 12500.0,0.99,'pancreas','Secreted','None','Clinical Precedence',
 FALSE,FALSE,FALSE,TRUE,FALSE,50,40,0,NULL,'Metabolism'),
('Q11111','OR1A1','Olfactory receptor 1A1','Receptors',-2.0,4.0,FALSE,0,1.40,0.01,
 0.2,NULL,NULL,'Plasma membrane','Predicted Tractable','None',
 FALSE,FALSE,TRUE,FALSE,FALSE,2,0,0,NULL,'Signal Transduction'),
('Q22222','OR1A2','Olfactory receptor 1A2','Receptors',-2.1,4.1,FALSE,0,1.35,0.02,
 0.1,NULL,NULL,'Plasma membrane','Predicted Tractable','None',
 FALSE,FALSE,TRUE,FALSE,FALSE,1,0,0,NULL,'Metabolism'),
('Q33333','UNK1','Uncharacterized protein 1','Unclassified',5.0,-5.0,FALSE,0,NULL,NULL,
 0.0,NULL,NULL,'Unknown','None','None',
 FALSE,FALSE,FALSE,FALSE,FALSE,0,0,0,NULL,NULL),
('Q44444','UNK2','Uncharacterized protein 2','Unclassified',5.1,-5.1,FALSE,0,NULL,NULL,
 0.0,NULL,NULL,'Unknown','None','None',
 FALSE,FALSE,FALSE,FALSE,FALSE,0,0,0,NULL,NULL);
"""


@pytest.fixture
def atlas_conn() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(":memory:")
    connection.execute(_ATLAS_FIXTURE_SQL)
    yield connection
    connection.close()


def test_cluster_fold_enrichment_computes_ratio_and_enforces_min_count(
    atlas_conn: duckdb.DuckDBPyConnection,
) -> None:
    points = data.fetch_atlas_points_v2(atlas_conn)
    assert len(points) == 8

    # 1. Select the 3 tyrosine kinase enzymes (100% Enzymes vs 3/8 = 37.5% proteome -> 2.67x).
    selected = [p for p in points if p["family_group"] == "Enzymes"]
    rows = enrichment.compute_cluster_enrichment(points, selected, field="family_group")
    assert len(rows) == 1
    assert rows[0].category == "Enzymes"
    assert rows[0].selected_count == 3
    assert rows[0].selected_pct == 100.0
    assert rows[0].background_pct == 37.5
    assert rows[0].fold_enrichment == 2.67

    # 2. Verify n < 3 gate drops tiny 2-protein receptor cluster cleanly.
    tiny = [p for p in points if p["family_group"] == "Receptors"]
    assert enrichment.compute_cluster_enrichment(points, tiny, field="family_group") == []


def test_atlas_umap_overlays_and_null_gray_layer(
    atlas_conn: duckdb.DuckDBPyConnection,
) -> None:
    points = data.fetch_atlas_points_v2(atlas_conn)

    # 1. Verify continuous LOEUF overlay keeps NULL points in a separate neutral gray trace.
    loeuf_fig = atlas.build_atlas_umap(points, color_by="Gene Tolerance (LOEUF)")
    loeuf_dict = cast(dict[str, Any], loeuf_fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
    trace_names = [t["name"] for t in loeuf_dict["data"]]
    assert "Unmeasured (NULL)" in trace_names
    null_trace = next(t for t in loeuf_dict["data"] if t["name"] == "Unmeasured (NULL)")
    assert null_trace["marker"]["color"] == theme.SEMANTIC.null_gray

    # 2. Verify categorical overlay and enrichment bar chart obey editorial grammar.
    sm_fig = atlas.build_atlas_umap(
        points, color_by="Small-Molecule Readiness", highlight_accessions=frozenset({"P00533"})
    )
    selected = [p for p in points if p["family_group"] == "Enzymes"]
    enrich_rows = enrichment.compute_cluster_enrichment(points, selected, field="family_group")
    bar_fig = atlas.build_enrichment_chart(enrich_rows)

    for fig in (loeuf_fig, sm_fig, bar_fig):
        fig_dict = cast(dict[str, Any], fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
        assert fig_dict["layout"]["paper_bgcolor"] == "rgba(0,0,0,0)"
        assert fig_dict["layout"]["hoverlabel"]["bgcolor"] == theme.CHROME.canvas_bg
        for trace in fig_dict["data"]:
            assert "<extra></extra>" in trace["hovertemplate"]
