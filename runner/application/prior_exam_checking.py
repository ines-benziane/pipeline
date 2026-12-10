"""Check the prior exam chosen for an exam: for each block the current exam has, what is left to do for the prior
exam (nothing, its QC, or computing it), and the prior exam's series proposed for the blocks to compute.
Used by the prior exam window, before the Run (door 1) and at report time (door 2)."""

from dataclasses import dataclass

from runner.domain.blocks import BLOCKS
from runner.domain.prior_exam import (BlockSeries, BlockState, SeriesMatch, SeriesProblem, block_state,
                                      match_series)

@dataclass(frozen=True)
class BlockCheck:
    """What is left to do for one block of prior exam, and the series proposed to compute it."""
    segment : str
    method : str
    state : BlockState
    proposed : BlockSeries | None = None
    problem : SeriesProblem | None = None

def check_prior_exam(exam_id, current, prior_id, catalog, qc_store):
    """For each block of the current exam, tell what is left to do for the prior exam, and propose the prior
    exam's series for the blocks to compute.
    current: {(segment, method): BlockSeries} of the current exam: from its sections before the Run (door 1),
    from its runs afterwards (door 2, see current_series_from_runs)."""
    current_names = _names(catalog, exam_id)
    prior_names = _names(catalog, prior_id)
    checks = []
    for segment, method in BLOCKS:
        if (segment, method) not in current:
            continue                    # a block the current exam does not have: nothing to compare
        state = block_state(qc_store.report_run_id(prior_id, segment, method),
                            qc_store.list_for_block(prior_id, segment, method))
        if state is not BlockState.NOT_COMPUTED:
            checks.append(BlockCheck(segment, method, state))           # never computed again
        else:
            checks.append(_propose(segment, method, current[(segment, method)], current_names, prior_names))
    return checks


def current_series_from_runs(exam_id, qc_store, job_store):
    """{(segment, method): BlockSeries} of the run the report reads for each block of the exam;
    blocks never computed are left out."""
    jobs = {job.job_id: job for job in job_store.load_exam_jobs(exam_id)}
    current = {}
    for segment, method in BLOCKS:
        job = jobs.get(qc_store.report_run_id(exam_id, segment, method))
        if job is not None:
            current[(segment, method)] = BlockSeries(tuple(job.series), tuple(job.seg_series or ()))
    return current


def _names(catalog, exam_id):
    """{series number: description} of an exam, from the PACS. A number used by several studies of the exam with
    different descriptions gets None: it cannot be told apart, so it is never proposed nor matched."""
    names = {}
    for s in catalog.show_series(exam_id):
        number = int(s.series_id)
        names[number] = s.description if names.get(number, s.description) == s.description else None
    return names


def _propose(segment, method, current, current_names, prior_names):
    """The prior exam's series for a block to compute: same descriptions as the current exam's series
    (and, for a T2, as its segmentation series)."""
    main = _match(current.series, current_names, prior_names)
    seg = _match(current.seg_series, current_names, prior_names)
    problem = main.problem or seg.problem
    if problem:
        return BlockCheck(segment, method, BlockState.NOT_COMPUTED, problem=problem)
    return BlockCheck(segment, method, BlockState.NOT_COMPUTED, proposed=BlockSeries(main.series, seg.series))


def _match(numbers, current_names, prior_names):
    if not numbers:
        return SeriesMatch(())
    wanted = [current_names.get(int(n)) for n in numbers]
    if None in wanted:      # a current series unknown to the PACS (e.g. computed from a folder): nothing to match
        return SeriesMatch((), SeriesProblem.MISSING)
    return match_series(wanted, prior_names)


def blocks_to_compute(choice, qc_store):
    """[(segment, method, BlockSeries)] of the chosen prior exam still to compute, at the moment of the Run:
    the blocks given series in the choice and whose results the report does not have yet. A block computed in
    the meantime (another Run, another exam's choice) is never computed again."""
    return [(segment, method, series) for (segment, method), series in choice.prior_series.items()
            if qc_store.report_run_id(choice.prior_id, segment, method) is None]


def report_exam_ids(exam_id, prior_store):
    """The exams a report shows: the exam, then the prior exam chosen for it, if any."""
    choice = prior_store.load(exam_id)
    return [exam_id] if choice is None else [exam_id, choice.prior_id]
