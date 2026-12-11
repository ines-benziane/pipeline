"""Report plan: what the report of an exam will contain, block by block (domain rule plan_block, then plan_report
over the stores). QCs in memory, notes / prior exams / choices in tmp."""

from datetime import datetime

import pytest

from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
from adapters.storage.file_prior_exam_store import FilePriorExamStore
from adapters.storage.file_report_choice_store import FileReportChoiceStore
from qc_helpers import MemoryQCReviewStore, validated_qc
from runner.application.report_plan import plan_report, report_blocks
from runner.domain.doctor_note import DoctorNote
from runner.domain.prior_exam import PriorExamChoice
from runner.domain.qc_review import MapDecision
from runner.domain.report_plan import Availability, ReportChoice, plan_block

EXAM, PRIOR = "CL0TEST", "CL0PRIOR"
FF_T, T2_T, FF_L, T2_L = ("thighs", "dixon3pt"), ("thighs", "t2map_3exp"), ("legs", "dixon3pt"), ("legs", "t2map_3exp")


# --- domain: one block

def test_a_shown_block_is_included_by_default_with_its_note():
    plan = plan_block("thighs", "dixon3pt", Availability.SHOWN, "run", True, True, None)
    assert (plan.included, plan.note_included, plan.prior_shown) == (True, True, True)


@pytest.mark.parametrize("availability", [Availability.NOT_CHECKED, Availability.REJECTED, Availability.NO_RESULT])
def test_a_block_that_cannot_appear_is_never_included(availability):
    plan = plan_block("thighs", "dixon3pt", availability, "run", False, True, None)
    assert (plan.included, plan.prior_shown) == (False, False)


def test_a_block_left_out_takes_its_note_and_prior_with_it():
    choice = ReportChoice(EXAM, left_out_blocks=(FF_T,))
    plan = plan_block("thighs", "dixon3pt", Availability.SHOWN, "run", True, True, choice)
    assert (plan.included, plan.note_included, plan.prior_shown) == (False, False, False)


def test_a_note_can_be_left_out_alone():
    choice = ReportChoice(EXAM, left_out_notes=(FF_T,))
    plan = plan_block("thighs", "dixon3pt", Availability.SHOWN, "run", True, False, choice)
    assert (plan.included, plan.note_included) == (True, False)


# --- application: the 4 blocks of an exam

@pytest.fixture
def stores(tmp_path):
    qc = MemoryQCReviewStore({(EXAM, *FF_T): f"{EXAM}-job", (EXAM, *T2_T): f"{EXAM}-job",
                              (EXAM, *FF_L): f"{EXAM}-job"})
    qc.save(validated_qc(EXAM, *FF_T))
    rejected = validated_qc(EXAM, *T2_T, map_decision=MapDecision.REJECTED, map_reason="r")
    qc.save(rejected)
    return dict(qc_store=qc, note_store=FileDoctorNoteStore(tmp_path / "notes"),
                prior_store=FilePriorExamStore(tmp_path / "prior"),
                choice_store=FileReportChoiceStore(tmp_path / "choices"))


def test_each_block_says_whether_it_can_appear(stores):
    plans = plan_report(EXAM, **stores)

    assert [(p.segment, p.method) for p in plans] == [FF_T, T2_T, FF_L, T2_L]
    assert [p.availability for p in plans] == [Availability.SHOWN, Availability.REJECTED, Availability.NOT_CHECKED,
                                               Availability.NO_RESULT]
    assert report_blocks(plans) == ({FF_T}, set())


def test_the_saved_choice_and_the_notes_are_followed(stores):
    stores["qc_store"].save(validated_qc(EXAM, *FF_L))
    stores["note_store"].save(DoctorNote(EXAM, "thighs", "dixon3pt", "note", (), None, "dr", datetime(2026, 12, 9)))
    stores["note_store"].save(DoctorNote(EXAM, "legs", "dixon3pt", "note", (), None, "dr", datetime(2026, 12, 9)))
    stores["choice_store"].save(ReportChoice(EXAM, left_out_blocks=(FF_L,), left_out_notes=()))

    assert report_blocks(plan_report(EXAM, **stores)) == ({FF_T}, {FF_T})


def test_the_prior_exam_is_compared_only_where_it_is_ready(stores):
    stores["prior_store"].save(PriorExamChoice(EXAM, PRIOR, "2025-06-12", {}, "tech", datetime(2026, 12, 10)))
    stores["qc_store"].report_runs[(PRIOR, *FF_T)] = f"{PRIOR}-job"
    stores["qc_store"].save(validated_qc(PRIOR, *FF_T))

    plans = plan_report(EXAM, **stores)

    assert [p.prior_shown for p in plans] == [True, False, False, False]


# --- file store

def test_no_choice_yet(tmp_path):
    assert FileReportChoiceStore(tmp_path).load(EXAM) is None


def test_a_saved_choice_comes_back_identical(tmp_path):
    store = FileReportChoiceStore(tmp_path)
    choice = ReportChoice(EXAM, (FF_L, T2_L), (FF_T,), "tech", datetime(2026, 12, 11, 10, 5))
    store.save(choice)
    assert store.load(EXAM) == choice
