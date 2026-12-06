"""Value-checking tests for the v2 Guided Tour content and step logic (apps/ui/tour.py)."""

from apps.ui import tour

VALID_PAGE_KEYS = {"discover", "atlas", "target", "ai_lab"}


def test_tour_has_five_v2_steps_covering_all_pages() -> None:
    assert len(tour.TOUR_STEPS) == 5
    covered = {step.page_key for step in tour.TOUR_STEPS}
    assert covered == VALID_PAGE_KEYS


def test_tour_step_accessions_and_clean_copy() -> None:
    accessions = [step.accession for step in tour.TOUR_STEPS]
    assert accessions == ["P00533", "P00533", "P00533", "P14416", "P04637"]
    for step in tour.TOUR_STEPS:
        assert step.title
        assert step.narration
        assert step.page_label
        assert "\u2014" not in step.title
        assert "\u2014" not in step.narration


def test_progress_and_boundary_helpers() -> None:
    assert tour.progress_label(0) == "Step 1 of 5"
    assert tour.progress_label(4) == "Step 5 of 5"
    assert tour.is_first_step(0)
    assert not tour.is_first_step(1)
    assert not tour.is_last_step(3)
    assert tour.is_last_step(4)
