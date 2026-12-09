import pytest

from adapters.storage.file_job_store import FileJobStore


@pytest.fixture(autouse=True)
def _no_real_doctor_notes(tmp_path, monkeypatch):
    """A note store created without a folder (generator, GUI, CLI) uses tmp_path, never workdirs/doctor_notes."""
    monkeypatch.setattr("adapters.storage.file_doctor_note_store.NOTES_DIR", tmp_path / "doctor_notes")


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    """Redirect workdirs, results and the default job folder to tmp_path; returns the results dir."""
    results_dir = tmp_path / "results"
    monkeypatch.setattr("runner.application.job_runner.WORKDIR_ROOT", tmp_path / "workdirs")
    monkeypatch.setattr("runner.application.job_runner.RESULT_DIR", results_dir)
    monkeypatch.setattr("runner.application.pipeline.RESULT_DIR", results_dir)
    monkeypatch.setattr("adapters.storage.file_job_store.JOBS_DIR", tmp_path / "jobs")   # stores created by the CLI or GUI
    return results_dir


@pytest.fixture
def job_store(tmp_path):
    """The runs kept in tmp_path/jobs (the real file store, in a temporary folder)."""
    return FileJobStore(tmp_path / "jobs")
