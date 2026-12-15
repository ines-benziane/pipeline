"""QC review window (gui/qc_review_window.py), driven without clicks: entries are set through the window's
variables, then "Valider" is called. Runs (jobs and results) are written in temporary folders, where the store keeps the QCs.
Skipped where no display is available (e.g. over plain SSH on the station)."""

import json
import sys
from datetime import datetime
from pathlib import Path
import tkinter as tk

import pytest

from adapters.storage.file_qc_review_store import FileQCReviewStore
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import qc_review_window as qrw  # noqa: E402
from adapters.storage.file_job_store import FileJobStore
from runner.domain.job import Job, JobState
from runner.domain.qc_review import Grade, MapDecision, MuscleError, ReviewStatus, SegmentationDecision, Side

EXAM = "EXQC"


@pytest.fixture(autouse=True)
def _no_window_left_open(monkeypatch):
    """Each test starts with no window registered as open (one window per exam is kept between calls)."""
    monkeypatch.setattr(qrw, "_open_windows", {})
    monkeypatch.setattr(qrw, "_loading", set())


def _at_once(top, work, done):
    """in_background without the thread: reads and saves are done before the call returns."""
    try:
        result, error = work(), None
    except Exception as e:
        result, error = None, e
    done(result, error)


@pytest.fixture(autouse=True)
def _reads_and_saves_at_once(monkeypatch):
    monkeypatch.setattr(qrw, "in_background", _at_once)


@pytest.fixture
def root(tk_root):
    """The Tk root shared by every window test of the session (see conftest.py)."""
    return tk_root


@pytest.fixture
def dialogs(monkeypatch):
    """Record the message boxes instead of showing them; a yes/no question gets `shown.answer`."""
    class Shown(list):
        answer = True
    shown = Shown()
    for kind in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(qrw.messagebox, kind, lambda title, message, kind=kind, **kw: shown.append((kind, message)))
    monkeypatch.setattr(qrw.messagebox, "askyesno",
                        lambda title, message, **kw: shown.append(("askyesno", message)) or shown.answer)
    return shown


@pytest.fixture
def runs(tmp_path):
    """Thighs FF and T2 have a finished run (job + results in its folder + copy for the report).
    Legs FF only has an old run, finished before runs stamped their job_id: the report doesn't read it."""
    job_store = FileJobStore(tmp_path / "jobs")
    job_store.save(Job(exam_id=EXAM, source_dir="src", segment="legs", method_name="dixon3pt", series=[1],
                       state=JobState.RESULTS_READY, job_id=f"{EXAM}-20261110-090000-cccc"))
    (tmp_path / "results").mkdir(parents=True)
    (tmp_path / "results" / f"{EXAM}_2026-11-10_legs_dixon3pt_1.0_1.0.json").write_text(
        json.dumps({"muscles": [], "metadata": {"exam_id": EXAM}}), encoding="utf-8")
    for job_id, method in [(f"{EXAM}-20261126-090000-aaaa", "dixon3pt"), (f"{EXAM}-20261126-090100-bbbb", "t2map_3exp")]:
        job_store.save(Job(exam_id=EXAM, source_dir="src", segment="thighs", method_name=method, series=[1],
                           state=JobState.RESULTS_READY, job_id=job_id))
        name = f"{EXAM}_2026-11-26_thighs_{method}_1.0_1.0.json"
        text = json.dumps({"muscles": [], "metadata": {"exam_id": EXAM, "job_id": job_id}})
        for folder in (tmp_path / "workdirs" / job_id, tmp_path / "results"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")


def _store(tmp_path):
    return FileQCReviewStore(result_dir=tmp_path / "results", working_dir=tmp_path / "workdirs")


def _open(root, tmp_path, exam_id=EXAM, store=None, **kwargs):
    store = store if store is not None else _store(tmp_path)
    return qrw.open_qc_review(root, exam_id, store=store, job_store=FileJobStore(tmp_path / "jobs"), **kwargs)


@pytest.fixture
def window(root, runs, tmp_path, dialogs):
    return _open(root, tmp_path)


def _block(window, segment, method):
    return next(b for b in window.blocks if (b.segment, b.method) == (segment, method))


def _fill(block, map_decision=MapDecision.COMPLETE, seg_decision=SegmentationDecision.ACCEPTED, small=3):
    block.map_decision.set(map_decision.value)
    block.seg_decision.set(seg_decision.value)
    block.counts["small"].set(str(small))


def test_each_block_is_wired_to_its_current_run(window):
    assert _block(window, "thighs", "dixon3pt").job.job_id == f"{EXAM}-20261126-090000-aaaa"
    assert _block(window, "thighs", "t2map_3exp").job.job_id == f"{EXAM}-20261126-090100-bbbb"


def test_only_the_runs_the_report_reads_are_shown(window):   # legs FF: old run, results without job_id
    assert [(b.segment, b.method) for b in window.blocks] == [("thighs", "dixon3pt"), ("thighs", "t2map_3exp")]


def test_exam_without_run_opens_no_window(root, runs, tmp_path, dialogs):
    assert _open(root, tmp_path, "NORUN") is None
    assert dialogs[-1][0] == "showinfo"


def test_validate_saves_one_validated_qc_per_filled_block(window, tmp_path, dialogs):
    _fill(_block(window, "thighs", "dixon3pt"))
    window._validate()

    store = _store(tmp_path)
    [qc] = store.list_for_block(EXAM, "thighs", "dixon3pt")
    assert (qc.status, qc.job_id, qc.segmentation.grade) == (ReviewStatus.VALIDATED, f"{EXAM}-20261126-090000-aaaa", Grade.GOOD)
    assert qc.validated_at is not None and qc.duration_s is not None
    assert store.list_for_block(EXAM, "thighs", "t2map_3exp") == []   # block left empty: not saved
    assert dialogs[-1][0] == "showinfo"


@pytest.mark.parametrize("answer", [True, False])
def test_after_validation_the_report_is_offered(root, runs, tmp_path, dialogs, answer):
    asked = []
    window = _open(root, tmp_path, on_validated=asked.append)
    _fill(_block(window, "thighs", "dixon3pt"))
    dialogs.answer = answer
    window._validate()

    assert dialogs[-1][0] == "askyesno"
    assert asked == ([EXAM] if answer else [])
    assert len(_store(tmp_path).list_for_block(EXAM, "thighs", "dixon3pt")) == 1   # saved whatever the answer


def test_incomplete_block_blocks_the_whole_validation(window, tmp_path, dialogs):
    _fill(_block(window, "thighs", "dixon3pt"))
    _block(window, "thighs", "t2map_3exp").map_decision.set(MapDecision.REJECTED.value)   # no reason, no seg decision
    window._validate()

    assert _store(tmp_path).list_for_block(EXAM, "thighs", "dixon3pt") == []
    assert dialogs[-1][0] == "showwarning"


def test_poor_grade_forces_rejected(window):
    block = _block(window, "thighs", "dixon3pt")
    block.seg_decision.set(SegmentationDecision.ACCEPTED.value)
    block.counts["large"].set("1")
    assert block.seg_decision.get() == SegmentationDecision.REJECTED.value


def test_copy_fills_the_other_block_of_the_segment(window):
    source = _block(window, "thighs", "dixon3pt")
    target = _block(window, "thighs", "t2map_3exp")
    _fill(source, map_decision=MapDecision.LEFT_ONLY, small=4)
    source.map_reason.set("Artefact de mouvement")

    window._copy_into(target)

    assert target.map_decision.get() == MapDecision.LEFT_ONLY.value
    assert target.map_reason.get() == "Artefact de mouvement"
    assert target.counts["small"].get() == "4"
    assert target.copied_from == source.qc_id


def test_muscle_errors_are_saved_with_the_qc(window, tmp_path):
    block = _block(window, "thighs", "dixon3pt")
    _fill(block)
    for muscle, other, side in [("VL", "VI", "gauche"), ("SAR", "fond", "les deux")]:
        block._error_muscle.set(muscle)
        block._error_other.set(other)
        block._error_side.set(side)
        block._add_error()
    window._validate()

    [qc] = _store(tmp_path).list_for_block(EXAM, "thighs", "dixon3pt")
    assert qc.segmentation.errors == (MuscleError("VL", "VI", Side.LEFT), MuscleError("SAR", "background", Side.BOTH))


def test_draft_is_saved_then_resumed_then_replaced_by_the_validated_qc(root, runs, tmp_path, dialogs):
    store = _store(tmp_path)
    first = _open(root, tmp_path, store=store)
    _block(first, "thighs", "dixon3pt").map_decision.set(MapDecision.COMPLETE.value)
    first._save_drafts()
    [draft] = store.list_for_block(EXAM, "thighs", "dixon3pt")
    assert draft.status is ReviewStatus.DRAFT

    second = _open(root, tmp_path, store=store)
    block = _block(second, "thighs", "dixon3pt")
    assert block.map_decision.get() == MapDecision.COMPLETE.value   # entries filled back in
    block.seg_decision.set(SegmentationDecision.ACCEPTED.value)
    second._validate()

    [qc] = store.list_for_block(EXAM, "thighs", "dixon3pt")         # same file: the draft became the validated QC
    assert (qc.qc_id, qc.status) == (draft.qc_id, ReviewStatus.VALIDATED)


def test_overview_is_always_shown_whole_when_the_window_is_resized(root, tmp_path):
    from PIL import Image
    path = tmp_path / "overview.png"
    Image.new("L", (448, 2240)).save(path)   # 10 slices in one column: taller than most screens
    viewer = qrw.OverviewViewer(root, path, "aperçu")
    root.update()

    for geometry in (None, "300x300", "900x400"):
        if geometry:
            viewer.top.geometry(geometry)
            root.update()
        shown_w, shown_h = viewer.photo.width(), viewer.photo.height()
        assert shown_w <= viewer.label.winfo_width() and shown_h <= viewer.label.winfo_height()
        assert abs(shown_w / shown_h - 448 / 2240) < 0.02   # proportions kept
    viewer.top.destroy()


def test_summary_says_what_the_report_will_contain(window):
    _fill(_block(window, "thighs", "dixon3pt"))
    window._refresh_summary()
    lines = [label.cget("text") for label in window._summary_lines]
    assert "paraît" in lines[0]          # thighs FF filled and accepted
    assert "non contrôlé" in lines[1]                                   # thighs T2 not filled
    assert len(lines) == 2                                              # legs not processed: no line


def test_clicking_again_brings_back_the_open_qc_window(root, runs, tmp_path, dialogs):
    first = _open(root, tmp_path)
    assert _open(root, tmp_path) is first


def test_the_blocks_of_the_chosen_prior_exam_are_checked_in_the_same_window(root, runs, tmp_path, dialogs):
    from datetime import datetime
    from adapters.storage.file_prior_exam_store import FilePriorExamStore
    from runner.domain.prior_exam import PriorExamChoice
    prior, job_id = "EXPRIOR", "EXPRIOR-20250613-090000-dddd"
    FileJobStore(tmp_path / "jobs").save(Job(exam_id=prior, source_dir=None, segment="thighs", method_name="dixon3pt",
                                             series=[21, 22], state=JobState.RESULTS_READY, job_id=job_id))
    text = json.dumps({"muscles": [], "metadata": {"exam_id": prior, "job_id": job_id}})
    for folder in (tmp_path / "workdirs" / job_id, tmp_path / "results"):
        (folder / f"{prior}_2025-06-12_thighs_dixon3pt_1.0_1.0.json").parent.mkdir(parents=True, exist_ok=True)
        (folder / f"{prior}_2025-06-12_thighs_dixon3pt_1.0_1.0.json").write_text(text, encoding="utf-8")
    FilePriorExamStore().save(PriorExamChoice(EXAM, prior, "2025-06-12", {}, "tech", datetime(2026, 12, 10)))

    window = _open(root, tmp_path)
    prior_block = window.blocks[-1]

    assert [b.exam_id for b in window.blocks] == [EXAM, EXAM, prior]
    assert prior_block.title.startswith("Antérieur du 12/06/2025 : ")
    _fill(prior_block)
    window._validate()
    [qc] = _store(tmp_path).list_for_block(prior, "thighs", "dixon3pt")
    assert (qc.exam_id, qc.job_id) == (prior, job_id)


def test_a_water_fat_swap_says_how_to_correct_it(window):
    block = _block(window, "thighs", "dixon3pt")
    assert block._swap_hint.cget("text") == ""

    block.map_reason.set("Inversion eau/graisse")

    assert "la droite du patient est à gauche de l'image" in block._swap_hint.cget("text")


class _Busy:
    def __init__(self):
        self.shown = []

    def show(self, text):
        self.shown.append(text)

    def hide(self):
        self.shown.append(None)


def test_results_are_read_in_the_background_with_a_busy_line(root, runs, tmp_path, dialogs, monkeypatch):
    pending = []
    monkeypatch.setattr(qrw, "in_background", lambda top, work, done: pending.append((work, done)))
    busy = _Busy()
    assert _open(root, tmp_path, busy=busy) is None        # nothing yet: the read is running
    assert _open(root, tmp_path, busy=busy) is None        # a second click opens no second read
    assert len(pending) == 1 and "contrôle qualité" in busy.shown[0]
    work, done = pending[0]
    done(work(), None)
    assert busy.shown[-1] is None
    assert len(qrw._open_windows[EXAM].blocks) == 2


def test_save_waits_with_buttons_off_then_closes(window, dialogs, monkeypatch):
    pending = []
    monkeypatch.setattr(qrw, "in_background", lambda top, work, done: pending.append((work, done)))
    _fill(_block(window, "thighs", "dixon3pt"))
    window._validate()
    assert str(window._validate_btn["state"]) == "disabled"
    assert "Enregistrement" in window._busy.label["text"]
    work, done = pending[0]
    done(work(), None)
    assert not window.top.winfo_exists()


def test_save_error_is_shown_and_buttons_come_back(window, dialogs, monkeypatch):
    def broken(qc):
        raise OSError("share unavailable")
    monkeypatch.setattr(window.store, "save", broken)
    _fill(_block(window, "thighs", "dixon3pt"))
    window._validate()
    assert dialogs[-1][0] == "showerror" and "share unavailable" in dialogs[-1][1]
    assert str(window._validate_btn["state"]) == "normal"
    assert window.top.winfo_exists()


def test_redo_button_only_on_dixon_blocks(root, runs, tmp_path, dialogs):
    window = _open(root, tmp_path, on_redo=lambda *args: None)
    assert _block(window, "thighs", "dixon3pt").redo_btn is not None
    assert _block(window, "thighs", "t2map_3exp").redo_btn is None


def test_no_redo_button_without_on_redo(window):
    assert _block(window, "thighs", "dixon3pt").redo_btn is None


def test_redo_asks_the_side_then_closes_and_hands_over(root, runs, tmp_path, dialogs, monkeypatch):
    asked = []
    window = _open(root, tmp_path, on_redo=lambda *args: asked.append(args))
    monkeypatch.setattr(qrw, "ask_swap_side", lambda parent, title: "swap-left")
    dialogs.answer = True
    _block(window, "thighs", "dixon3pt").redo_btn.invoke()
    [(job_id, action, title)] = asked
    assert (job_id, action) == (f"{EXAM}-20261126-090000-aaaa", "swap-left")
    assert not window.top.winfo_exists()


def test_redo_cancelled_keeps_the_window(root, runs, tmp_path, dialogs, monkeypatch):
    asked = []
    window = _open(root, tmp_path, on_redo=lambda *args: asked.append(args))
    monkeypatch.setattr(qrw, "ask_swap_side", lambda parent, title: None)
    _block(window, "thighs", "dixon3pt").redo_btn.invoke()
    assert asked == [] and window.top.winfo_exists()


def test_error_sizes_are_recalled_next_to_the_counts(window):
    texts = []
    stack = [_block(window, "thighs", "dixon3pt").frame]
    while stack:
        widget = stack.pop()
        stack.extend(widget.winfo_children())
        if isinstance(widget, tk.Label):
            texts.append(widget["text"])
    assert {"large (> 20 mm)", "medium (10 à 20 mm)", "small (< 10 mm)"} <= set(texts)


def test_a_large_error_chooses_rejected_with_its_reason(window):
    block = _block(window, "thighs", "dixon3pt")
    block.counts["large"].set("1")
    assert block.seg_decision.get() == SegmentationDecision.REJECTED.value
    assert block.seg_reason.get() == qrw.LARGE_ERROR


def test_too_many_medium_errors_choose_their_own_reason(window):
    block = _block(window, "thighs", "dixon3pt")
    block.counts["medium"].set("9")
    assert (block.seg_decision.get(), block.seg_reason.get()) == (SegmentationDecision.REJECTED.value, qrw.TOO_MANY_ERRORS)


def test_back_to_a_good_grade_undoes_what_the_grade_chose(window):
    block = _block(window, "thighs", "dixon3pt")
    block.counts["large"].set("1")
    block.counts["large"].set("0")
    assert (block.seg_decision.get(), block.seg_reason.get()) == ("", "")


def test_a_reason_chosen_by_the_user_is_kept(window):
    block = _block(window, "thighs", "dixon3pt")
    block.seg_decision.set(SegmentationDecision.REJECTED.value)
    block.seg_reason.set("Segment mal identifié")
    block.counts["large"].set("1")
    block.counts["large"].set("0")
    assert block.seg_reason.get() == "Segment mal identifié"


def test_copy_button_names_the_other_block(window):
    assert _block(window, "thighs", "dixon3pt").copy_btn["text"] == "Copier le QC du T2"
    assert _block(window, "thighs", "t2map_3exp").copy_btn["text"] == "Copier le QC du FF"


def test_itksnap_is_not_opened_twice_for_a_block(window, dialogs, monkeypatch):
    launched = []

    class Running:
        def poll(self):
            return None
    monkeypatch.setattr(qrw.subprocess, "Popen", lambda command: launched.append(command) or Running())
    block = _block(window, "thighs", "dixon3pt")
    block.qc_dir = Path(".")
    monkeypatch.setattr(qrw, "QC_FILES", {"dixon3pt": ("map.mha", "roi.mha"), "t2map_3exp": ("map.mha", "roi.mha")})
    block._open_itksnap()
    block._open_itksnap()
    assert len(launched) == 1 and dialogs[-1][0] == "showinfo"


def test_overview_is_opened_once_then_brought_back(root, window, monkeypatch):
    opened, brought = [], []

    class Viewer:
        def __init__(self, parent, path, title):
            self.top = tk.Toplevel(parent)
            opened.append(self)
    monkeypatch.setattr(qrw, "OverviewViewer", Viewer)
    monkeypatch.setattr(qrw, "bring_back", lambda top: brought.append(top))
    block = _block(window, "thighs", "dixon3pt")
    monkeypatch.setattr(block, "_overview_path", lambda: Path("overview.png"))
    block._show_overview()
    block._show_overview()
    assert len(opened) == 1 and brought == [opened[0].top]


def test_redo_keeps_what_is_entered_as_drafts(root, runs, tmp_path, dialogs, monkeypatch):
    asked = []
    window = _open(root, tmp_path, on_redo=lambda *args: asked.append(args))
    monkeypatch.setattr(qrw, "ask_swap_side", lambda parent, title: "swap-right")
    dialogs.answer = True
    _fill(_block(window, "thighs", "t2map_3exp"))
    _block(window, "thighs", "dixon3pt").redo_btn.invoke()
    [draft] = _store(tmp_path).list_for_block(EXAM, "thighs", "t2map_3exp")
    assert draft.status is ReviewStatus.DRAFT and len(asked) == 1


def _validated_then_reopened(root, tmp_path, window):
    _fill(_block(window, "thighs", "dixon3pt"))
    window._validate()
    qrw._open_windows.clear()
    return _open(root, tmp_path)


def test_a_validated_block_reopens_folded_after_the_blocks_to_check(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    assert [(b.segment, b.method, b.folded) for b in again.blocks] == [
        ("thighs", "t2map_3exp", False), ("thighs", "dixon3pt", True)]
    assert str(_block(again, "thighs", "dixon3pt").frame["style"]) == "QCShown.TLabelframe"


def test_the_summary_counts_a_validated_block_as_shown(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    lines = {b.method: label["text"] for b, label in zip(again.blocks, again._summary_lines)}
    assert lines["dixon3pt"].endswith(": paraît")
    assert "non contrôlé" in lines["t2map_3exp"]


def test_redo_the_qc_unfolds_the_block_filled_with_the_validated_one(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    block = _block(again, "thighs", "dixon3pt")
    block.unfold()
    assert not block.folded and block.seg_decision.get() == SegmentationDecision.ACCEPTED.value
    assert block.qc_id != block.validated.qc_id         # validating it makes a new QC


def test_copy_from_a_folded_validated_block_takes_its_validated_qc(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    target = _block(again, "thighs", "t2map_3exp")
    again._copy_into(target)
    assert target.seg_decision.get() == SegmentationDecision.ACCEPTED.value


def test_validating_the_other_blocks_leaves_a_folded_one_alone(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    _fill(_block(again, "thighs", "t2map_3exp"))
    again._validate()
    assert len(_store(tmp_path).list_for_block(EXAM, "thighs", "dixon3pt")) == 1


def test_copy_into_a_folded_block_unfolds_it_first(root, runs, tmp_path, dialogs, window):
    again = _validated_then_reopened(root, tmp_path, window)
    folded = _block(again, "thighs", "dixon3pt")
    _fill(_block(again, "thighs", "t2map_3exp"), map_decision=MapDecision.LEFT_ONLY)
    folded.copy_btn.invoke()
    assert not folded.folded                                        # what will be validated is seen
    assert folded.map_decision.get() == MapDecision.LEFT_ONLY.value


def test_what_is_missing_is_said_in_french(window, dialogs):
    _block(window, "thighs", "dixon3pt").map_decision.set(MapDecision.COMPLETE.value)   # no segmentation decision
    window._validate()
    kind, message = dialogs[-1]
    assert kind == "showwarning" and "Segmentation : aucune décision." in message and "no decision" not in message


def _poor_draft_reopened(root, tmp_path, window, reason=None, **counts):
    block = _block(window, "thighs", "dixon3pt")
    for size, value in counts.items():
        block.counts[size].set(str(value))
    if reason is not None:
        block.seg_decision.set(SegmentationDecision.REJECTED.value)
        block.seg_reason.set(reason)
    window._save_drafts()
    qrw._open_windows.clear()
    return _block(_open(root, tmp_path), "thighs", "dixon3pt")


def test_a_resumed_draft_rejected_by_its_grade_comes_back_when_the_counts_go_down(root, runs, tmp_path, dialogs, window):
    block = _poor_draft_reopened(root, tmp_path, window, large=1)
    assert block.seg_reason.get() == qrw.LARGE_ERROR
    block.counts["large"].set("0")
    assert (block.seg_decision.get(), block.seg_reason.get()) == ("", "")


def test_a_resumed_draft_keeps_a_reason_chosen_with_a_good_grade(root, runs, tmp_path, dialogs, window):
    block = _poor_draft_reopened(root, tmp_path, window, reason=qrw.TOO_MANY_ERRORS, small=1)
    block.counts["small"].set("2")
    assert (block.seg_decision.get(), block.seg_reason.get()) == (SegmentationDecision.REJECTED.value, qrw.TOO_MANY_ERRORS)


# --- T2 shift against the Dixon (an information, never blocking); manual segmentation (only the map part)

def test_only_the_automatic_t2_asks_for_a_shift(window):
    assert _block(window, "thighs", "t2map_3exp").asks_shift
    assert not _block(window, "thighs", "dixon3pt").asks_shift


@pytest.mark.parametrize("answer, saved", [("yes", True), ("no", False), ("", None)])
def test_the_shift_answer_is_saved_and_never_blocks(window, tmp_path, answer, saved):
    block = _block(window, "thighs", "t2map_3exp")
    _fill(block)
    block.shift.set(answer)
    window._validate()

    [qc] = _store(tmp_path).list_for_block(EXAM, "thighs", "t2map_3exp")
    assert (qc.status, qc.segmentation.shifted) == (ReviewStatus.VALIDATED, saved)


def test_a_draft_brings_its_shift_answer_back(window):
    block = _block(window, "thighs", "t2map_3exp")
    _fill(block)
    block.shift.set("yes")
    draft = block.to_qc(ReviewStatus.DRAFT, "tech", datetime(2026, 12, 15))

    block.shift.set("")
    block.resume(draft)

    assert block.shift.get() == "yes"


@pytest.fixture
def manual_t2(runs, tmp_path):
    """The thighs T2 run was made with a manual segmentation (folder chosen in the section)."""
    FileJobStore(tmp_path / "jobs").save(Job(
        exam_id=EXAM, source_dir="src", segment="thighs", method_name="t2map_3exp", series=[1],
        state=JobState.RESULTS_READY, job_id=f"{EXAM}-20261126-090100-bbbb", ext_seg=Path("seg/ROI_T2")))


def test_a_manual_segmentation_is_validated_with_the_map_part_only(root, manual_t2, tmp_path, dialogs):
    window = _open(root, tmp_path)
    block = _block(window, "thighs", "t2map_3exp")
    assert block.manual and not block.asks_shift
    block.map_decision.set(MapDecision.COMPLETE.value)      # nothing entered in the segmentation part
    window._validate()

    [qc] = _store(tmp_path).list_for_block(EXAM, "thighs", "t2map_3exp")
    assert (qc.status, qc.manual_segmentation) == (ReviewStatus.VALIDATED, True)


def test_a_manual_segmentation_hides_the_segmentation_part(root, manual_t2, tmp_path, dialogs):
    window = _open(root, tmp_path)
    block = _block(window, "thighs", "t2map_3exp")
    shown = [w for w in block.frame.grid_slaves() if int(w.grid_info()["row"]) in (3, 4)]

    assert [w.cget("text") for w in shown] == ["Segmentation manuelle (ROI_T2) : pas de contrôle de segmentation"]
