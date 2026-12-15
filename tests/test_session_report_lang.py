"""The report is in the language chosen in MuReport (French by default)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import session as ses  # noqa: E402


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _numba_threads_back():
    """A test calling _generate_report_sync on the main thread leaves it on one numba thread: put it back."""
    threads = ses.numba.get_num_threads()
    yield
    ses.numba.set_num_threads(threads)


class _Generator:
    langs = []
    numba_threads = []

    def generate(self, exam_ids, data_dir, output_dir, *, lang, **kwargs):
        self.langs.append(lang)
        self.numba_threads.append(ses.numba.get_num_threads())
        return Path(output_dir) / "report.pdf"


def _session(tmp_path, monkeypatch):
    _Generator.langs = []
    monkeypatch.setattr(ses, "MedicalReportGenerator", _Generator)
    monkeypatch.setattr(ses, "report_exam_ids", lambda exam_id, store: [exam_id])
    monkeypatch.setattr(ses.FileReportChoiceStore, "load", lambda self, exam_id: None)
    return ses.ReportSession(on_progress=print, on_section_status=None, on_done=None,
                             on_report_done=lambda error, pdf: None)


def test_report_in_french_by_default(tmp_path, monkeypatch):
    _session(tmp_path, monkeypatch)._generate_report_sync("CL1", tmp_path)
    assert _Generator.langs == ["fr"]


def test_report_in_the_language_chosen(tmp_path, monkeypatch):
    _session(tmp_path, monkeypatch)._generate_report_sync("CL1", tmp_path, "en")
    assert _Generator.langs == ["en"]


def test_report_thread_uses_one_numba_thread_and_leaves_the_others(tmp_path, monkeypatch):
    """The B-spline smoothing of the report on one core (station shared and busy); other threads keep them all."""
    import threading
    _Generator.numba_threads = []
    before = ses.numba.get_num_threads()
    session = _session(tmp_path, monkeypatch)
    worker = threading.Thread(target=session._generate_report_sync, args=("CL1", tmp_path))
    worker.start()
    worker.join()
    assert _Generator.numba_threads == [1]
    assert ses.numba.get_num_threads() == before
