"""Value-checking tests for Phase 2 gnomAD, Reactome, ChEMBL, and OT history ingests."""

import sqlite3
from pathlib import Path

import polars as pl
import pytest

from atlas.assets.ingest.chembl import (
    BIOACTIVITY_RAW_SCHEMA,
    TARGET_RAW_SCHEMA,
    filter_chembl_sqlite,
    parse_chembl_uniprot_mapping,
)
from atlas.assets.ingest.gnomad import RAW_SCHEMA as GNOMAD_SCHEMA
from atlas.assets.ingest.gnomad import parse_gnomad_constraint_tsv
from atlas.assets.ingest.opentargets import (
    normalize_association_history_df,
    normalize_drug_phase_history_df,
)
from atlas.assets.ingest.reactome import RAW_SCHEMA as REACTOME_SCHEMA
from atlas.assets.ingest.reactome import parse_reactome_tsv, resolve_top_level_pathways


def test_parse_gnomad_constraint_prefers_mane_over_canonical_and_drops_refseq() -> None:
    tsv = (
        b"gene\tgene_id\ttranscript\tcanonical\tmane_select\tlof.oe_ci.upper\tlof.pLI\tmis.z_score\n"
        b"A1BG\t1\tNM_130786.4\ttrue\ttrue\t1.05\t0.0\t0.1\n"
        b"INS\tENSG00000254647\tENST00000250971\ttrue\tfalse\t0.95\t0.10\t0.5\n"
        b"INS\tENSG00000254647\tENST00000381330\tfalse\ttrue\t0.42\t0.85\t1.2\n"
    )
    df = parse_gnomad_constraint_tsv(tsv)
    assert dict(df.schema) == GNOMAD_SCHEMA
    assert df.height == 1
    assert df.item(0, "ensembl_gene_id") == "ENSG00000254647"
    assert df.item(0, "transcript_id") == "ENST00000381330"
    assert df.item(0, "loeuf_score") == 0.42
    assert df.item(0, "pli_score") == 0.85
    assert df.item(0, "mis_z_score") == 1.2


def test_parse_reactome_filters_human_and_dedups() -> None:
    tsv = (
        b"P01308\tR-HSA-109582\thttps://reactome.org/1\tInsulin processing\tTAS\tHomo sapiens\n"
        b"P01308\tR-HSA-109582\thttps://reactome.org/1\tInsulin processing\tIEA\tHomo sapiens\n"
        b"P01308\tR-MMU-999\thttps://reactome.org/2\tMouse pathway\tIEA\tMus musculus\n"
    )
    relations = b"R-HSA-392499\tR-HSA-264876\nR-HSA-264876\tR-HSA-109582\nR-MMU-1\tR-MMU-999\n"
    pathways = (
        b"R-HSA-392499\tMetabolism of proteins\tHomo sapiens\n"
        b"R-HSA-264876\tInsulin processing parent\tHomo sapiens\n"
        b"R-HSA-109582\tInsulin processing\tHomo sapiens\n"
        b"R-MMU-1\tMouse root\tMus musculus\n"
    )
    top_map = resolve_top_level_pathways(relations, pathways)
    assert top_map["R-HSA-109582"] == ("R-HSA-392499", "Metabolism of proteins")
    assert top_map["R-HSA-392499"] == ("R-HSA-392499", "Metabolism of proteins")

    df = parse_reactome_tsv(tsv, top_level_map=top_map)
    assert dict(df.schema) == REACTOME_SCHEMA
    assert df.height == 1
    assert df.item(0, "uniprot_accession") == "P01308"
    assert df.item(0, "reactome_id") == "R-HSA-109582"
    assert df.item(0, "top_level_reactome_id") == "R-HSA-392499"
    assert df.item(0, "top_level_pathway_name") == "Metabolism of proteins"


def test_resolve_top_level_pathways_picks_deterministic_root_on_multi_parent() -> None:
    relations = b"R-HSA-200000\tR-HSA-500000\nR-HSA-100000\tR-HSA-500000\n"
    pathways = (
        b"R-HSA-200000\tSignal Transduction\tHomo sapiens\n"
        b"R-HSA-100000\tImmune System\tHomo sapiens\n"
        b"R-HSA-500000\tShared Child\tHomo sapiens\n"
    )
    top_map = resolve_top_level_pathways(relations, pathways)
    assert top_map["R-HSA-500000"] == ("R-HSA-100000", "Immune System")


def test_parse_chembl_uniprot_mapping_prefers_single_protein() -> None:
    tsv = (
        b"# chembl_37 target list\n"
        b"P14416\tCHEMBL2095169\tDRD2 complex\tPROTEIN COMPLEX\n"
        b"P14416\tCHEMBL217\tDopamine D2 receptor\tSINGLE PROTEIN\n"
    )
    df = parse_chembl_uniprot_mapping(tsv)
    assert dict(df.schema) == TARGET_RAW_SCHEMA
    assert df.height == 1
    assert df.item(0, "chembl_target_id") == "CHEMBL217"


def test_filter_chembl_sqlite_selects_human_single_protein_pchembl(tmp_path: Path) -> None:
    db_path = tmp_path / "mini_chembl.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE molecule_dictionary (molregno INT, chembl_id TEXT);
        CREATE TABLE component_sequences (component_id INT, accession TEXT);
        CREATE TABLE target_dictionary (tid INT, chembl_id TEXT, organism TEXT, target_type TEXT);
        CREATE TABLE target_components (tid INT, component_id INT);
        CREATE TABLE assays (assay_id INT, tid INT, assay_type TEXT, confidence_score INT);
        CREATE TABLE activities (
            activity_id INT, assay_id INT, molregno INT,
            standard_type TEXT, standard_relation TEXT, pchembl_value REAL,
            standard_value REAL, standard_units TEXT,
            data_validity_comment TEXT, potential_duplicate INT
        );
        INSERT INTO molecule_dictionary VALUES (1, 'CHEMBL85'), (2, 'CHEMBL99');
        INSERT INTO component_sequences VALUES (10, 'P14416'), (11, 'Q99999');
        INSERT INTO target_dictionary VALUES
            (100, 'CHEMBL217', 'Homo sapiens', 'SINGLE PROTEIN'),
            (101, 'CHEMBL999', 'Rattus norvegicus', 'SINGLE PROTEIN');
        INSERT INTO target_components VALUES (100, 10), (101, 11);
        INSERT INTO assays VALUES
            (1000, 100, 'B', 9),
            (1001, 101, 'B', 9),
            (1002, 100, 'F', 8),
            (1003, 100, 'B', 4),
            (1004, 100, 'A', 9);
        INSERT INTO activities VALUES
            (1, 1000, 1, 'Ki', '=', 8.4, 3.98, 'nM', NULL, 0),
            (2, 1000, 1, 'IC50', '=', NULL, 50.0, 'nM', NULL, 0),
            (3, 1001, 1, 'Ki', '=', 7.1, 79.4, 'nM', NULL, 0),
            (4, 1002, 2, 'EC50', '=', 7.5, 31.6, 'nM', NULL, 0),
            (5, 1000, 1, 'IC50', '>', 6.0, 1000.0, 'nM', NULL, 0),
            (6, 1000, 1, 'IC50', '=', 7.0, 100.0, 'nM', 'Outside typical range', 0),
            (7, 1000, 1, 'IC50', '=', 7.0, 100.0, 'nM', NULL, 1),
            (8, 1003, 1, 'IC50', '=', 7.0, 100.0, 'nM', NULL, 0),
            (9, 1000, 1, 'Potency', '=', 6.5, 316.2, 'nM', NULL, 0),
            (10, 1004, 1, 'IC50', '=', 7.0, 100.0, 'nM', NULL, 0);
        """
    )
    conn.commit()
    conn.close()

    df = filter_chembl_sqlite(db_path).sort("chembl_id")
    assert dict(df.schema) == BIOACTIVITY_RAW_SCHEMA
    assert df.height == 2
    assert df.item(0, "chembl_id") == "CHEMBL85"
    assert df.item(0, "uniprot_accession") == "P14416"
    assert df.item(0, "assay_type") == "B"
    assert df.item(0, "confidence_score") == 9
    assert df.item(0, "pchembl_value") == 8.4
    assert df.item(1, "chembl_id") == "CHEMBL99"
    assert df.item(1, "standard_type") == "EC50"
    assert df.item(1, "assay_type") == "F"
    assert df.item(1, "confidence_score") == 8


def test_normalize_ot_history_helpers_handle_25_and_26_schemas() -> None:
    assoc_25 = pl.DataFrame(
        {"diseaseId": ["EFO_1", "EFO_2"], "targetId": ["ENSG1", "ENSG1"], "score": [0.05, 0.72]}
    )
    norm_assoc = normalize_association_history_df(assoc_25, "25.03")
    assert norm_assoc.height == 1
    assert norm_assoc.item(0, "release_version") == "25.03"
    assert norm_assoc.item(0, "overall_score") == 0.72

    kd_25 = pl.DataFrame({"drugId": ["CHEMBL1"], "targetId": ["ENSG1"], "phase": [3.0]})
    norm_25 = normalize_drug_phase_history_df(kd_25, "25.09")
    assert norm_25.item(0, "max_phase") == 3
    assert norm_25.item(0, "schema_epoch") == "known_drug"

    ct_26 = pl.DataFrame(
        {"drugId": ["CHEMBL1"], "targetId": ["ENSG1"], "maxClinicalStage": ["APPROVAL"]}
    )
    norm_26 = normalize_drug_phase_history_df(ct_26, "26.03")
    assert norm_26.item(0, "max_phase") == 4
    assert norm_26.item(0, "schema_epoch") == "clinical_target"

    with pytest.raises(RuntimeError, match="Unexpected maxClinicalStage"):
        normalize_drug_phase_history_df(
            pl.DataFrame({"drugId": ["C"], "targetId": ["E"], "maxClinicalStage": ["BAD"]}),
            "26.03",
        )
