"""Prior exam window (gui/prior_exam_window.py), driven without clicks: a prior exam is selected through the
window's variable, series are typed in its rows, then "Enregistrer le choix" is called. Fake PACS, stores in tmp."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import prior_exam_window as pew  # noqa: E402

from adapters.storage.file_prior_exam_store import FilePriorExamStore  # noqa: E402
from qc_helpers import MemoryQCReviewStore, validated_qc  # noqa: E402
from runner.domain.prior_exam import BlockSeries, BlockState  # noqa: E402
from runner.ports.exam_catalog import AmbiguousExamError, ExamSummary, SeriesSummary  # noqa: E402

EXAM, PRIOR, OLDER = "CL0TEST", "CL0PRIOR", "CL0OLDER"
DIXON_T, T2_T, DIXON_L = "VIBE_3TE_CUISSES", "T2mapping 2D TRA 17Echos CUISSES", "VIBE_3TE_JAMBES"
CURRENT = {("thighs", "dixon3pt"): BlockSeries((18, 19)), ("thighs", "t2map_3exp"): BlockSeries((15,), (18, 19)),
           ("legs", "dixon3pt"): BlockSeries((31, 32))}


class FakeCatalog:
    def __init__(self, series=None, related=None, error=None):
        self.series = series or {EXAM: {15: T2_T, 18: DIXON_T, 19: DIXON_T, 31: DIXON_L, 32: DIXON_L},
                                 PRIOR: {20: T2_T, 21: DIXON_T, 22: DIXON_T, 23: "VIBE 3TE JAMBES (renamed)"},
                                 OLDER: {}}
        self.related = related if related is not None else [ExamSummary(OLDER, "X", "2024-01-08", "IRM"),
                                                            ExamSummary(PRIOR, "X", "2025-06-12", "IRM MUSCULAIRE")]
        self.error = error

    def find_prior_exams(self, exam_id):
        if self.error:
            raise self.error
        return self.related

    def show_series(self, exam_id):
        return [SeriesSummary(d, str(n)) for n, d in sorted(self.series[exam_id].items())]


@pytest.fixture(autouse=True)
def _no_window_left_open(monkeypatch):
    monkeypatch.setattr(pew, "_open_windows", {})


@pytest.fixture(autouse=True)
def _pacs_answers_at_once(monkeypatch):
    """The PACS searches run in a thread in real use; here they answer at once, on the test's thread."""
    def at_once(top, work, done):
        try:
            result, error = work(), None
        except Exception as e:
            result, error = None, e
        done(result, error)
    monkeypatch.setattr(pew, "in_background", at_once)


@pytest.fixture
def dialogs(monkeypatch):
    class Shown(list):
        answer = True
    shown = Shown()
    for kind in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(pew.messagebox, kind, lambda title, message, kind=kind, **kw: shown.append((kind, message)))
    monkeypatch.setattr(pew.messagebox, "askyesno",
                        lambda title, message, **kw: shown.append(("askyesno", message)) or shown.answer)
    return shown


@pytest.fixture
def root(tk_root):
    return tk_root


def _open(root, tmp_path, catalog=None, qcs=None, current=CURRENT, on_compute=None):
    return pew.open_prior_exam_window(root, EXAM, current, catalog=catalog or FakeCatalog(),
                                      qc_store=qcs or MemoryQCReviewStore(), prior_store=FilePriorExamStore(tmp_path),
                                      on_compute=on_compute)


def _select(window, prior_id):
    window.choice.set(prior_id)
    window._show_blocks()


def _row(window, segment, method):
    return next(r for r in window.rows if (r.check.segment, r.check.method) == (segment, method))


def test_the_prior_exams_of_the_patient_are_listed_and_none_is_chosen_yet(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    assert [e.exam_id for e in window.related] == [OLDER, PRIOR] and window.choice.get() == ""


def test_selecting_an_exam_shows_each_block_with_its_proposed_series(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    _select(window, PRIOR)

    assert (_row(window, "thighs", "dixon3pt").series.get(), _row(window, "thighs", "dixon3pt").seg_series.get()) == ("21,22", "")
    assert (_row(window, "thighs", "t2map_3exp").series.get(), _row(window, "thighs", "t2map_3exp").seg_series.get()) == ("20", "21,22")
    legs = _row(window, "legs", "dixon3pt")
    assert legs.series.get() == "" and legs.check.problem is not None          # renamed protocol: to type
    assert "23  VIBE 3TE JAMBES (renamed)" in window.prior_list.cget("text")   # the prior series, as help


def test_saving_keeps_the_confirmed_and_typed_series(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    _select(window, PRIOR)
    _row(window, "legs", "dixon3pt").series.set("23")          # typed by the technician

    window._save()

    choice = FilePriorExamStore(tmp_path).load(EXAM)
    assert (choice.prior_id, choice.prior_date) == (PRIOR, "2025-06-12")
    assert choice.prior_series == {("thighs", "dixon3pt"): BlockSeries((21, 22)),
                                   ("thighs", "t2map_3exp"): BlockSeries((20,), (21, 22)),
                                   ("legs", "dixon3pt"): BlockSeries((23,))}
    assert dialogs[-1][0] == "showinfo" and "prochain Run" in dialogs[-1][1]


def test_a_block_left_without_series_is_not_computed_and_the_user_is_told(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    _select(window, PRIOR)
    window._save()

    assert ("legs", "dixon3pt") not in FilePriorExamStore(tmp_path).load(EXAM).prior_series
    assert "Jambes FF" in dialogs[-1][1]


def test_malformed_series_are_refused(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    _select(window, PRIOR)
    _row(window, "legs", "dixon3pt").series.set("23,a")
    window._save()

    assert dialogs[-1][0] == "showwarning" and FilePriorExamStore(tmp_path).load(EXAM) is None


def test_a_prior_block_already_computed_offers_no_series(root, tmp_path, dialogs):
    qcs = MemoryQCReviewStore(report_runs={(PRIOR, "thighs", "dixon3pt"): "prior-run"})
    qcs.save(validated_qc(PRIOR, "thighs", "dixon3pt", job_id="prior-run"))
    window = _open(root, tmp_path, qcs=qcs)
    _select(window, PRIOR)

    assert _row(window, "thighs", "dixon3pt").check.state is BlockState.READY
    window._save()
    assert ("thighs", "dixon3pt") not in FilePriorExamStore(tmp_path).load(EXAM).prior_series


def test_at_report_time_computing_is_offered_after_saving(root, tmp_path, dialogs):
    asked = []
    window = _open(root, tmp_path, on_compute=asked.append)
    _select(window, PRIOR)
    window._save()

    assert dialogs[-1][0] == "askyesno" and asked == [EXAM]


def test_the_choice_is_shown_again_when_the_window_is_reopened(root, tmp_path, dialogs):
    first = _open(root, tmp_path)
    _select(first, PRIOR)
    _row(first, "legs", "dixon3pt").series.set("23")
    first._save()

    second = _open(root, tmp_path)
    assert second.choice.get() == PRIOR and _row(second, "legs", "dixon3pt").series.get() == "23"


def test_no_prior_exam_on_the_pacs(root, tmp_path, dialogs):
    window = _open(root, tmp_path, catalog=FakeCatalog(related=[]))
    assert dialogs[-1][0] == "showinfo" and not window.top.winfo_exists()      # said, then closed


def test_pacs_cannot_tell(root, tmp_path, dialogs):
    window = _open(root, tmp_path, catalog=FakeCatalog(error=AmbiguousExamError("no name on the PACS")))
    assert dialogs[-1][0] == "showerror" and not window.top.winfo_exists()


def test_the_window_opens_before_the_pacs_answers(root, tmp_path, dialogs, monkeypatch):
    """The PACS search is left pending: the window is already there and says it is searching."""
    monkeypatch.setattr(pew, "in_background", lambda top, work, done: None)
    window = _open(root, tmp_path)
    assert window.top.winfo_exists() and "Recherche des examens antérieurs" in window.searching.label.cget("text")


def test_the_current_exam_series_are_asked_once_per_window(root, tmp_path, dialogs):
    catalog = FakeCatalog()
    asked = []
    original = catalog.show_series
    catalog.show_series = lambda exam_id: asked.append(exam_id) or original(exam_id)
    window = _open(root, tmp_path, catalog=catalog)
    _select(window, OLDER)
    _select(window, PRIOR)
    assert asked.count(EXAM) == 1


def test_nothing_to_compare_before_the_run_points_to_the_sections_and_the_other_button(root, tmp_path, dialogs):
    assert _open(root, tmp_path, current={}) is None
    assert dialogs[-1] == ("showinfo", pew.NO_BLOCK_BEFORE_RUN)


def test_nothing_to_compare_at_report_time_asks_to_run_first(root, tmp_path, dialogs):
    assert _open(root, tmp_path, current={}, on_compute=lambda exam_id: None) is None
    assert dialogs[-1] == ("showinfo", pew.NO_BLOCK_AFTER_RUN)


def test_the_main_window_is_told_once_the_choice_is_saved(root, tmp_path, dialogs):
    saved = []
    window = pew.open_prior_exam_window(root, EXAM, CURRENT, catalog=FakeCatalog(), qc_store=MemoryQCReviewStore(),
                                        prior_store=FilePriorExamStore(tmp_path), on_saved=saved.append)
    _select(window, PRIOR)
    window._save()
    assert [c.prior_id for c in saved] == [PRIOR]


def test_a_number_used_by_several_studies_is_marked_in_the_list(root, tmp_path, dialogs):
    catalog = FakeCatalog()
    original = catalog.show_series
    catalog.show_series = lambda exam_id: original(exam_id) + ([SeriesSummary("FastView", "23")] if exam_id == PRIOR else [])
    window = _open(root, tmp_path, catalog=catalog)
    _select(window, PRIOR)
    assert "23  FastView   (plusieurs études, inutilisable)" in window.prior_list.cget("text")


def test_the_cursor_goes_to_the_first_series_box_left_empty(root, tmp_path, dialogs):
    window = _open(root, tmp_path)
    _select(window, PRIOR)
    assert window._first_empty_entry() is _row(window, "legs", "dixon3pt").series_entry
