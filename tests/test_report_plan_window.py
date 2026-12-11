"""Report window (gui/report_plan_window.py), driven without clicks: boxes are unticked through the window's
variables, then "Générer le PDF" is called. QCs in memory, notes / prior exams / choices in tmp."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import doctor_note_window as dnw  # noqa: E402
import report_plan_window as rpw  # noqa: E402

from adapters.storage.file_doctor_note_store import FileDoctorNoteStore  # noqa: E402
from adapters.storage.file_prior_exam_store import FilePriorExamStore  # noqa: E402
from adapters.storage.file_report_choice_store import FileReportChoiceStore  # noqa: E402
from qc_helpers import MemoryQCReviewStore, validated_qc  # noqa: E402
from runner.domain.doctor_note import DoctorNote  # noqa: E402
from runner.domain.report_plan import ReportChoice  # noqa: E402

EXAM = "CL0TEST"
FF_T, FF_L = ("thighs", "dixon3pt"), ("legs", "dixon3pt")


@pytest.fixture(autouse=True)
def _no_window_left_open(monkeypatch):
    monkeypatch.setattr(rpw, "_open_windows", {})
    monkeypatch.setattr(dnw, "_open_windows", {})


@pytest.fixture(autouse=True)
def _reads_at_once(monkeypatch):
    """The results are read in a thread in real use; here at once, on the test's thread."""
    def at_once(top, work, done):
        try:
            result, error = work(), None
        except Exception as e:
            result, error = None, e
        done(result, error)
    monkeypatch.setattr(rpw, "in_background", at_once)


@pytest.fixture
def dialogs(monkeypatch):
    shown = []
    for kind in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(rpw.messagebox, kind, lambda title, message, kind=kind, **kw: shown.append((kind, message)))
        monkeypatch.setattr(dnw.messagebox, kind, lambda title, message, kind=kind, **kw: shown.append((kind, message)))
    return shown


@pytest.fixture
def stores(tmp_path):
    """Thighs FF and legs FF checked; thighs T2 computed, not checked; legs T2 never computed. A note on thighs FF."""
    job = f"{EXAM}-20261211-093000-ab12"
    qc = MemoryQCReviewStore({(EXAM, *FF_T): job, (EXAM, "thighs", "t2map_3exp"): job, (EXAM, *FF_L): job})
    qc.save(validated_qc(EXAM, *FF_T, job_id=job))
    qc.save(validated_qc(EXAM, *FF_L, job_id=job))
    notes = FileDoctorNoteStore(tmp_path / "notes")
    notes.save(DoctorNote(EXAM, *FF_T, "note", (), None, "dr", datetime(2026, 12, 9)))
    return dict(qc_store=qc, note_store=notes, prior_store=FilePriorExamStore(tmp_path / "prior"),
                choice_store=FileReportChoiceStore(tmp_path / "choices"))


def _open(root, stores, generated):
    return rpw.open_report_plan_window(root, EXAM, generated.append, **stores)


def test_blocks_that_cannot_appear_cannot_be_ticked(tk_root, stores):
    window = _open(tk_root, stores, [])
    try:
        states = [str(row.block_box.cget("state")) for row in window.rows]
        assert states == ["normal", "disabled", "normal", "disabled"]
        assert [row.kept.get() for row in window.rows] == [True, False, True, False]
        assert window.rows[0].note_box is not None and window.rows[2].note_box is None
    finally:
        window.top.destroy()


def test_generate_saves_what_was_left_out_then_generates(tk_root, stores):
    generated = []
    window = _open(tk_root, stores, generated)
    window.rows[2].kept.set(False)    # legs FF out
    window.rows[0].note.set(False)    # thighs FF note out

    window._generate()

    choice = stores["choice_store"].load(EXAM)
    assert (choice.left_out_blocks, choice.left_out_notes) == ((FF_L,), (FF_T,))
    assert generated == [EXAM]
    assert not window.top.winfo_exists()


def test_the_saved_choice_is_shown_next_time(tk_root, stores):
    stores["choice_store"].save(ReportChoice(EXAM, left_out_blocks=(FF_L,)))
    window = _open(tk_root, stores, [])
    try:
        assert [row.kept.get() for row in window.rows] == [True, False, False, False]
    finally:
        window.top.destroy()


def test_a_block_left_out_greys_its_note(tk_root, stores):
    window = _open(tk_root, stores, [])
    try:
        window.rows[0].kept.set(False)
        window.rows[0]._kept_changed()
        assert str(window.rows[0].note_box.cget("state")) == "disabled"
    finally:
        window.top.destroy()


def test_at_least_one_block_is_kept(tk_root, stores, dialogs):
    generated = []
    window = _open(tk_root, stores, generated)
    try:
        window.rows[0].kept.set(False)
        window.rows[2].kept.set(False)
        window._generate()
        assert generated == [] and dialogs and stores["choice_store"].load(EXAM) is None
    finally:
        window.top.destroy()


def test_nothing_checked_nothing_to_generate(tk_root, tmp_path):
    stores = dict(qc_store=MemoryQCReviewStore(), note_store=FileDoctorNoteStore(tmp_path / "n"),
                  prior_store=FilePriorExamStore(tmp_path / "p"), choice_store=FileReportChoiceStore(tmp_path / "c"))
    window = _open(tk_root, stores, [])
    try:
        assert str(window.generate_button.cget("state")) == "disabled"
    finally:
        window.top.destroy()


def test_one_window_per_exam(tk_root, stores):
    window = _open(tk_root, stores, [])
    try:
        assert _open(tk_root, stores, []) is window
    finally:
        window.top.destroy()


def test_run_date_from_job_id():
    assert rpw._run_date(f"{EXAM}-20261211-093000-ab12") == "11/12/2026"
    assert rpw._run_date(None) == "?"


def test_a_note_written_from_here_comes_in_ticked_and_the_other_boxes_stay(tk_root, stores, dialogs):
    """Legs T2 has no result, the doctor writes a note on it from the report window; legs FF was unticked before."""
    window = _open(tk_root, stores, [])
    try:
        window.rows[2].kept.set(False)
        window._write_note(("legs", "t2map_3exp"))
        notes = dnw._open_windows[EXAM]
        tab = notes.tabs[3]
        assert notes.notebook.select() == str(tab.frame)      # opened on the block's tab
        tab.text.insert("1.0", "Jambes non acquises.")
        notes._save()

        legs_t2 = window.rows[3]
        assert legs_t2.note_box is not None and legs_t2.note.get()
        assert not window.rows[2].kept.get()                  # the box changed before is kept
        window._generate()
        assert stores["choice_store"].load(EXAM).left_out_notes == ()
    finally:
        for top in (window.top, notes.top):
            if top.winfo_exists():
                top.destroy()


def test_the_window_shows_at_once_while_the_results_are_read(tk_root, stores, monkeypatch):
    monkeypatch.setattr(rpw, "in_background", lambda top, work, done: None)   # the read never ends
    window = _open(tk_root, stores, [])
    try:
        assert window.reading.label.cget("text").startswith("Lecture")
        assert window.reading.bar.winfo_manager() == "pack"     # the bar is shown
        assert str(window.generate_button.cget("state")) == "disabled"
    finally:
        window.top.destroy()
