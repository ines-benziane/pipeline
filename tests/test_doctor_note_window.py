"""Doctor's note window (gui/doctor_note_window.py), driven without clicks: text and images are set through the
tabs, then "Enregistrer" is called. Notes are kept in a temporary folder. Skipped where no display is available."""

import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import doctor_note_window as dnw  # noqa: E402

from adapters.storage.file_doctor_note_store import FileDoctorNoteStore  # noqa: E402
from qc_helpers import MemoryQCReviewStore, validated_qc  # noqa: E402
from runner.domain.doctor_note import DoctorNote, NoteImage  # noqa: E402

EXAM = "CL0TEST"
TEXT = "Infiltration asymétrique (G > D).\nÀ corréler."


@pytest.fixture(autouse=True)
def _no_window_left_open(monkeypatch):
    """Each test starts with no window registered as open (one window per exam is kept between calls)."""
    monkeypatch.setattr(dnw, "_open_windows", {})


@pytest.fixture
def root(tk_root):
    """The Tk root shared by every window test of the session (see conftest.py)."""
    return tk_root


@pytest.fixture
def dialogs(monkeypatch):
    shown = []
    for kind in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(dnw.messagebox, kind, lambda title, message, kind=kind, **kw: shown.append((kind, message)))
    return shown


@pytest.fixture
def notes(tmp_path):
    return FileDoctorNoteStore(tmp_path / "notes")


@pytest.fixture
def qcs():
    """Thighs FF: run-1 read by the report, QC validated and accepted. Thighs T2: run-2, never checked. Legs: no result."""
    store = MemoryQCReviewStore(report_runs={(EXAM, "thighs", "dixon3pt"): "run-1", (EXAM, "thighs", "t2map_3exp"): "run-2"})
    store.save(validated_qc(EXAM, "thighs", "dixon3pt", job_id="run-1"))
    return store


def _open(root, notes, qcs):
    return dnw.open_doctor_note_window(root, EXAM, note_store=notes, qc_store=qcs)


def _tab(window, segment, method):
    return next(t for t in window.tabs if (t.segment, t.method) == (segment, method))


def _picture(tmp_path, name, size=(800, 600)):
    path = tmp_path / name
    Image.new("RGB", size, (90, 120, 160)).save(path)
    return str(path)


def test_one_tab_per_block_saying_where_the_note_will_appear(root, notes, qcs, dialogs):
    window = _open(root, notes, qcs)

    assert [t.title for t in window.tabs] == ["Cuisses FF", "Cuisses T2", "Jambes FF", "Jambes T2"]
    assert "sous la section Cuisses FF (run run-1)" in _tab(window, "thighs", "dixon3pt").status_text()
    assert "QC de ce bloc non validé" in _tab(window, "thighs", "t2map_3exp").status_text()
    assert "Pas de résultat pour ce bloc" in _tab(window, "legs", "dixon3pt").status_text()


def test_text_images_and_captions_are_saved_as_entered(root, notes, qcs, dialogs, tmp_path):
    window = _open(root, notes, qcs)
    tab = _tab(window, "thighs", "dixon3pt")
    tab.text.insert("1.0", TEXT)
    tab.add_image(_picture(tmp_path, "a.png"))
    tab.add_image(_picture(tmp_path, "b.jpg", (600, 900)))
    tab.images[0]["caption"].set("Échographie cuisse gauche")

    window._save()

    note = notes.load_note(EXAM, "thighs", "dixon3pt")
    assert note.text == TEXT
    assert [(i.file, i.caption) for i in note.images] == [("1.png", "Échographie cuisse gauche"), ("2.png", "")]
    assert (note.seen_job_id, note.author) == ("run-1", window.author)
    assert notes.load_note(EXAM, "thighs", "t2map_3exp") is None          # untouched tab: nothing saved
    assert dialogs[-1][0] == "showinfo"


def test_a_note_without_text_nor_image_is_refused_and_nothing_is_saved(root, notes, qcs, dialogs):
    notes.save(DoctorNote(EXAM, "thighs", "dixon3pt", "Ancienne note.", (), "run-1", "dr", datetime(2026, 12, 1)))
    window = _open(root, notes, qcs)
    _tab(window, "thighs", "dixon3pt").text.delete("1.0", "end")

    window._save()

    assert dialogs[-1][0] == "showwarning" and "Il faut un texte ou une image." in dialogs[-1][1]
    assert notes.load_note(EXAM, "thighs", "dixon3pt").text == "Ancienne note."


def test_nothing_changed_nothing_saved(root, notes, qcs, dialogs):
    _open(root, notes, qcs)._save()
    assert dialogs[-1] == ("showinfo", "Aucune modification à enregistrer.")


def test_no_more_than_four_images(root, notes, qcs, dialogs, tmp_path):
    tab = _tab(_open(root, notes, qcs), "legs", "t2map_3exp")
    for i in range(4):
        tab.add_image(_picture(tmp_path, f"{i}.png"))
    assert str(tab.add_button.cget("state")) == "disabled"
    tab.remove_image(0)
    assert str(tab.add_button.cget("state")) == "normal"


def test_a_saved_note_is_shown_again_and_a_removed_image_is_deleted(root, notes, qcs, dialogs, tmp_path):
    first = _open(root, notes, qcs)
    tab = _tab(first, "thighs", "dixon3pt")
    tab.text.insert("1.0", "Note.")
    tab.add_image(_picture(tmp_path, "a.png"))
    tab.add_image(_picture(tmp_path, "b.png"))
    first._save()

    second = _open(root, notes, qcs)
    again = _tab(second, "thighs", "dixon3pt")
    assert again.text.get("1.0", "end-1c") == "Note." and [i["file"] for i in again.images] == ["1.png", "2.png"]
    again.remove_image(0)
    second._save()

    note = notes.load_note(EXAM, "thighs", "dixon3pt")
    assert [i.file for i in note.images] == ["2.png"]
    assert not Path(notes.image_path(note, NoteImage("1.png"))).exists()


def test_the_doctor_is_told_when_results_were_recalculated_since_the_note(root, notes, qcs, dialogs):
    notes.save(DoctorNote(EXAM, "thighs", "dixon3pt", "Note.", (), "run-0", "dr", datetime(2026, 12, 1)))
    assert "Résultats recalculés depuis votre note" in _tab(_open(root, notes, qcs), "thighs", "dixon3pt").status_text()


def test_clicking_again_brings_back_the_open_window_instead_of_a_new_one(root, notes, qcs, dialogs):
    first = _open(root, notes, qcs)
    second = _open(root, notes, qcs)

    assert second is first
    first.top.destroy()
    assert _open(root, notes, qcs) is not first          # closed: the next click opens a new one
