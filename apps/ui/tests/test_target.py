"""Value-checking tests for Page 3 Target Deep-Dive queries, 3D viewer, and charts."""

from collections.abc import Iterator
from typing import Any, cast

import duckdb
import pytest

from apps.ui import data, theme
from apps.ui.components import structure_3d
from apps.ui.views import target

_TARGET_FIXTURE_SQL = """
CREATE TABLE dim_protein (
    uniprot_accession VARCHAR, gene_symbol VARCHAR, protein_name VARCHAR,
    sequence_length BIGINT, sequence VARCHAR, pfam_id VARCHAR,
    function_raw VARCHAR, function_friendly VARCHAR, tagline VARCHAR,
    is_curated BOOLEAN, ensembl_gene_id VARCHAR, string_protein_id VARCHAR,
    chembl_target_id VARCHAR, pdb_count INTEGER, has_experimental_structure BOOLEAN,
    loeuf_score DOUBLE, pli_score DOUBLE, mis_z_score DOUBLE,
    sm_tractability_tier VARCHAR, ab_tractability_tier VARCHAR,
    has_protac_tractability BOOLEAN, has_other_clinical_modality BOOLEAN,
    is_druggable_sm BOOLEAN, is_druggable_ab BOOLEAN, has_safety_liability BOOLEAN,
    max_tissue_ntpm DOUBLE, tissue_specificity_tau DOUBLE, top_tissue VARCHAR,
    is_vital_organ_top_tissue BOOLEAN, tissue_specificity VARCHAR,
    tissue_distribution VARCHAR, protein_class VARCHAR,
    subcellular_location VARCHAR, subcellular_compartment VARCHAR, family_group VARCHAR
);
INSERT INTO dim_protein VALUES
('P00533','EGFR','Epidermal growth factor receptor',1210,'MRPSGTAGAALLALLAALCPASRALEEKK',
 'PF07714','Receptor tyrosine kinase binding ligands of the EGF family.',
 'EGFR controls cell growth signals.','cell growth switch',TRUE,'ENSG00000146648',
 '9606.ENSP00000275493','CHEMBL203',142,TRUE,0.30,0.99,3.5,'Clinical Precedence',
 'Clinical Precedence',TRUE,FALSE,TRUE,TRUE,TRUE,85.0,0.45,'placenta',FALSE,
 'Low tissue specificity','Detected in all','Enzymes','Plasma membrane',
 'Plasma membrane','Enzymes'),
('P04626','ERBB2','Receptor tyrosine-protein kinase erbB-2',1255,'MELAALCRWGLLLALLPPGAASTQVCT',
 'PF07714','Protein tyrosine kinase part of cell surface receptor complexes.',
 'HER2 partners with EGFR.','HER2 partner',TRUE,'ENSG00000141736',
 '9606.ENSP00000269571','CHEMBL1824',60,TRUE,0.35,0.98,2.9,'Clinical Precedence',
 'Clinical Precedence',TRUE,FALSE,TRUE,TRUE,TRUE,40.0,0.52,'skin',FALSE,
 'Low tissue specificity','Detected in all','Enzymes','Plasma membrane',
 'Plasma membrane','Enzymes');

CREATE TABLE dim_disease (efo_id VARCHAR, disease_name VARCHAR, therapeutic_area VARCHAR);
INSERT INTO dim_disease VALUES ('EFO_0000305','breast carcinoma','cancer or benign tumor');

CREATE TABLE fact_protein_disease (
    uniprot_accession VARCHAR, efo_id VARCHAR, overall_score DECIMAL(10, 6)
);
INSERT INTO fact_protein_disease VALUES ('P00533','EFO_0000305',0.88);

CREATE TABLE fact_protein_disease_evidence (
    uniprot_accession VARCHAR, efo_id VARCHAR,
    genetic_score DECIMAL(10, 6), somatic_score DECIMAL(10, 6),
    known_drug_score DECIMAL(10, 6), functional_score DECIMAL(10, 6),
    animal_model_score DECIMAL(10, 6), rna_score DECIMAL(10, 6),
    literature_score DECIMAL(10, 6), pathway_score DECIMAL(10, 6)
);
INSERT INTO fact_protein_disease_evidence VALUES
('P00533','EFO_0000305',0.25,0.72,0.90,0.40,0.20,0.15,0.85,0.60);

CREATE TABLE dim_drug (
    chembl_id VARCHAR, drug_name VARCHAR, max_phase SMALLINT,
    modality VARCHAR, has_been_withdrawn BOOLEAN, has_black_box_warning BOOLEAN
);
INSERT INTO dim_drug VALUES
('CHEMBL939','Gefitinib',4,'Small molecule',FALSE,FALSE),
('CHEMBL555','WithdrawnMab',4,'Antibody',TRUE,TRUE);

CREATE TABLE fact_drug_target_disease (
    chembl_id VARCHAR, uniprot_accession VARCHAR, efo_id VARCHAR,
    target_max_phase SMALLINT, mechanism_of_action VARCHAR, action_type VARCHAR
);
INSERT INTO fact_drug_target_disease VALUES
('CHEMBL939','P00533','EFO_0000305',4,'EGFR inhibitor','INHIBITOR'),
('CHEMBL555','P00533','EFO_0000305',4,'EGFR blocker','INHIBITOR');

CREATE TABLE fact_bioactivity (
    chembl_id VARCHAR, uniprot_accession VARCHAR, standard_type VARCHAR,
    assay_type VARCHAR, median_pchembl DOUBLE, median_value_nm DOUBLE,
    assay_count INTEGER, max_confidence_score SMALLINT,
    is_clinical_drug BOOLEAN, n_active_targets INTEGER
);
INSERT INTO fact_bioactivity VALUES
('CHEMBL939','P00533','IC50','B',8.2,6.3,12,9,TRUE,3),
('CHEMBL99999','P00533','Ki','B',7.5,31.6,4,9,FALSE,1),
('CHEMBL88888','P00533','IC50','F',6.5,316.2,1,8,FALSE,10);

CREATE TABLE fact_target_safety (
    uniprot_accession VARCHAR, safety_event VARCHAR, event_id VARCHAR,
    datasource VARCHAR, effect_direction VARCHAR, affected_biosystems VARCHAR
);
INSERT INTO fact_target_safety VALUES
('P00533','Skin rash','EFO_1','Force','Inhibition','skin');

CREATE TABLE fact_protein_tissue (
    uniprot_accession VARCHAR, tissue_name VARCHAR, ntpm DOUBLE, tissue_rank INTEGER
);
INSERT INTO fact_protein_tissue VALUES
('P00533','placenta',85.0,1),
('P00533','skin',45.0,2);

CREATE TABLE fact_interaction (
    uniprot_a VARCHAR, uniprot_b VARCHAR, combined_score INTEGER,
    physical_score INTEGER, is_physical_interaction BOOLEAN
);
INSERT INTO fact_interaction VALUES
('P00533','P04626',999,950,TRUE);

CREATE TABLE fact_variant (
    uniprot_accession VARCHAR, protein_pos INTEGER, ref_aa VARCHAR, alt_aa VARCHAR,
    hgvs_p VARCHAR, rs_id VARCHAR, variation_id BIGINT, clinical_label VARCHAR,
    clinical_significance_raw VARCHAR, review_stars SMALLINT, review_status VARCHAR,
    phenotype_list VARCHAR, esm2_llr DOUBLE, was_windowed BOOLEAN, is_scored BOOLEAN
);
INSERT INTO fact_variant VALUES
('P00533',858,'L','R','p.Leu858Arg','rs121434568',1001,'pathogenic',
 'Pathogenic',2,'criteria','Lung cancer',-9.5,FALSE,TRUE),
('P00533',521,'R','K','p.Arg521Lys','rs2227983',1002,'benign',
 'Benign',2,'criteria','Not provided',-0.3,FALSE,TRUE),
('P00533',100,'A','T','p.Ala100Thr',NULL,1003,'benign',
 'Benign',0,'no criteria','None',-0.1,FALSE,TRUE);
"""


@pytest.fixture
def target_conn() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(":memory:")
    connection.execute(_TARGET_FIXTURE_SQL)
    yield connection
    connection.close()


def test_target_deep_dive_queries_and_faceted_bioactivity(
    target_conn: duckdb.DuckDBPyConnection,
) -> None:
    profile = data.fetch_target_profile_v2(target_conn, "P00533")
    assert profile is not None
    assert profile["total_drugs_phase3plus"] == 2
    assert profile["total_partners"] == 1
    assert profile["physical_partners"] == 1
    assert profile["pathogenic_variants"] == 1

    # 1. Verify ClinVar review_stars filter excludes 0-star variant at min_stars=1.
    vars_1star = data.fetch_target_variants(target_conn, "P00533", min_stars=1)
    assert len(vars_1star) == 2
    assert vars_1star[0]["hgvs_p"] == "p.Leu858Arg"

    # 2. Verify ChEMBL defaults to clinical drugs only and probe toggle enforces assay_count >= 2.
    clin_only = data.fetch_target_bioactivity(target_conn, "P00533", include_probes=False)
    assert [r["chembl_id"] for r in clin_only] == ["CHEMBL939"]
    with_probes = data.fetch_target_bioactivity(target_conn, "P00533", include_probes=True)
    assert [r["chembl_id"] for r in with_probes] == ["CHEMBL939", "CHEMBL99999"]

    # 3. Verify physical interaction filter and safety table.
    phys = data.fetch_target_interactions_v2(target_conn, "P00533", physical_only=True)
    assert len(phys) == 1 and phys[0]["uniprot_accession"] == "P04626"
    safety = data.fetch_target_safety(target_conn, "P00533")
    assert safety[0]["safety_event"] == "Skin rash"


def test_structure_3d_html_biophysics_and_editorial_charts(
    target_conn: duckdb.DuckDBPyConnection,
) -> None:
    # 1. Verify 3D AlphaFold HTML references AlphaFold DB v4 mmCIF and locked palette.
    plddt_html = structure_3d.build_structure_viewer_html("P00533", color_mode="plddt")
    assert "AF-P00533-F1-model_v4.cif" in plddt_html
    assert theme.SEMANTIC.plddt_very_high in plddt_html

    clinvar_html = structure_3d.build_structure_viewer_html(
        "P00533", color_mode="clinvar", pathogenic_positions=[858], benign_positions=[521]
    )
    assert theme.SEMANTIC.clinvar_pathogenic in clinvar_html
    assert theme.CLINVAR_BENIGN_COLOR in clinvar_html

    # 2. Verify precursor biophysics helper returns finite MW, pI, and GRAVY.
    bio = target.compute_precursor_biophysics("MRPSGTAGAALLALLAALCPASRALEEKK")
    assert bio["mw_kda"] > 2.5
    assert 0.0 < bio["pi"] < 14.0

    # 3. Verify all 4 tab charts follow editorial Plotly layout and <extra></extra>.
    variants = data.fetch_target_variants(target_conn, "P00533", min_stars=1)
    diseases = data.fetch_target_disease_evidence(target_conn, "P00533")
    bio_rows = data.fetch_target_bioactivity(target_conn, "P00533", include_probes=True)
    tissues = data.fetch_target_tissues(target_conn, "P00533")
    partners = data.fetch_target_interactions_v2(target_conn, "P00533")

    for fig in (
        target.build_variant_track_chart(variants, 1210),
        target.build_evidence_channel_chart(diseases[0]),
        target.build_bioactivity_chart(bio_rows),
        target.build_tissue_expression_chart(tissues),
        target.build_ppi_network_chart("EGFR", partners),
    ):
        fig_dict = cast(dict[str, Any], fig.to_dict())  # pyright: ignore[reportUnknownMemberType]
        assert fig_dict["layout"]["paper_bgcolor"] == "rgba(0,0,0,0)"
        assert fig_dict["layout"]["hoverlabel"]["bgcolor"] == theme.CHROME.canvas_bg
        for trace in fig_dict["data"]:
            if trace.get("hoverinfo") == "skip":
                continue
            assert "<extra></extra>" in trace["hovertemplate"]
