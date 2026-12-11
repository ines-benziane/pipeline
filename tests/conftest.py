import tkinter as tk

import pytest

from adapters.storage.file_job_store import FileJobStore


@pytest.fixture(autouse=True)
def _no_real_doctor_notes(tmp_path, monkeypatch):
    """A note store created without a folder (generator, GUI, CLI) uses tmp_path, never workdirs/doctor_notes."""
    monkeypatch.setattr("adapters.storage.file_doctor_note_store.NOTES_DIR", tmp_path / "doctor_notes")
    monkeypatch.setattr("adapters.storage.file_prior_exam_store.PRIOR_EXAMS_DIR", tmp_path / "prior_exams")
    monkeypatch.setattr("adapters.storage.file_report_choice_store.REPORT_CHOICES_DIR", tmp_path / "report_choices")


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


@pytest.fixture(scope="session")
def tk_root():
    """One Tk root for every window test: creating several Tk() in one process randomly fails on Windows
    (the later window tests were then skipped as 'no display'). Skipped where there is no display (plain SSH)."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    yield root
    root.destroy()
