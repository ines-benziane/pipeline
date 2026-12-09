"""resume_pipeline: continue a job suspended for QC, with the user's decision."""

from pathlib import Path

import pytest

from runner import methods_registry
from runner.domain.errors import JobNotFoundError
from runner.domain.job import Job, JobState
from runner.application.resume import resume_pipeline
from tests.test_job_runner import RecordingMethod
from image_helpers import fake_image_source_for

SOURCES = fake_image_source_for()


@pytest.fixture(autouse=True)
def _fresh_method(monkeypatch):
    monkeypatch.setattr(RecordingMethod, "behaviour", "ok")
    monkeypatch.setattr(RecordingMethod, "calls", [])
    methods_registry.register(RecordingMethod)


@pytest.fixture
def suspended_job(isolated_store, job_store, tmp_path):
    job = Job(exam_id="EXAM001", source_dir="src", segment="legs", method_name="recording",
              series=[17, 18], state=JobState.SUSPENDED, qc="checkpoint", checkpoint="stage1",
              qc_dir=tmp_path / "qc")
    job_store.save(job)
    return job


def test_resume_continues_from_recorded_checkpoint(suspended_job, job_store, tmp_path):
    job = resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False)

    assert [c[0] for c in RecordingMethod.calls] == ["handle_checkpoint"]
    assert RecordingMethod.calls[0][1]["name"] == "stage1"
    assert job.state is JobState.RESULTS_READY


def test_resume_keeps_the_same_job_id(suspended_job, job_store, tmp_path):
    job = resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False)

    assert job.job_id == suspended_job.job_id


def test_resume_passes_user_decision(suspended_job, job_store, tmp_path):
    resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False,
                    tag="swap", comment="ok after check")

    decision = RecordingMethod.calls[0][1]["decision"]
    assert (decision.decision_status, decision.tag, decision.comment) == ("yes", "swap", "ok after check")


@pytest.mark.parametrize("qc, expected", [(True, "checkpoint"), (False, "off")])
def test_resume_qc_flag(suspended_job, job_store, tmp_path, qc, expected):
    resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=qc)

    assert RecordingMethod.calls[0][1]["qc"] == expected


def test_resume_with_action_reruns_from_scratch(suspended_job, job_store, tmp_path):
    job = resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False, action="global-swap")

    assert [c[0] for c in RecordingMethod.calls] == ["run"]
    assert job.checkpoint is None


def test_resume_with_action_is_a_new_run_and_keeps_the_earlier_one(suspended_job, job_store, tmp_path):
    """A correction gives new results: they get their own job_id and folders, so a QC of the earlier run
    can't cover them and the earlier run stays as it was."""
    job = resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False, action="global-swap")

    assert job.job_id != suspended_job.job_id
    assert Path(job.qc_dir) != tmp_path / "qc"
    earlier = job_store.load(suspended_job.job_id)
    assert (earlier.state, earlier.checkpoint) == (JobState.SUSPENDED, "stage1")


def test_resume_keeps_the_original_qc_dir(suspended_job, job_store, tmp_path):
    """QC artifacts of the first run and of the resume must land in the same bundle."""
    job = resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=True)

    assert Path(job.qc_dir) == tmp_path / "qc"


@pytest.mark.xfail(strict=True, reason="QC decision moves to a dedicated `qc` command (QC redesign, phase 2)")
def test_qc_refused_produces_no_result(suspended_job, job_store, tmp_path, isolated_store):
    """FONC-004: an exam refused at QC ("no") must not produce a result file."""
    resume_pipeline(suspended_job.job_id, tmp_path / "out", "no", image_source_for=SOURCES, job_store=job_store, qc=False)

    assert not isolated_store.exists() or not any(isolated_store.iterdir())


def test_resume_unknown_job_raises(isolated_store, job_store, tmp_path):
    with pytest.raises(JobNotFoundError):
        resume_pipeline("no-such-job", tmp_path / "out", "yes", image_source_for=SOURCES, job_store=job_store, qc=False)


def test_a_correction_asks_for_the_images_again(suspended_job, job_store, tmp_path):
    asked = []
    resume_pipeline(suspended_job.job_id, tmp_path / "out", "yes", image_source_for=fake_image_source_for(asked), job_store=job_store,
                    qc=False, action="global-swap")

    assert [exam for _, exam, _ in asked] == ["EXAM001"]   # nothing kept from the first run: images fetched anew
