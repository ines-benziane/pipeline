"""Series of a section picked in the PACS list (gui/series_picker.py) and checked as soon as typed (gui/sections.py).
Fake catalog: one exam with two studies that both use number 13, only one of them is the T2."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import sections as sec  # noqa: E402
import series_picker as sp  # noqa: E402

from runner.ports.exam_catalog import SeriesSummary  # noqa: E402

EXAM = "CL0TEST"
SERIES = [SeriesSummary("T2mapping CUISSES", "13", "1.2.t2", "1.2.studyA", "20261203", "103200"),
          SeriesSummary("localizer", "13", "1.2.loc", "1.2.studyB", "20261203", "110500"),
          SeriesSummary("VIBE_3TE_CUISSES", "18", "1.2.s18", "1.2.studyA"),
          SeriesSummary("VIBE_3TE_CUISSES", "19", "1.2.s19", "1.2.studyA")]


class FakeCatalog:
    def __init__(self):
        self.asked = 0

    def show_series(self, exam_id):
        self.asked += 1
        return SERIES


@pytest.fixture(autouse=True)
def _at_once(monkeypatch):
    """The PACS is asked in a thread in real use; here at once, on the test's thread."""
    def at_once(top, work, done):
        try:
            result, error = work(), None
        except Exception as e:
            result, error = None, e
        done(result, error)
    monkeypatch.setattr(sp, "in_background", at_once)
    monkeypatch.setattr(sec, "in_background", at_once)
    monkeypatch.setattr(sp, "_open_windows", {})


@pytest.fixture
def section(tk_root):
    section = sec.SectionForm(tk_root, catalog=FakeCatalog())
    section.exam_id_entry.insert(0, EXAM)
    yield section
    section.wrapper.destroy()


def _type(entry, text):
    entry.delete(0, "end")
    entry.insert(0, text)


# --- the rule

def test_a_number_used_by_two_studies_is_a_problem_until_one_is_chosen():
    assert sp.series_problems(SERIES, [13, 18, 19], {}) == [
        "Série 13 présente dans 2 études de cet examen : choisis la bonne avec le bouton Choisir."]
    assert sp.series_problems(SERIES, [13, 18, 19], {13: "1.2.t2"}) == []


def test_a_number_the_pacs_does_not_have_is_a_problem():
    assert sp.series_problems(SERIES, [18, 81], {}) == ["Série 81 absente de cet examen sur le PACS."]


def test_acquisition_time_tells_the_two_studies_apart():
    assert sp.when(SERIES[0]) == "03/12 à 10h32"


# --- the section, as soon as the series are typed

def test_typing_a_number_used_twice_warns_under_the_section(section):
    _type(section.series_entry, "13")
    section.check_series()

    assert "13 présente dans 2 études" in section.series_line.cget("text")


def test_the_pacs_is_asked_once_per_exam(section):
    _type(section.series_entry, "18,19")
    section.check_series()
    section.check_series()

    assert section.catalog.asked == 1 and section.series_line.cget("text") == ""


def test_series_from_a_source_directory_are_not_checked_against_the_pacs(section):
    _type(section.source_dir_entry, "/some/folder")
    section.source_dir_entry.config(fg="black")
    _type(section.series_entry, "13")
    section.check_series()

    assert section.catalog.asked == 0


# --- the picker

def test_ticking_the_t2_fills_the_field_and_its_uid_goes_to_the_run(section):
    section.pick_series(section.series_entry, "Series")
    picker = sp._open_windows[(id(section), "Series")]
    for summary, var in picker.rows:
        var.set(summary.series_instance_uid == "1.2.t2")
    picker._use()

    assert section.series_entry.get() == "13"
    assert section.to_kwargs()["series_uids"] == {13: "1.2.t2"}
    assert section.series_line.cget("text") == ""


def test_a_number_used_twice_is_never_ticked_at_random(section):
    _type(section.series_entry, "13,18")
    section.pick_series(section.series_entry, "Series")
    picker = sp._open_windows[(id(section), "Series")]
    try:
        ticked = [summary.series_instance_uid for summary, var in picker.rows if var.get()]
        assert ticked == ["1.2.s18"]
    finally:
        picker.top.destroy()


def test_the_same_number_ticked_in_both_studies_is_refused(section, monkeypatch):
    shown = []
    monkeypatch.setattr(sp.messagebox, "showwarning", lambda *a, **kw: shown.append(a))
    section.pick_series(section.series_entry, "Series")
    picker = sp._open_windows[(id(section), "Series")]
    try:
        for summary, var in picker.rows:
            var.set(summary.series_id == "13")
        picker._use()
        assert shown and picker.top.winfo_exists()
    finally:
        picker.top.destroy()


def test_no_exam_id_no_picker(tk_root):
    section = sec.SectionForm(tk_root, catalog=FakeCatalog())
    try:
        section.pick_series(section.series_entry, "Series")
        assert sp._open_windows == {} and "Exam ID" in section.series_line.cget("text")
    finally:
        section.wrapper.destroy()


def test_a_uid_is_forgotten_when_its_number_leaves_the_fields(section):
    section.series_uids = {13: "1.2.t2"}
    _type(section.series_entry, "18,19")

    assert section.to_kwargs()["series_uids"] is None


# --- a new section starts with the previous one's exam and output folder

def test_a_new_section_copies_exam_id_and_output_directory(section, tk_root):
    import mureport
    _type(section.output_dir_entry, "/out")
    new = sec.SectionForm(tk_root, catalog=FakeCatalog())
    try:
        mureport.copy_exam_and_output(section, new)
        assert (new.exam_id(), new.output_dir_entry.get()) == (EXAM, "/out")
    finally:
        new.wrapper.destroy()
