"""Search window (gui/exam_search_window.py): find an exam by the start of its ID, or by name + birth date.
Driven without clicks, with a fake catalog. Skipped where no display is available."""

import sys
from pathlib import Path

import pytest

from runner.ports.exam_catalog import ExamSummary

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import exam_search_window as esw  # noqa: E402


def _at_once(top, work, done):
    """in_background without the thread."""
    try:
        result, error = work(), None
    except Exception as e:
        result, error = None, e
    done(result, error)


@pytest.fixture(autouse=True)
def _searches_at_once(monkeypatch):
    monkeypatch.setattr(esw, "in_background", _at_once)
    monkeypatch.setattr(esw, "_open_windows", {})


class FakeCatalog:
    def __init__(self, exams=(), error=None):
        self.exams, self.error, self.asked = list(exams), error, []

    def find_exams(self, **criteria):
        self.asked.append(criteria)
        if self.error:
            raise self.error
        return self.exams


EXAMS = [ExamSummary("CL2WH260618", "DOE JANE", "2026-06-18", "IRM", "1980-01-01"),
         ExamSummary("CL2WH250312", "DOE JANE", "2025-03-12", "IRM", "1980-01-01")]


@pytest.fixture
def opened(tk_root):
    chosen = []

    def open_with(catalog):
        window = esw.open_exam_search(tk_root, "field", catalog, chosen.append)
        return window, chosen
    return open_with


def _type(window, name="", birth="", start="", exam_date=""):
    for entry, text in ((window.name_entry, name), (window.birth_entry, birth), (window.id_entry, start),
                        (window.date_entry, exam_date)):
        entry.insert(0, text)


@pytest.mark.parametrize("text, iso", [("12/03/1985", "1985-03-12"), ("12-03-1985", "1985-03-12"),
                                       ("12.03.1985", "1985-03-12"), ("", None)])
def test_dates_are_read_as_the_french_write_them(text, iso):
    assert esw.parse_date(text) == iso


@pytest.mark.parametrize("text", ["31/02/2020", "1985-03-12x", "12/03/85", "abc"])
def test_a_date_that_does_not_exist_is_refused(text):
    with pytest.raises(ValueError):
        esw.parse_date(text)


def test_name_and_exam_date_are_searched_and_the_exams_listed(opened):
    catalog = FakeCatalog(EXAMS)
    window, _ = opened(catalog)
    _type(window, name="doe jane", exam_date="18/06/2026")

    window.search()

    assert catalog.asked == [dict(patient_name="doe jane", birth_date=None, exam_date="2026-06-18")]
    assert window.table.get_children() == ("CL2WH260618", "CL2WH250312")
    assert window.table.item("CL2WH260618")["values"][3] == "01/01/1980"


def test_the_start_of_the_exam_id_is_enough(opened):
    catalog = FakeCatalog(EXAMS)
    window, _ = opened(catalog)
    _type(window, start="CL2WH", exam_date="18/06/2026")

    window.search()

    assert catalog.asked == [dict(exam_id_start="CL2WH", birth_date=None, exam_date="2026-06-18")]


@pytest.mark.parametrize("typed, said", [
    (dict(name="doe"), "Remplir le nom et la date de l'examen"),
    (dict(name="doe", birth="01/01/1980"), "Remplir le nom et la date de l'examen"),
    (dict(exam_date="18/06/2026"), "Remplir le nom et la date de l'examen"),
    (dict(start="CL2"), "au moins 5 caractères"),
    (dict(name="doe", exam_date="2026"), "Date de l'examen"),
])
def test_an_incomplete_search_is_not_sent_and_says_why(opened, typed, said):
    catalog = FakeCatalog(EXAMS)
    window, _ = opened(catalog)
    _type(window, **typed)

    window.search()

    assert catalog.asked == []
    assert said in window.message.cget("text")


def test_the_line_used_fills_the_field_and_closes_the_window(opened):
    window, chosen = opened(FakeCatalog(EXAMS))
    _type(window, start="CL2WH")
    window.search()
    window.table.selection_set("CL2WH250312")

    window._use()

    assert chosen == ["CL2WH250312"]
    assert not window.top.winfo_exists()


def test_a_single_exam_found_is_selected_at_once(opened):
    window, _ = opened(FakeCatalog(EXAMS[:1]))
    _type(window, start="CL2WH")

    window.search()

    assert window.table.selection() == ("CL2WH260618",)


def test_nothing_found_says_so(opened):
    window, _ = opened(FakeCatalog([]))
    _type(window, start="CL2WH")

    window.search()

    assert "Aucun examen trouvé" in window.message.cget("text")


def test_an_error_never_shows_what_was_typed(opened):
    window, _ = opened(FakeCatalog(error=RuntimeError("DOE^JANE not reachable")))
    _type(window, name="doe", exam_date="18/06/2026")

    window.search()

    assert "DOE" not in window.message.cget("text").upper()
    assert "RuntimeError" in window.message.cget("text")


def test_a_second_click_brings_the_same_window_back(opened):
    catalog = FakeCatalog(EXAMS)
    first, _ = opened(catalog)
    second, _ = opened(catalog)

    assert first is second
