"""Plan an exam's report before generating it: for each block, whether it can appear, whether the user keeps it,
its doctor's note, and whether the chosen prior exam can be compared. The report window shows this plan; the
generator follows it, so the PDF holds exactly what the user saw."""

from runner.domain.blocks import BLOCKS
from runner.domain.prior_exam import BlockState, block_state
from runner.domain.qc_review import SectionFate, latest_validated, section_plan
from runner.domain.report_plan import Availability, plan_block


def plan_report(exam_id, qc_store, note_store, prior_store, choice_store):
    """[BlockPlan] of the 4 blocks of the exam, in report order."""
    choice = choice_store.load(exam_id)
    prior = prior_store.load(exam_id)
    plans = []
    for segment, method in BLOCKS:
        run_id = qc_store.report_run_id(exam_id, segment, method)
        prior_shown = prior is not None and block_state(
            qc_store.report_run_id(prior.prior_id, segment, method),
            qc_store.list_for_block(prior.prior_id, segment, method)) is BlockState.READY
        plans.append(plan_block(segment, method, _availability(qc_store, exam_id, segment, method, run_id), run_id,
                                note_store.load_note(exam_id, segment, method) is not None, prior_shown, choice))
    return plans


def _availability(qc_store, exam_id, segment, method, run_id):
    if run_id is None:
        return Availability.NO_RESULT
    qcs = [qc for qc in qc_store.list_for_block(exam_id, segment, method) if qc.job_id == run_id]
    qc = latest_validated(qcs)
    if qc is None:
        return Availability.NOT_CHECKED
    return Availability.SHOWN if section_plan(qc).fate is SectionFate.SHOWN else Availability.REJECTED


def report_blocks(plans):
    """(blocks kept in the report, blocks whose note is printed) as sets of (segment, method)."""
    return ({(p.segment, p.method) for p in plans if p.included},
            {(p.segment, p.method) for p in plans if p.note_included})
