"""Correctness tests for ClinVar GRCh38 missense ingest helpers."""

from atlas.assets.ingest.clinvar import (
    build_idmapping_lookups,
    map_review_stars,
    normalize_clinical_label,
    parse_clinvar_lines,
    parse_hgvs_missense,
    strip_refseq_version,
)


def test_strip_refseq_version() -> None:
    assert strip_refseq_version("NM_000546.6") == "NM_000546"
    assert strip_refseq_version("NM_000546") == "NM_000546"


def test_parse_hgvs_missense_valid_and_rejects() -> None:
    parsed = parse_hgvs_missense("NM_000546.6(TP53):c.524G>A (p.Arg175His)")
    assert parsed == ("NM_000546.6", 175, "R", "H", "p.Arg175His")

    # 1. Reject synonymous, nonsense, frameshift, and intronic records.
    assert parse_hgvs_missense("NM_000546.6(TP53):c.525C>T (p.Arg175Arg)") is None
    assert parse_hgvs_missense("NM_000546.6(TP53):c.637C>T (p.Arg213Ter)") is None
    assert parse_hgvs_missense("NM_000546.6(TP53):c.80del (p.Arg27fs)") is None
    assert parse_hgvs_missense("NM_000546.6(TP53):c.375+1G>A") is None


def test_normalize_clinical_label() -> None:
    assert normalize_clinical_label("Pathogenic") == "pathogenic"
    assert normalize_clinical_label("Likely pathogenic") == "pathogenic"
    assert normalize_clinical_label("Pathogenic/Likely pathogenic") == "pathogenic"
    assert normalize_clinical_label("Benign") == "benign"
    assert normalize_clinical_label("Likely benign") == "benign"
    assert normalize_clinical_label("Benign/Likely benign") == "benign"
    assert normalize_clinical_label("Uncertain significance") is None
    assert normalize_clinical_label("Conflicting classifications of pathogenicity") is None


def test_map_review_stars() -> None:
    assert map_review_stars("reviewed by expert panel") == 3
    assert map_review_stars("criteria provided, multiple submitters, no conflicts") == 2
    assert map_review_stars("criteria provided, single submitter") == 1
    assert map_review_stars("no assertion criteria provided") == 0


def test_build_idmapping_lookups_filters_reviewed_and_orders_deterministically() -> None:
    lines = iter(
        [
            "P04637\tRefSeq_NT\tNM_000546.6",
            "Q99999\tRefSeq_NT\tNM_000546.6",  # unreviewed, must be ignored
            "P04637\tGeneID\t7157",
            "P04637\tHGNC\tHGNC:11998",
        ]
    )
    refseq_map, gene_map, hgnc_map = build_idmapping_lookups(lines, {"P04637"})
    assert refseq_map == {"NM_000546": "P04637"}
    assert gene_map == {"7157": "P04637"}
    assert hgnc_map == {"HGNC:11998": "P04637"}


def test_parse_clinvar_lines_filters_and_resolves_tiers() -> None:
    tsv_lines = iter(
        [
            "#AlleleID\tType\tName\tGeneID\tGeneSymbol\tHGNC_ID\tClinicalSignificance\t"
            "RS# (dbSNP)\tPhenotypeList\tAssembly\tReviewStatus\tVariationID",
            # 1. Valid GRCh38 missense Pathogenic resolved via RefSeq_NT.
            "1001\tsingle nucleotide variant\tNM_000546.6(TP53):c.524G>A (p.Arg175His)\t"
            "7157\tTP53\tHGNC:11998\tPathogenic\t28934578\tLi-Fraumeni syndrome\t"
            "GRCh38\treviewed by expert panel\t12374",
            # 2. Valid GRCh38 missense Benign resolved via GeneID fallback.
            "1002\tsingle nucleotide variant\tNM_999999.1(BRAF):c.100A>G (p.Ile34Val)\t"
            "673\tBRAF\tHGNC:1097\tLikely benign\t-1\tnot provided\t"
            "GRCh38\tcriteria provided, single submitter\t55501",
            # 3. Excluded: GRCh37 duplicate assembly.
            "1001\tsingle nucleotide variant\tNM_000546.6(TP53):c.524G>A (p.Arg175His)\t"
            "7157\tTP53\tHGNC:11998\tPathogenic\t28934578\tLi-Fraumeni syndrome\t"
            "GRCh37\treviewed by expert panel\t12374",
            # 4. Excluded: VUS significance.
            "1003\tsingle nucleotide variant\tNM_000546.6(TP53):c.500A>G (p.Gln167Arg)\t"
            "7157\tTP53\tHGNC:11998\tUncertain significance\t111\tCancer\t"
            "GRCh38\tcriteria provided, single submitter\t99999",
        ]
    )
    df = parse_clinvar_lines(
        tsv_lines,
        refseq_map={"NM_000546": "P04637"},
        gene_map={"673": "P15056"},
        hgnc_map={},
    )
    assert df.height == 2
    by_vid = {row["variation_id"]: row for row in df.to_dicts()}
    assert by_vid[12374]["uniprot_accession"] == "P04637"
    assert by_vid[12374]["rs_id"] == "rs28934578"
    assert by_vid[12374]["clinical_label"] == "pathogenic"
    assert by_vid[12374]["review_stars"] == 3
    assert by_vid[12374]["mapping_source"] == "RefSeq_NT"

    assert by_vid[55501]["uniprot_accession"] == "P15056"
    assert by_vid[55501]["rs_id"] is None
    assert by_vid[55501]["phenotype_list"] is None
    assert by_vid[55501]["clinical_label"] == "benign"
    assert by_vid[55501]["review_stars"] == 1
    assert by_vid[55501]["mapping_source"] == "GeneID"


def test_parse_clinvar_lines_excludes_somatic_only_variants() -> None:
    tsv_lines = iter(
        [
            "#AlleleID\tType\tName\tGeneID\tGeneSymbol\tHGNC_ID\tClinicalSignificance\t"
            "RS# (dbSNP)\tPhenotypeList\tAssembly\tReviewStatus\tVariationID\tOriginSimple",
            "1001\tsingle nucleotide variant\tNM_000546.6(TP53):c.524G>A (p.Arg175His)\t"
            "7157\tTP53\tHGNC:11998\tPathogenic\t28934578\tLi-Fraumeni syndrome\t"
            "GRCh38\treviewed by expert panel\t12374\tgermline",
            "1002\tsingle nucleotide variant\tNM_000546.6(TP53):c.743G>A (p.Arg248Gln)\t"
            "7157\tTP53\tHGNC:11998\tPathogenic\t11540652\tSomatic tumor\t"
            "GRCh38\treviewed by expert panel\t12375\tsomatic",
        ]
    )
    df = parse_clinvar_lines(
        tsv_lines,
        refseq_map={"NM_000546": "P04637"},
        gene_map={},
        hgnc_map={},
    )
    assert df.height == 1
    assert df.item(0, "variation_id") == 12374
