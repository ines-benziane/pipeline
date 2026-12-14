"""redo_from_qc: a finished run is computed again with a correction, in a new run; the earlier one is kept."""

from pathlib import Path

import runner.application.redo_from_qc as redo
from adapters.storage.file_job_store import FileJobStore
from runner.domain.job import Job, JobState

EXAM = "CL0TEST"


def _finished(job_store, tmp_path, qc="off"):
    job = Job(exam_id=EXAM, source_dir=None, segment="thighs", method_name="dixon3pt", series=[13, 14],
              state=JobState.RESULTS_READY, job_id=f"{EXAM}-20261210-090000-aaaa", qc=qc,
              qc_dir=tmp_path / "out" / f"{EXAM}-20261210-090000-aaaa", series_uids={13: "1.2.3"})
    job_store.save(job)
    return job


def _capture_run_job(monkeypatch):
    calls = []

    def fake_run_job(job, output_dir, image_source_for, job_store, debug=False, action=None):
        calls.append({"job": job, "output_dir": output_dir, "action": action})
        return job
    monkeypatch.setattr(redo, "run_job", fake_run_job)
    return calls


def test_new_run_with_same_block_and_the_correction(tmp_path, monkeypatch):
    calls = _capture_run_job(monkeypatch)
    job_store = FileJobStore(tmp_path / "jobs")
    done = _finished(job_store, tmp_path)

    redo.redo_from_qc(done.job_id, "swap-right", image_source_for=None, job_store=job_store)

    [call] = calls
    new = call["job"]
    assert new.job_id != done.job_id and new.job_id.startswith(EXAM)
    assert (new.series, new.series_uids, new.segment, new.method_name) == ([13, 14], {13: "1.2.3"}, "thighs", "dixon3pt")
    assert (new.checkpoint, new.workdir, new.qc_dir, new.state) == (None, None, None, JobState.PENDING)
    assert new.qc == "global"                               # QC images for the next QC, no checkpoint pause
    assert call["action"] == "swap-right"
    assert Path(call["output_dir"]) == tmp_path / "out"     # where the earlier run's QC images went


def test_earlier_run_is_left_as_it_was(tmp_path, monkeypatch):
    _capture_run_job(monkeypatch)
    job_store = FileJobStore(tmp_path / "jobs")
    done = _finished(job_store, tmp_path)

    redo.redo_from_qc(done.job_id, "global-swap", image_source_for=None, job_store=job_store)

    kept = job_store.load(done.job_id)
    assert (kept.state, kept.qc, kept.series) == (JobState.RESULTS_READY, "off", [13, 14])


def test_output_dir_given_wins(tmp_path, monkeypatch):
    calls = _capture_run_job(monkeypatch)
    job_store = FileJobStore(tmp_path / "jobs")
    done = _finished(job_store, tmp_path)

    redo.redo_from_qc(done.job_id, "swap-left", image_source_for=None, job_store=job_store, output_dir=tmp_path / "x")

    assert Path(calls[0]["output_dir"]) == tmp_path / "x"
