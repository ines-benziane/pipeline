"""check_prior_exam (runner/application/prior_exam_checking.py): for each block the current exam has, what is left
to do for the prior exam, and the prior exam's series proposed for the blocks to compute. Fake PACS, stores in tmp."""

from adapters.storage.file_job_store import FileJobStore
from qc_helpers import MemoryQCReviewStore, validated_qc
from runner.application.prior_exam_checking import BlockCheck, check_prior_exam, current_series_from_runs
from runner.domain.job import Job, JobState
from runner.domain.prior_exam import BlockSeries, BlockState, SeriesProblem
from runner.ports.exam_catalog import SeriesSummary

EXAM, PRIOR = "CL0TEST", "CL0PRIOR"
DIXON_T, T2_T = "VIBE_3TE_CUISSES", "T2mapping 2D TRA 17Echos CUISSES"
DIXON_L, T2_L = "VIBE_3TE_JAMBES", "T2mapping 2D TRA 17Echos JAMBES"


class FakeCatalog:
    def __init__(self, series_by_exam):
        self.series_by_exam = series_by_exam

    def show_series(self, exam_id):
        return [SeriesSummary(d, str(n)) for n, d in sorted(self.series_by_exam[exam_id].items())]


CATALOG = FakeCatalog({
    EXAM: {15: T2_T, 18: DIXON_T, 19: DIXON_T, 28: T2_L, 31: DIXON_L, 32: DIXON_L},
    PRIOR: {20: T2_T, 21: DIXON_T, 22: DIXON_T, 33: T2_L, 34: DIXON_L, 35: DIXON_L},
})


def _check(tmp_path, blocks, qcs=None, catalog=None, reads_extra=None):
    """check_prior_exam on a current exam computed with these blocks (door 2: series read from its runs)."""
    jobs, reads = _current_exam(tmp_path, blocks)
    reads.update(reads_extra or {})
    qcs = qcs or MemoryQCReviewStore()
    qcs.report_runs.update(reads)
    return check_prior_exam(EXAM, current_series_from_runs(EXAM, qcs, jobs), PRIOR, catalog or CATALOG, qcs)


def _current_exam(tmp_path, blocks):
    """The current exam: one finished run per block {(segment, method): (series, seg_series)}, read by the report."""
    jobs, reads = FileJobStore(tmp_path / "jobs"), {}
    for i, ((segment, method), (series, seg_series)) in enumerate(blocks.items()):
        job_id = f"{EXAM}-run{i}"
        jobs.save(Job(exam_id=EXAM, source_dir=None, segment=segment, method_name=method, series=list(series),
                      seg_series=list(seg_series) or None, state=JobState.RESULTS_READY, job_id=job_id))
        reads[(EXAM, segment, method)] = job_id
    return jobs, reads


ALL_FOUR = {("thighs", "dixon3pt"): ((18, 19), ()), ("thighs", "t2map_3exp"): ((15,), (18, 19)),
            ("legs", "dixon3pt"): ((31, 32), ()), ("legs", "t2map_3exp"): ((28,), (31, 32))}


def test_prior_exam_never_computed_every_series_is_proposed(tmp_path):
    checks = _check(tmp_path, ALL_FOUR)

    assert checks == [
        BlockCheck("thighs", "dixon3pt", BlockState.NOT_COMPUTED, proposed=BlockSeries((21, 22))),
        BlockCheck("thighs", "t2map_3exp", BlockState.NOT_COMPUTED, proposed=BlockSeries((20,), (21, 22))),
        BlockCheck("legs", "dixon3pt", BlockState.NOT_COMPUTED, proposed=BlockSeries((34, 35))),
        BlockCheck("legs", "t2map_3exp", BlockState.NOT_COMPUTED, proposed=BlockSeries((33,), (34, 35))),
    ]


def test_a_prior_block_already_computed_is_never_computed_again(tmp_path):
    qcs = MemoryQCReviewStore()
    qcs.save(validated_qc(PRIOR, "thighs", "dixon3pt", job_id="prior-run-ff"))
    prior_runs = {(PRIOR, "thighs", "dixon3pt"): "prior-run-ff",        # computed, QC validated
                  (PRIOR, "thighs", "t2map_3exp"): "prior-run-t2"}      # computed, never checked

    checks = {(c.segment, c.method): c for c in _check(tmp_path, ALL_FOUR, qcs, reads_extra=prior_runs)}

    assert checks[("thighs", "dixon3pt")] == BlockCheck("thighs", "dixon3pt", BlockState.READY)
    assert checks[("thighs", "t2map_3exp")] == BlockCheck("thighs", "t2map_3exp", BlockState.QC_TO_DO)
    assert checks[("legs", "dixon3pt")].state is BlockState.NOT_COMPUTED


def test_only_the_blocks_the_current_exam_has(tmp_path):
    checks = _check(tmp_path, {("thighs", "dixon3pt"): ((18, 19), ())})
    assert [(c.segment, c.method) for c in checks] == [("thighs", "dixon3pt")]


def test_series_not_found_in_the_prior_exam(tmp_path):
    catalog = FakeCatalog({EXAM: CATALOG.series_by_exam[EXAM], PRIOR: {21: "VIBE 3TE CUISSES (renamed)"}})
    [check] = _check(tmp_path, {("thighs", "dixon3pt"): ((18, 19), ())}, catalog=catalog)

    assert (check.proposed, check.problem) == (None, SeriesProblem.MISSING)


def test_a_t2_whose_segmentation_series_are_ambiguous(tmp_path):
    prior = {**CATALOG.series_by_exam[PRIOR], 40: DIXON_T, 41: DIXON_T}     # thighs Dixon acquired twice
    catalog = FakeCatalog({EXAM: CATALOG.series_by_exam[EXAM], PRIOR: prior})
    [check] = _check(tmp_path, {("thighs", "t2map_3exp"): ((15,), (18, 19))}, catalog=catalog)

    assert check.problem is SeriesProblem.AMBIGUOUS


def test_a_current_exam_never_computed_has_no_series_from_its_runs(tmp_path):
    assert current_series_from_runs(EXAM, MemoryQCReviewStore(), FileJobStore(tmp_path / "jobs")) == {}


def test_before_the_run_the_series_come_from_the_sections():
    """Door 1: nothing computed yet for the current exam; its series are those typed in the sections."""
    current = {("legs", "dixon3pt"): BlockSeries((31, 32))}
    assert check_prior_exam(EXAM, current, PRIOR, CATALOG, MemoryQCReviewStore()) == [
        BlockCheck("legs", "dixon3pt", BlockState.NOT_COMPUTED, proposed=BlockSeries((34, 35)))]


# --- what the Run computes, what the report shows

def _choice(prior_series):
    from datetime import datetime
    from runner.domain.prior_exam import PriorExamChoice
    return PriorExamChoice(EXAM, PRIOR, "2025-06-12", prior_series, "tech", datetime(2026, 12, 10))


def test_the_run_computes_only_the_prior_blocks_still_without_results():
    from runner.application.prior_exam_checking import blocks_to_compute
    choice = _choice({("thighs", "dixon3pt"): BlockSeries((21, 22)), ("legs", "dixon3pt"): BlockSeries((34, 35))})
    qcs = MemoryQCReviewStore(report_runs={(PRIOR, "thighs", "dixon3pt"): "computed-since"})

    assert blocks_to_compute(choice, qcs) == [("legs", "dixon3pt", BlockSeries((34, 35)))]


def test_the_report_shows_the_exam_and_its_chosen_prior_exam(tmp_path):
    from adapters.storage.file_prior_exam_store import FilePriorExamStore
    from runner.application.prior_exam_checking import report_exam_ids
    store = FilePriorExamStore(tmp_path)
    assert report_exam_ids(EXAM, store) == [EXAM]
    store.save(_choice({}))
    assert report_exam_ids(EXAM, store) == [EXAM, PRIOR]


def test_a_number_used_by_several_studies_is_never_proposed():
    """The prior exam reuses number 21 in another study: 21 cannot be told apart, so the Dixon is not found."""
    catalog = FakeCatalog({EXAM: CATALOG.series_by_exam[EXAM], PRIOR: dict(CATALOG.series_by_exam[PRIOR])})
    catalog.show_series_extra = [SeriesSummary("DIXON_FOREARM", "21")]
    original = catalog.show_series
    catalog.show_series = lambda exam_id: original(exam_id) + (catalog.show_series_extra if exam_id == PRIOR else [])

    [check] = check_prior_exam(EXAM, {("thighs", "dixon3pt"): BlockSeries((18, 19))}, PRIOR, catalog, MemoryQCReviewStore())

    assert (check.proposed, check.problem) == (None, SeriesProblem.MISSING)
