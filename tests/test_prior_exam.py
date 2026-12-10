"""Prior exam (runner/domain/prior_exam.py): what is left to do for a block of the prior exam, and finding its
series from the current block's series descriptions."""

from datetime import datetime

import pytest

from qc_helpers import validated_qc
from runner.domain.prior_exam import (BlockSeries, BlockState, PriorExamChoice, SeriesMatch, SeriesProblem,
                                      block_state, match_series)
from runner.domain.qc_review import MapDecision

PRIOR = "CL0PRIOR"
DIXON = "VIBE_3TE_CUISSES"
T2 = "T2mapping 2D TRA 17Echos CUISSES"


# --- block_state

def test_never_computed():
    assert block_state(None, []) is BlockState.NOT_COMPUTED


def test_computed_with_a_validated_accepted_qc_of_that_run_is_ready():
    qc = validated_qc(PRIOR, "thighs", "dixon3pt", job_id="run-1")
    assert block_state("run-1", [qc]) is BlockState.READY


def test_computed_without_qc_needs_its_qc():
    assert block_state("run-1", []) is BlockState.QC_TO_DO


def test_a_qc_of_another_run_does_not_count():
    qc = validated_qc(PRIOR, "thighs", "dixon3pt", job_id="run-0")      # the block was computed again since
    assert block_state("run-1", [qc]) is BlockState.QC_TO_DO


def test_a_rejected_map_is_not_ready():
    qc = validated_qc(PRIOR, "thighs", "dixon3pt", job_id="run-1",
                      map_decision=MapDecision.REJECTED, map_reason="Inversion eau/graisse")
    assert block_state("run-1", [qc]) is BlockState.QC_TO_DO


# --- match_series

PRIOR_SERIES = {20: T2, 21: DIXON, 22: DIXON, 23: "TFL_B1map", 24: "TFL_B1map"}


def test_the_two_dixon_series_are_found_by_their_description():
    assert match_series([DIXON, DIXON], PRIOR_SERIES) == SeriesMatch((21, 22))


def test_a_single_series_block():
    assert match_series([T2], PRIOR_SERIES) == SeriesMatch((20,))


def test_numbers_come_out_in_increasing_order():
    assert match_series([DIXON, DIXON], {31: DIXON, 12: DIXON}).series == (12, 31)


@pytest.mark.parametrize("prior", [{20: T2}, {20: T2, 21: DIXON}, {}])
def test_missing_when_the_prior_exam_has_fewer_of_them(prior):
    assert match_series([DIXON, DIXON], prior) == SeriesMatch((), SeriesProblem.MISSING)


def test_ambiguous_when_the_prior_exam_has_more_of_them():
    """E.g. the Dixon acquired twice in the prior exam: a person must choose."""
    prior = {21: DIXON, 22: DIXON, 25: DIXON, 26: DIXON}
    assert match_series([DIXON, DIXON], prior) == SeriesMatch((), SeriesProblem.AMBIGUOUS)


def test_a_renamed_protocol_is_missing():
    assert match_series([DIXON, DIXON], {21: "DIXON_CUISSES", 22: "DIXON_CUISSES"}).problem is SeriesProblem.MISSING


# --- the choice

def test_a_choice_keeps_the_series_of_each_block_to_compute():
    choice = PriorExamChoice("CL0TEST", PRIOR, "2025-06-12",
                             {("thighs", "t2map_3exp"): BlockSeries((20,), seg_series=(21, 22))},
                             "tech", datetime(2026, 12, 10, 11))
    assert choice.prior_series[("thighs", "t2map_3exp")].seg_series == (21, 22)
    assert BlockSeries((21, 22)).seg_series == ()


def test_the_same_sequence_written_differently_over_the_years_is_found():
    """Seen on the station: "VIBE_3TE CUISSES" in 2025, "VIBE_3TE_CUISSES" in 2026."""
    prior = {22: "VIBE_3TE CUISSES", 23: "VIBE_3TE CUISSES", 17: "VIBE_3TE JAMBES", 18: "VIBE_3TE JAMBES"}
    assert match_series([DIXON, DIXON], prior) == SeriesMatch((22, 23))
    assert match_series(["vibe_3te_cuisses", "VIBE_3TE  CUISSES"], prior) == SeriesMatch((22, 23))
