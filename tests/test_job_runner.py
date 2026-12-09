"""run_job: drives one job through a method and records its state."""

import json
import logging
from pathlib import Path

import pytest

from runner import methods_registry
from runner.domain.job import Job, JobState
from runner.application.job_runner import run_job
from runner.domain.method import Method, QCCheckpoint, Result
from image_helpers import IMAGES, fake_image_source_for

SOURCES = fake_image_source_for()


class RecordingMethod(Method):
    """Configurable fake: `behaviour` is "ok", "checkpoint" or "crash"."""
    name = "recording"
    version = "0"
    comparability_criteria = []
    CHECKPOINTS = ("stage1",)
    behaviour = "ok"
    calls = []

    def _result(self, workdir):
        output = Path(workdir) / "recording_result.json"
        output.write_text('{"metadata": {}}', encoding="utf-8")
        return Result(results=output, auto_valid=True, provenance={"name": self.name})

    def run(self, ctx):
        RecordingMethod.calls.append(("run", {"qc": ctx.qc, "decision": ctx.decision, "images": ctx.images}))
        if self.behaviour == "checkpoint":
            raise QCCheckpoint("stage1")
        if self.behaviour == "crash":
            raise RuntimeError("unusable data")
        return self._result(ctx.workdir)

    def handle_checkpoint(self, *, name, workdir, segment, exam_id, qc, qc_dir=None,
                          decision=None, debug=False, multicenter=False, seg_series=None):
        RecordingMethod.calls.append(("handle_checkpoint", {"name": name, "qc": qc, "decision": decision}))
        return self._result(workdir)


@pytest.fixture(autouse=True)
def _fresh_method(monkeypatch):
    monkeypatch.setattr(RecordingMethod, "behaviour", "ok")
    monkeypatch.setattr(RecordingMethod, "calls", [])
    methods_registry.register(RecordingMethod)


def _job(**overrides):
    kwargs = dict(exam_id="EXAM001", source_dir="src", segment="legs",
                  method_name="recording", series=[17, 18])
    kwargs.update(overrides)
    return Job(**kwargs)


def test_success_copies_result_and_marks_ready(isolated_store, job_store, tmp_path):
    job = run_job(_job(), tmp_path / "out", SOURCES, job_store)

    assert job.state is JobState.RESULTS_READY
    assert (isolated_store / "recording_result.json").exists()
    assert job_store.load(job.job_id).state is JobState.RESULTS_READY


def test_result_in_the_pool_says_which_run_produced_it(isolated_store, job_store, tmp_path):
    """A rerun overwrites the result file: the job_id inside it tells the report which run it shows."""
    first = run_job(_job(), tmp_path / "out", SOURCES, job_store)
    second = run_job(_job(), tmp_path / "out", SOURCES, job_store)

    current = json.loads((isolated_store / "recording_result.json").read_text(encoding="utf-8"))
    assert first.job_id != second.job_id
    assert current["metadata"]["job_id"] == second.job_id
    for job in (first, second):   # each run folder keeps its own results, with its job_id
        kept = json.loads((job.workdir / "recording_result.json").read_text(encoding="utf-8"))
        assert kept["metadata"]["job_id"] == job.job_id


def test_qc_checkpoint_suspends_and_records_stage(isolated_store, job_store, tmp_path):
    RecordingMethod.behaviour = "checkpoint"
    job = run_job(_job(qc="checkpoint"), tmp_path / "out", SOURCES, job_store)

    assert job.state is JobState.SUSPENDED
    assert job.checkpoint == "stage1"
    assert job_store.load(job.job_id).checkpoint == "stage1"
    assert not isolated_store.exists()


def test_method_failure_marks_failed_and_produces_nothing(isolated_store, job_store, tmp_path):
    RecordingMethod.behaviour = "crash"
    job = _job()
    with pytest.raises(RuntimeError):
        run_job(job, tmp_path / "out", SOURCES, job_store)

    assert job_store.load(job.job_id).state is JobState.FAILED
    assert not isolated_store.exists()


def test_job_with_checkpoint_resumes_instead_of_rerunning(isolated_store, job_store, tmp_path):
    run_job(_job(checkpoint="stage1"), tmp_path / "out", SOURCES, job_store)

    assert [c[0] for c in RecordingMethod.calls] == ["handle_checkpoint"]
    assert RecordingMethod.calls[0][1]["name"] == "stage1"


def test_default_qc_dir_is_created_under_output_dir(isolated_store, job_store, tmp_path):
    job = run_job(_job(), tmp_path / "out", SOURCES, job_store)

    assert Path(job.qc_dir) == tmp_path / "out" / job.job_id
    assert Path(job.qc_dir).is_dir()


def test_given_qc_dir_is_kept(isolated_store, job_store, tmp_path):
    job = run_job(_job(qc_dir=tmp_path / "my_qc"), tmp_path / "out", SOURCES, job_store)

    assert Path(job.qc_dir) == tmp_path / "my_qc"


def test_run_log_written_in_workdir(isolated_store, job_store, tmp_path):
    job = run_job(_job(), tmp_path / "out", SOURCES, job_store)

    assert (job.workdir / "run.log").exists()


@pytest.mark.parametrize("behaviour", ["ok", "checkpoint", "crash"])
def test_log_handler_removed_whatever_the_outcome(isolated_store, job_store, tmp_path, behaviour):
    """No leaked file handler: the next job must not log into this job's run.log."""
    RecordingMethod.behaviour = behaviour
    before = list(logging.getLogger().handlers)
    try:
        run_job(_job(), tmp_path / "out", SOURCES, job_store)
    except RuntimeError:
        pass
    assert logging.getLogger().handlers == before


def test_the_method_gets_the_images_of_its_series_and_segmentation_series(isolated_store, job_store, tmp_path):
    asked = []
    run_job(_job(seg_series=[31, 32]), tmp_path / "out", fake_image_source_for(asked), job_store)

    assert asked == [("src", "EXAM001", [17, 18, 31, 32])]          # the job's source, every series it needs
    assert RecordingMethod.calls[0][1]["images"] is IMAGES            # handed over as they are, no file read


def test_images_from_the_pacs_when_no_source_folder(isolated_store, job_store, tmp_path):
    asked = []
    run_job(_job(source_dir=None), tmp_path / "out", fake_image_source_for(asked), job_store)

    assert asked[0][0] is None                                        # image_source_for(None): the PACS
