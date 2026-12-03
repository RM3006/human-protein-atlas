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
from atlas.assets.ingest.reactome import parse_reactome_tsv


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
    df = parse_reactome_tsv(tsv)
    assert dict(df.schema) == REACTOME_SCHEMA
    assert df.height == 1
    assert df.item(0, "uniprot_accession") == "P01308"
    assert df.item(0, "reactome_id") == "R-HSA-109582"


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
        CREATE TABLE assays (assay_id INT, tid INT);
        CREATE TABLE activities (
            activity_id INT, assay_id INT, molregno INT,
            standard_type TEXT, pchembl_value REAL, standard_value REAL, standard_units TEXT
        );
        INSERT INTO molecule_dictionary VALUES (1, 'CHEMBL85');
        INSERT INTO component_sequences VALUES (10, 'P14416'), (11, 'Q99999');
        INSERT INTO target_dictionary VALUES
            (100, 'CHEMBL217', 'Homo sapiens', 'SINGLE PROTEIN'),
            (101, 'CHEMBL999', 'Rattus norvegicus', 'SINGLE PROTEIN');
        INSERT INTO target_components VALUES (100, 10), (101, 11);
        INSERT INTO assays VALUES (1000, 100), (1001, 101);
        INSERT INTO activities VALUES
            (1, 1000, 1, 'Ki', 8.4, 3.98, 'nM'),
            (2, 1000, 1, 'IC50', NULL, 50.0, 'nM'),
            (3, 1001, 1, 'Ki', 7.1, 79.4, 'nM');
        """
    )
    conn.commit()
    conn.close()

    df = filter_chembl_sqlite(db_path)
    assert dict(df.schema) == BIOACTIVITY_RAW_SCHEMA
    assert df.height == 1
    assert df.item(0, "chembl_id") == "CHEMBL85"
    assert df.item(0, "uniprot_accession") == "P14416"
    assert df.item(0, "pchembl_value") == 8.4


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

    ct_26 = pl.DataFrame(
        {"drugId": ["CHEMBL1"], "targetId": ["ENSG1"], "maxClinicalStage": ["APPROVAL"]}
    )
    norm_26 = normalize_drug_phase_history_df(ct_26, "26.03")
    assert norm_26.item(0, "max_phase") == 4

    with pytest.raises(RuntimeError, match="Unexpected maxClinicalStage"):
        normalize_drug_phase_history_df(
            pl.DataFrame({"drugId": ["C"], "targetId": ["E"], "maxClinicalStage": ["BAD"]}),
            "26.03",
        )
