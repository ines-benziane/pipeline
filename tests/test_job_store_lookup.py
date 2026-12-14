"""FileJobStore.load_exam_jobs: the runs of one exam, used by the QC window. Run files in a temporary folder."""

from adapters.storage.file_job_store import FileJobStore
from runner.domain.job import Job, JobState


def make_job(job_id, segment="thighs", method="dixon3pt", state=JobState.RESULTS_READY):
    exam_id = job_id.split("-")[0]
    return Job(exam_id=exam_id, source_dir="src", segment=segment, method_name=method, series=[1],
               state=state, job_id=job_id)


def test_exam_never_run_has_no_job(tmp_path):
    assert FileJobStore(tmp_path).load_exam_jobs("EX") == []


def test_load_exam_jobs_keeps_only_this_exam(tmp_path):
    store = FileJobStore(tmp_path)
    for job_id in ("EX-20261101-100000-aaaa", "EX-20261102-100000-bbbb", "EY-20261101-100000-cccc",
                   "EX2-20261101-100000-dddd"):
        store.save(make_job(job_id))
    assert [job.job_id for job in store.load_exam_jobs("EX")] == [
        "EX-20261101-100000-aaaa", "EX-20261102-100000-bbbb"]


def test_the_series_chosen_in_the_list_come_back_with_their_numbers(tmp_path):
    """JSON keys are text: the numbers of series_uids must come back as numbers, as in job.series."""
    from adapters.storage.file_job_store import FileJobStore
    from runner.domain.job import Job
    store = FileJobStore(tmp_path)
    job = Job(exam_id="CL0TEST", source_dir=None, segment="thighs", method_name="t2map_3exp", series=[13],
              series_uids={13: "1.2.t2"})
    store.save(job)

    assert store.load(job.job_id).series_uids == {13: "1.2.t2"}
