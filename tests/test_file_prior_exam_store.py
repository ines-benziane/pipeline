"""FilePriorExamStore in a temporary folder: the chosen prior exam is written, read back identical, replaced."""

from dataclasses import replace
from datetime import datetime

from adapters.storage.file_prior_exam_store import FilePriorExamStore
from runner.domain.prior_exam import BlockSeries, PriorExamChoice

CHOICE = PriorExamChoice(
    exam_id="CL0TEST", prior_id="CL0PRIOR", prior_date="2025-06-12",
    prior_series={("thighs", "dixon3pt"): BlockSeries((21, 22)),
                  ("thighs", "t2map_3exp"): BlockSeries((20,), seg_series=(21, 22))},
    chosen_by="tech", chosen_at=datetime(2026, 12, 10, 11, 30))


def test_no_choice_yet(tmp_path):
    assert FilePriorExamStore(tmp_path).load("CL0TEST") is None


def test_a_saved_choice_comes_back_identical(tmp_path):
    store = FilePriorExamStore(tmp_path)
    store.save(CHOICE)
    assert store.load("CL0TEST") == CHOICE


def test_a_choice_with_nothing_left_to_compute(tmp_path):
    """Every block of the prior exam already computed: no series to keep."""
    store = FilePriorExamStore(tmp_path)
    store.save(replace(CHOICE, prior_series={}))
    assert store.load("CL0TEST").prior_series == {}


def test_choosing_again_replaces_the_earlier_choice(tmp_path):
    store = FilePriorExamStore(tmp_path)
    store.save(CHOICE)
    store.save(replace(CHOICE, prior_id="CL0OLDER", prior_date="2024-01-08"))
    assert (store.load("CL0TEST").prior_id, store.load("CL0TEST").prior_date) == ("CL0OLDER", "2024-01-08")


def test_each_exam_has_its_own_choice(tmp_path):
    store = FilePriorExamStore(tmp_path)
    store.save(CHOICE)
    assert store.load("CL0OTHER") is None
