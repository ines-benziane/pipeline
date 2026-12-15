"""QC review window. One block per results file of the exam (segment x method), each with a map part, a
segmentation part and optional per-muscle errors; one QC is saved per block.

The window only calls the QC core (runner/domain/qc_review.py: grade, check_complete, section_plan, copy_entries),
the QC store (save, list_for_block, report_run_id) and the job store (the runs of the exam).
It holds no QC rule itself.
"""

import getpass
import os
import subprocess
import tkinter as tk
import uuid
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from adapters.storage.file_qc_review_store import FileQCReviewStore
from adapters.storage.file_job_store import FileJobStore
from adapters.storage.file_prior_exam_store import FilePriorExamStore
from runner.domain.qc_review import (
    GRADE_RULES,
    ErrorCounts,
    Grade,
    MapCheck,
    MapDecision,
    Mention,
    MuscleError,
    QCReview,
    ReviewStatus,
    SectionFate,
    SegmentationCheck,
    SegmentationDecision,
    Side,
    check_complete,
    copy_entries,
    grade,
    latest_validated,
    section_plan,
)
from runner.domain.blocks import BIOMARKERS, BLOCKS
from widgets import BusyLine, ScrollFrame, bring_back, fit_to_screen, in_background

PRIMARY = "#2c3e50"   # same colours as gui/mureport.py
BG = "#f5f6f8"
GREY = "#7a7f87"
BUTTON = "#e4e6e9"
CHIP = "#e8edf3"
RED, ORANGE, GREEN = "#c0392b", "#d68910", "#27ae60"
GRADE_COLORS = {Grade.GOOD: GREEN, Grade.AVERAGE: ORANGE, Grade.POOR: RED}

SEGMENT_NAMES = {"thighs": "Cuisses", "legs": "Jambes"}
# files written in the run's QC folder (qc mode global or checkpoint): image of the map, segmentation on its grid
QC_FILES = {"dixon3pt": ("ffmap.mha", "roi.mha"), "t2map_3exp": ("t2map.mha", "roi_t2.mha")}
# muscles offered for the per-muscle errors when the run's labels.txt is missing (report list)
DEFAULT_MUSCLES = {
    "thighs": ["VL", "VI", "VM", "RF", "SAR", "GRA", "SM", "ST", "BF", "BF_SH", "AM", "AL", "AB"],
    "legs": ["TA", "ED", "PER", "DLPC", "POP", "SOL", "GAS_MED", "GAS_LAT"],
}
BACKGROUND = "background"   # the "other" of an error between a muscle and what is not muscle

# sides are the patient's; the overview is a radiological view: the patient's right is on the left of the image
MAP_CHOICES = [(MapDecision.COMPLETE, "Complet"),
               (MapDecision.LEFT_ONLY, "Gauche du patient seule\n(à droite de l'image)"),
               (MapDecision.RIGHT_ONLY, "Droite du patient seule\n(à gauche de l'image)"),
               (MapDecision.REJECTED, "Non")]
SEG_CHOICES = [(SegmentationDecision.ACCEPTED, "Acceptée"), (SegmentationDecision.REJECTED, "Rejetée")]
SIDE_CHOICES = [(Side.LEFT, "gauche"), (Side.RIGHT, "droite"), (Side.BOTH, "les deux")]
MAP_REASONS = ["", "Inversion eau/graisse", "Échec de la séparation sur une zone", "Artefact de mouvement",
               "Champ de vue incomplet", "Série manquante ou inexploitable"]
SWAP_REASON = "Inversion eau/graisse"
SWAP_HINT = ("Le swap se corrige avec le bouton Corriger un swap de ce bloc, du côté du patient où il se trouve. "
             "Attention, l'aperçu est en vue radiologique : la droite du patient est à gauche de l'image.")
LARGE_ERROR = "Au moins une erreur large"
TOO_MANY_ERRORS = "Trop d'erreurs"
SEG_REASONS = ["", LARGE_ERROR, TOO_MANY_ERRORS, "Segment mal identifié", "Autre"]
AUTO_REASONS = (LARGE_ERROR, TOO_MANY_ERRORS)   # reasons a poor grade chooses itself
# what check_complete (the QC core) says is missing, in French; a message not listed is shown as it is
MISSING_FR = {
    "Mapping : no decision.": "Cartographie : aucune décision.",
    "Mapping : reason is mandatory for this decision.": "Cartographie : motif obligatoire pour cette décision.",
    "Segmentation : no decision.": "Segmentation : aucune décision.",
    "Segmentation : reason is mandatory for this decision.": "Segmentation : motif obligatoire pour cette décision.",
    "Segmentation : 'poor' grade can't be accepted.": "Segmentation : une note POOR ne peut pas être acceptée.",
}
MENTIONS = {Mention.NOT_CHECKED: "non contrôlée", Mention.MAP_UNUSABLE: "cartographie non exploitable",
            Mention.SEGMENTATION_TO_REDO: "segmentation à refaire",
            Mention.SIDE_REMOVED: "un seul côté exploitable (section entière retirée pour l'instant)"}

COLUMNS_PT = [85, 105, 300, 245, 190, 150]   # same columns in every block, in points so they follow the screen scaling

ITKSNAP = os.environ.get("MUREPORT_ITKSNAP", str(Path.home() / "apps" / "itksnap.sh"))


def _new_qc_id(exam_id):
    """Same pattern as the job_id: <exam_id>-<date>-<time>-<4 characters>."""
    return f"{exam_id}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


def _block_title(segment, method):
    return f"{SEGMENT_NAMES[segment]} {BIOMARKERS[method]} ({method})"


def _side_label(side):
    return dict(SIDE_CHOICES)[side]


ERROR_SIZES = {"large": "> 20 mm", "medium": "10 à 20 mm", "small": "< 10 mm"}   # reminder next to each count

_open_windows = {}   # exam_id -> its QC window while it is open: one window per exam
_loading = set()     # exams whose QC window is being prepared (results read in the background)


def open_qc_review(parent, exam_id, store=None, on_validated=None, job_store=None, prior_store=None, busy=None,
                   on_redo=None):
    """Open the QC window on the exam, or say there is nothing to check (then no window).
    The blocks of the prior exam chosen for it (if any) are shown too, after the exam's own: everything the report
    will compare is checked in one go.
    The results files are read in the background (they are large, on the network share): `busy` (a BusyLine of
    the main window) says so meanwhile, then the window opens. Returns the window only if it is already open
    (or if the read ran at once, in the tests).
    Already open for this exam: that window is brought back (and shaken) instead of opening a second one.
    `on_redo(job_id, action, title)`: computes a Dixon block again with a swap correction (the main window does it)."""
    window = _open_windows.get(exam_id)
    if window is not None and window.top.winfo_exists():
        bring_back(window.top)
        return window
    if exam_id in _loading:
        return None    # a second click while it is being read: one window is enough
    store = store if store is not None else FileQCReviewStore()
    job_store = job_store if job_store is not None else FileJobStore()
    prior_store = prior_store if prior_store is not None else FilePriorExamStore()

    def work():
        runs = _runs_of_exam_and_prior(store, job_store, prior_store, exam_id)
        drafts = [_latest_draft(store, block_exam_id, segment, method, job.job_id)
                  for block_exam_id, segment, method, job, _ in runs]
        validated = [_latest_validated(store, block_exam_id, segment, method, job.job_id)
                     for block_exam_id, segment, method, job, _ in runs]
        return runs, drafts, validated

    opened = {}

    def done(result, error):
        _loading.discard(exam_id)
        if busy is not None:
            busy.hide()
        if error is not None:
            messagebox.showerror("Contrôle qualité", f"Lecture des résultats impossible :\n{error}", parent=parent)
            return
        runs, drafts, validated = result
        if not runs:
            messagebox.showinfo("Contrôle qualité", f"Aucun run à contrôler pour l'examen {exam_id}.", parent=parent)
            return
        opened["window"] = _open_windows[exam_id] = QCReviewWindow(parent, exam_id, runs, store, on_validated, drafts,
                                                                    on_redo=on_redo, validated=validated)

    _loading.add(exam_id)
    if busy is not None:
        busy.show(f"Lecture des résultats de {exam_id} pour le contrôle qualité...")
    in_background(parent, work, done)
    return opened.get("window")


def _runs_of_exam_and_prior(store, job_store, prior_store, exam_id):
    """(exam_id, segment, method, job, label) of each block to check: the exam's, then its prior exam's."""
    runs = [(exam_id, segment, method, job, "") for segment, method, job in runs_to_check(store, job_store, exam_id)]
    choice = prior_store.load(exam_id)
    if choice is not None:
        label = f"Antérieur du {_french_date(choice.prior_date)} : "
        runs += [(choice.prior_id, segment, method, job, label)
                 for segment, method, job in runs_to_check(store, job_store, choice.prior_id)]
    return runs


def _latest_draft(store, exam_id, segment, method, job_id):
    """The most recent draft left on this run of the block, or None."""
    drafts = [qc for qc in store.list_for_block(exam_id, segment, method)
              if qc.status is ReviewStatus.DRAFT and qc.job_id == job_id]
    return max(drafts, key=lambda qc: qc.started_at) if drafts else None


def _latest_validated(store, exam_id, segment, method, job_id):
    """The validated QC that counts for this run of the block (latest_validated), or None."""
    return latest_validated([qc for qc in store.list_for_block(exam_id, segment, method) if qc.job_id == job_id])


def runs_to_check(store, job_store, exam_id):
    """(segment, method, job) of each block whose results the report reads.
    An older run, or a block never processed, has nothing worth checking."""
    jobs = {job.job_id: job for job in job_store.load_exam_jobs(exam_id)}
    runs = []
    for segment, method in BLOCKS:
        job = jobs.get(store.report_run_id(exam_id, segment, method))
        if job is not None:
            runs.append((segment, method, job))
    return runs


class BlockForm:
    """The widgets of one block and the QC they describe. `job` is the run checked."""

    def __init__(self, parent, exam_id, segment, method, job, on_change, on_copy, label="", on_redo=None,
                 validated=None):
        """exam_id: the exam of this block (the window's exam, or its prior exam: then `label` says so).
        on_redo(block): 'Corriger un swap' clicked (Dixon blocks only; None: no button).
        validated: the QC already validated on this run: the block then opens folded on one line saying what
        the report does with it, with 'Refaire le QC' to unfold it."""
        self.exam_id, self.segment, self.method, self.job = exam_id, segment, method, job
        self.title = label + _block_title(segment, method)
        self.qc_id = _new_qc_id(exam_id)
        self.copied_from = None
        self.errors = []   # MuscleError, in the order entered
        self._on_change = on_change
        self._ready = False   # no change notification while the widgets are being built
        self._adjusting = False      # True while _changed sets the decision itself
        self._auto_reason = None     # the reason a poor grade chose itself (None: the user's, or none)
        self._overview = None        # the overview window of this block, once opened
        self._itksnap = None         # the ITK-SNAP process of this block, once launched
        self.validated = validated
        self.folded = False
        # segmentation given by the user (Run in "Manuelle"): it is not checked, only the map part is
        self.manual = bool(getattr(job, "ext_seg", None))
        # T2 segmented automatically: its outlines come from the Dixon, the patient may have moved in between
        self.asks_shift = method == "t2map_3exp" and not self.manual

        self.qc_dir = Path(job.qc_dir) if job.qc_dir else None
        self.frame = ttk.LabelFrame(parent, text=f"  {self.title}  ", padding=(8, 2, 8, 6), style="QC.TLabelframe")
        self.frame.pack(fill=tk.X, pady=(0, 6))
        self._build_top(on_copy, on_redo)
        self._build_header()
        self._build_map_row()
        self._build_segmentation_row()
        self._build_errors_row()
        if self.manual:
            self._hide_segmentation()
        self._ready = True
        self._changed()
        if validated is not None:
            self._fold()

    # --- widgets

    def _build_top(self, on_copy, on_redo=None):
        top = tk.Frame(self.frame, bg=BG)
        top.grid(row=0, column=0, columnspan=6, sticky="we", pady=(0, 2))
        self.redo_btn = None
        if on_redo is not None and self.method == "dixon3pt":   # a swap is a Dixon fault (T2 uses the raw echoes)
            self.redo_btn = tk.Button(top, text="Corriger un swap", bg=BUTTON, fg=PRIMARY, relief="flat",
                                      padx=8, command=lambda: on_redo(self))
            self.redo_btn.pack(side=tk.RIGHT, padx=6)
        # the FF and T2 blocks of a segment share the segmentation: its QC entries can be taken from the other one
        other = "T2" if self.method == "dixon3pt" else "FF"
        self.copy_btn = tk.Button(top, text=f"Copier le QC du {other}", bg=BUTTON, fg=PRIMARY, relief="flat", padx=8,
                                  command=lambda: on_copy(self))
        self.copy_btn.pack(side=tk.RIGHT, padx=6)
        tk.Label(top, text=f"run {self.job.job_id}", bg=BG, fg=GREY).pack(side=tk.LEFT, padx=6)
        if not self._can_open_itksnap():
            tk.Label(top, text="segmentation absente du dossier de QC (run lancé sans mode QC) : ITK-SNAP indisponible",
                     bg=BG, fg=RED).pack(side=tk.LEFT, padx=6)
        self._note = tk.Label(top, text="", bg=BG, fg=ORANGE, font=("Helvetica", 9, "italic"))
        self._note.pack(side=tk.LEFT, padx=6)

    def _build_header(self):
        for col, width in enumerate(COLUMNS_PT):
            self.frame.grid_columnconfigure(col, minsize=self.frame.winfo_fpixels(f"{width}p"))
        for col, text in enumerate(["Partie", "Ouvrir", "Contrôle", "Décision", "Motif", "Commentaire"]):
            tk.Label(self.frame, text=text, bg=BG, fg=GREY, font=("Helvetica", 9, "bold")).grid(
                row=1, column=col, sticky="w", padx=6)

    def _build_map_row(self):
        row = 2
        self._part_label(row, "Cartographie")
        if self.method == "dixon3pt":
            self._button(row, 1, "Voir l'aperçu", self._show_overview, self._overview_path().exists())
            hint = "inversion, zone grise, artefact"
        else:
            tk.Label(self.frame, text="pas d'aperçu", bg=BG, fg=GREY, font=("Helvetica", 9, "italic")).grid(
                row=row, column=1, sticky="w", padx=6)
            hint = "artefact, champ de vue"
        tk.Label(self.frame, text=hint, bg=BG, fg=GREY).grid(row=row, column=2, sticky="w", padx=6)
        self.map_decision = self._decisions(row, MAP_CHOICES)[0]
        self.map_reason, self.map_comment = self._reason_and_comment(row, MAP_REASONS)
        if self.method == "dixon3pt":     # a swap is corrected by a new Run: say how, right where it is seen
            self._swap_hint = tk.Label(self.frame, text="", bg=BG, fg=ORANGE, anchor="w", justify="left")
            self._swap_hint.grid(row=5, column=0, columnspan=6, sticky="w", padx=6)
            self.map_reason.trace_add("write", lambda *_: self._show_swap_hint())

    def _show_swap_hint(self):
        swapped = self.map_reason.get() == SWAP_REASON
        self._swap_hint.config(text=SWAP_HINT if swapped else "")

    def _build_segmentation_row(self):
        row = 3
        self._part_label(row, "Segmentation")
        self._button(row, 1, "Ouvrir ITK-SNAP", self._open_itksnap, self._can_open_itksnap())
        cell = tk.Frame(self.frame, bg=BG)
        cell.grid(row=row, column=2, sticky="w", padx=6)
        box = tk.Frame(cell, bg=BG)
        box.pack(anchor="w")
        self.counts = {}
        for size in ("large", "medium", "small"):
            tk.Label(box, text=f"{size} ({ERROR_SIZES[size]})", bg=BG, fg=GREY).pack(side=tk.LEFT)
            var = tk.StringVar(value="0")
            tk.Spinbox(box, from_=0, to=99, width=3, textvariable=var, state="readonly").pack(side=tk.LEFT, padx=(2, 8))
            var.trace_add("write", lambda *_: self._changed())
            self.counts[size] = var
        self._grade_label = tk.Label(box, text="", bg=BG, font=("Helvetica", 11, "bold"))
        self._grade_label.pack(side=tk.LEFT)
        # T2 only, an information for the user's judgement: never blocks, never decides by itself
        self.shift = tk.StringVar(value="")     # "", "no", "yes"
        if self.asks_shift:
            line = tk.Frame(cell, bg=BG)
            line.pack(anchor="w", pady=(2, 0))
            tk.Label(line, text="Décalage avec le Dixon (le patient a bougé) :", bg=BG, fg=GREY).pack(side=tk.LEFT)
            for value, label in (("no", "Non"), ("yes", "Oui")):
                ttk.Radiobutton(line, text=label, value=value, variable=self.shift,
                                style="QC.TRadiobutton").pack(side=tk.LEFT, padx=(6, 0))
            self.shift.trace_add("write", lambda *_: self._changed())
        self.seg_decision, self._seg_buttons = self._decisions(row, SEG_CHOICES)
        self.seg_reason, self.seg_comment = self._reason_and_comment(row, SEG_REASONS)

    def _hide_segmentation(self):
        """Manual segmentation: one grey line instead of the segmentation part and the per-muscle errors."""
        for widget in self.frame.grid_slaves():
            if int(widget.grid_info()["row"]) in (3, 4):
                widget.grid_remove()
        folder = Path(self.job.ext_seg).name
        tk.Label(self.frame, text=f"Segmentation manuelle ({folder}) : pas de contrôle de segmentation", bg=BG,
                 fg=GREY, font=("Helvetica", 10, "italic")).grid(row=3, column=0, columnspan=6, sticky="w", padx=6)

    def _build_errors_row(self):
        """Optional per-muscle errors: a pair (muscle / other muscle or background) and a side. Not used for the grade."""
        row = 4
        tk.Label(self.frame, text="Erreurs par muscle\n(facultatif)", bg=BG, fg=GREY, justify="left",
                 font=("Helvetica", 9)).grid(row=row, column=0, sticky="nw", padx=6, pady=(4, 0))
        box = tk.Frame(self.frame, bg=BG)
        box.grid(row=row, column=1, columnspan=5, sticky="w", padx=6, pady=(4, 0))
        self._chips = tk.Frame(box, bg=BG)
        self._chips.pack(anchor="w")
        adder = tk.Frame(box, bg=BG)
        adder.pack(anchor="w", pady=(2, 0))
        muscles = self._muscles()
        self._error_muscle = self._labelled_combobox(adder, "muscle", muscles, 9)
        self._error_other = self._labelled_combobox(adder, "avec", ["fond"] + muscles, 9)
        self._error_side = self._labelled_combobox(adder, "côté", [label for _, label in SIDE_CHOICES], 9)
        tk.Button(adder, text="+ Ajouter", bg=BUTTON, fg=PRIMARY, relief="flat", padx=8,
                  command=self._add_error).pack(side=tk.LEFT)

    def _part_label(self, row, text):
        tk.Label(self.frame, text=text, bg=BG, font=("Helvetica", 10, "bold")).grid(row=row, column=0, sticky="w", padx=6)

    def _button(self, row, col, text, command, available):
        state = "normal" if available else "disabled"
        tk.Button(self.frame, text=text, bg=BUTTON, fg=PRIMARY, relief="flat", padx=8, command=command,
                  state=state).grid(row=row, column=col, sticky="w", padx=6)

    def _labelled_combobox(self, parent, label, values, width):
        tk.Label(parent, text=label, bg=BG, fg=GREY).pack(side=tk.LEFT)
        var = tk.StringVar(value="")
        ttk.Combobox(parent, values=values, textvariable=var, width=width, state="readonly").pack(side=tk.LEFT, padx=(2, 10))
        return var

    def _decisions(self, row, choices):
        """Radio buttons of one part; the variable holds the Enum value, "" while nothing is chosen."""
        var = tk.StringVar(value="")
        box = tk.Frame(self.frame, bg=BG)
        box.grid(row=row, column=3, sticky="w", padx=6, pady=3)
        buttons = {}
        for decision, label in choices:
            buttons[decision] = ttk.Radiobutton(box, text=label, value=decision.value, variable=var, style="QC.TRadiobutton")
            buttons[decision].pack(side=tk.LEFT, padx=(0, 6))
        var.trace_add("write", lambda *_: self._changed())
        return var, buttons

    def _reason_and_comment(self, row, reasons):
        reason = tk.StringVar(value="")
        ttk.Combobox(self.frame, values=reasons, textvariable=reason, width=28, state="readonly").grid(
            row=row, column=4, sticky="w", padx=6)
        comment = tk.StringVar(value="")
        tk.Entry(self.frame, textvariable=comment, width=22, relief="solid", bd=1).grid(row=row, column=5, sticky="w", padx=6)
        for var in (reason, comment):
            var.trace_add("write", lambda *_: self._changed())
        return reason, comment

    # --- per-muscle errors

    def _muscles(self):
        """Muscle names of the run's segmentation (labels.txt, side suffix removed), else the report list."""
        labels = self.qc_dir / "labels.txt" if self.qc_dir else None
        if labels and labels.exists():
            names = []
            for line in labels.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.split('"')
                if line.startswith("#") or len(parts) < 2 or not parts[1].strip():
                    continue
                name = parts[1].strip()
                for suffix in ("_R", "_L"):
                    name = name.removesuffix(suffix)
                if name.lower() not in ("clear label", "background", "noise") and name not in names:
                    names.append(name)
            if names:
                return names
        return DEFAULT_MUSCLES[self.segment]

    def _add_error(self):
        muscle, other, side = self._error_muscle.get(), self._error_other.get(), self._error_side.get()
        if not (muscle and other and side):
            messagebox.showwarning("Erreur par muscle", "Choisir le muscle, l'autre muscle (ou le fond) et le côté.",
                                   parent=self.frame)
            return
        other = BACKGROUND if other == "fond" else other
        if other == muscle:
            messagebox.showwarning("Erreur par muscle", "Les deux muscles de la paire doivent être différents.",
                                   parent=self.frame)
            return
        self.errors.append(MuscleError(muscle, other, next(s for s, label in SIDE_CHOICES if label == side)))
        for var in (self._error_muscle, self._error_other, self._error_side):
            var.set("")
        self._show_errors()

    def _remove_error(self, index):
        del self.errors[index]
        self._show_errors()

    def _show_errors(self):
        for chip in self._chips.winfo_children():
            chip.destroy()
        for index, error in enumerate(self.errors):
            chip = tk.Frame(self._chips, bg=CHIP, padx=6, pady=1)
            other = "fond" if error.other == BACKGROUND else error.other
            tk.Label(chip, text=f"{error.muscle} / {other}, {_side_label(error.side)}", bg=CHIP, fg=PRIMARY).pack(side=tk.LEFT)
            tk.Button(chip, text="x", bg=CHIP, fg=GREY, relief="flat", bd=0, padx=2,
                      command=lambda i=index: self._remove_error(i)).pack(side=tk.LEFT)
            chip.pack(side=tk.LEFT, padx=(0, 6))
        self._changed()

    # --- entries <-> QC

    def _error_counts(self):
        return ErrorCounts(**{size: int(var.get() or 0) for size, var in self.counts.items()})

    def _changed(self):
        """Show the grade computed by the core; a poor grade (check_complete refuses it accepted) chooses 'Rejetée'
        and the reason that goes with it. If the counts come back to a better grade, what was chosen that way is
        undone (never what the user chose)."""
        if not self._ready or self._adjusting:
            return
        counts = self._error_counts()
        note = grade(counts, GRADE_RULES)
        self._grade_label.config(text=f"Note : {note.value.upper()}", fg=GRADE_COLORS[note])
        accepted = self._seg_buttons[SegmentationDecision.ACCEPTED]
        self._adjusting = True     # the .set() below would call _changed again
        try:
            if note is Grade.POOR:
                accepted.state(["disabled"])
                self.seg_decision.set(SegmentationDecision.REJECTED.value)
                reason = LARGE_ERROR if counts.large > 0 else TOO_MANY_ERRORS
                if self.seg_reason.get() in ("", self._auto_reason):     # never over a reason the user chose
                    self.seg_reason.set(reason)
                    self._auto_reason = reason
            else:
                accepted.state(["!disabled"])
                if self._auto_reason and self.seg_reason.get() == self._auto_reason:
                    self.seg_decision.set("")
                    self.seg_reason.set("")
                self._auto_reason = None
        finally:
            self._adjusting = False
        self._on_change()

    # --- block already validated: folded

    def _fold(self):
        """One line instead of the whole block: when, who, and what the report does with it."""
        self._body = [w for w in self.frame.grid_slaves() if int(w.grid_info()["row"]) > 0]
        for widget in self._body:
            widget.grid_remove()
        qc = self.validated
        plan = section_plan(qc)
        when = f"le {qc.validated_at:%d/%m à %Hh%M}" if qc.validated_at else ""
        if plan.fate is SectionFate.SHOWN:
            outcome, colour, style = "paraît dans le rapport", GREEN, "QCShown.TLabelframe"
        else:
            reason = f" ({plan.reason})" if plan.reason else ""
            outcome, colour, style = f"retiré du rapport{reason}", RED, "QCRemoved.TLabelframe"
        if qc.segmentation.shifted:
            outcome += ", décalage avec le Dixon signalé"
        self.frame.configure(style=style)
        self._done = tk.Frame(self.frame, bg=BG)
        self._done.grid(row=1, column=0, columnspan=6, sticky="we")
        tk.Label(self._done, text=f"Validé {when} par {qc.author} : {outcome}", bg=BG, fg=colour,
                 font=("Helvetica", 11, "bold")).pack(side=tk.LEFT, padx=6, pady=2)
        tk.Button(self._done, text="Refaire le QC", bg=BUTTON, fg=PRIMARY, relief="flat", padx=8,
                  command=self.unfold).pack(side=tk.RIGHT, padx=6)
        self.folded = True

    def unfold(self):
        """Show the whole block again, filled with the validated QC: validating it makes a new QC."""
        self._done.destroy()
        for widget in self._body:
            widget.grid()
        self.frame.configure(style="QC.TLabelframe")
        self.folded = False
        self.fill_from(self.validated, "QC validé repris : un nouveau QC le remplacera une fois validé")
        self._changed()

    def touched(self):
        """True as soon as something was entered in the block."""
        return any([self.map_decision.get(), self.map_reason.get(), self.map_comment.get(),
                    self.seg_decision.get(), self.seg_reason.get(), self.seg_comment.get(), self.shift.get(),
                    self._error_counts() != ErrorCounts(0, 0, 0), self.errors])

    def to_qc(self, status, author, started_at, validated_at=None, duration_s=None):
        map_decision = self.map_decision.get()
        seg_decision = self.seg_decision.get()
        counts = self._error_counts()
        return QCReview(
            qc_id=self.qc_id, exam_id=self.exam_id, segment=self.segment, method=self.method,
            biomarker=BIOMARKERS[self.method], job_id=self.job.job_id, status=status, author=author,
            started_at=started_at, rules_version=GRADE_RULES.version,
            map=MapCheck(MapDecision(map_decision) if map_decision else None,
                         self.map_reason.get() or None, self.map_comment.get()),
            segmentation=SegmentationCheck(counts, grade(counts, GRADE_RULES),
                                           SegmentationDecision(seg_decision) if seg_decision else None,
                                           self.seg_reason.get() or None, self.seg_comment.get(), tuple(self.errors),
                                           shifted={"yes": True, "no": False}.get(self.shift.get())),
            validated_at=validated_at, duration_s=duration_s, copied_from=self.copied_from,
            manual_segmentation=self.manual,
        )

    def fill_from(self, qc, note):
        """Show the entries of `qc` (a copy made by copy_entries, or a draft read back) in the widgets."""
        self._ready = False
        for size, var in self.counts.items():
            var.set(str(getattr(qc.segmentation.counts, size)))
        self.map_decision.set(qc.map.decision.value if qc.map.decision else "")
        self.map_reason.set(qc.map.reason or "")
        self.map_comment.set(qc.map.comment)
        self.seg_decision.set(qc.segmentation.decision.value if qc.segmentation.decision else "")
        self.seg_reason.set(qc.segmentation.reason or "")
        self.seg_comment.set(qc.segmentation.comment)
        self.errors = list(qc.segmentation.errors)
        self.shift.set({True: "yes", False: "no"}.get(qc.segmentation.shifted, ""))
        self.copied_from = qc.copied_from
        # a reason that goes with a poor grade stays tied to it, as if chosen here: counts lowered, it goes away
        # (only with a poor grade: chosen with a better one, it was the user's own choice and is kept)
        poor = grade(qc.segmentation.counts, GRADE_RULES) is Grade.POOR
        self._auto_reason = qc.segmentation.reason if poor and qc.segmentation.reason in AUTO_REASONS else None
        self._note.config(text=note)
        self._ready = True
        self._show_errors()

    def resume(self, draft):
        """Go on with a draft saved earlier: same qc_id, so validating it replaces the draft file."""
        self.qc_id = draft.qc_id
        self.frame.configure(style="QCDraft.TLabelframe")
        self.fill_from(draft, f"brouillon du {draft.started_at:%d/%m/%Y %H:%M} repris")

    # --- files of the run

    def _overview_path(self):
        return self.qc_dir / "overview.png" if self.qc_dir else Path("overview.png-absent")

    def _can_open_itksnap(self):
        """ITK-SNAP needs the map of the block and its segmentation."""
        return self.qc_dir is not None and all((self.qc_dir / name).exists() for name in QC_FILES[self.method])

    def _show_overview(self):
        """One overview window per block: clicked again, the open one comes back to the front."""
        if self._overview is not None and self._overview.top.winfo_exists():
            bring_back(self._overview.top)
            return
        self._overview = OverviewViewer(self.frame, self._overview_path(), f"Aperçu : {self.title}, run {self.job.job_id}")

    def _open_itksnap(self):
        """ITK-SNAP in the background (the QC window stays usable): map of the block, its segmentation, the labels."""
        image, roi = (self.qc_dir / name for name in QC_FILES[self.method])
        labels = self.qc_dir / "labels.txt"
        command = [ITKSNAP, "-g", str(image), "-s", str(roi)] + (["-l", str(labels)] if labels.exists() else [])
        if self._itksnap is not None and self._itksnap.poll() is None:     # still running: no second ITK-SNAP
            messagebox.showinfo("ITK-SNAP", f"ITK-SNAP est déjà ouvert pour {self.title}.\n"
                                "Il est peut-être caché derrière une autre fenêtre.", parent=self.frame)
            return
        try:
            self._itksnap = subprocess.Popen(command)
        except OSError as error:
            messagebox.showerror("ITK-SNAP", f"Impossible de lancer ITK-SNAP ({ITKSNAP}) :\n{error}\n\n"
                                 "Chemin réglable avec la variable d'environnement MUREPORT_ITKSNAP.", parent=self.frame)


class OverviewViewer:
    """The run's overview.png in its own window, always shown whole: it opens fitted to the screen and follows
    the window size (aspect ratio kept). The image itself is the one the run wrote, untouched."""

    SCREEN_SHARE = 0.85   # largest part of the screen the window takes when it opens

    def __init__(self, parent, path, title):
        self.image = Image.open(path)
        self.top = tk.Toplevel(parent, bg="black")
        self.top.title(title)
        width, height = self.image.size
        scale = min(1.0, self.SCREEN_SHARE * self.top.winfo_screenwidth() / width,
                    self.SCREEN_SHARE * self.top.winfo_screenheight() / height)
        self.top.geometry(f"{max(1, int(width * scale))}x{max(1, int(height * scale))}")   # fixed by the user from now on
        self.label = tk.Label(self.top, bg="black")
        self.label.pack(fill=tk.BOTH, expand=True)
        self.label.bind("<Configure>", self._fit)

    def _fit(self, event):
        width, height = self.image.size
        scale = min(event.width / width, event.height / height)
        size = (max(1, int(width * scale)), max(1, int(height * scale)))
        self.photo = ImageTk.PhotoImage(self.image.resize(size, Image.LANCZOS))   # keep a reference for tkinter
        self.label.config(image=self.photo)


class QCReviewWindow:
    """Secondary window of MuReport, opened on one exam."""

    def __init__(self, parent, exam_id, runs, store, on_validated=None, drafts=None, on_redo=None, validated=None):
        """Opened through open_qc_review, which checks first that there is something to check.
        `runs`: (exam_id, segment, method, job, label) of each block shown: the exam's, then its prior exam's.
        `drafts`: the draft to fill back in for each run (None: none), already read; not given: read here.
        `validated`: the QC already validated on each run (None: none), already read; not given: read here.
        A block with a validated QC (and no newer draft) opens folded; the blocks still to check come first.
        `on_validated(exam_id)`: called after a validation if the user wants the report right away
        (the main window generates it: this window knows nothing of the report)."""
        self.exam_id = exam_id
        self.on_validated = on_validated
        self.on_redo = on_redo
        self.store = store
        self.author = getpass.getuser()
        self.started_at = datetime.now()
        self.blocks = []

        self.top = tk.Toplevel(parent, class_="QCReview", bg=BG)
        self.top.title(f"MuReport : Contrôle qualité ({exam_id})")
        self._style()
        self._build_header()
        # buttons and summary stay at the bottom, always visible; the blocks scroll above them
        self._build_actions()
        summary = self._summary_frame()
        scroll = ScrollFrame(self.top, BG)
        scroll.outer.pack(fill=tk.BOTH, expand=True)
        body = tk.Frame(scroll.inner, bg=BG, padx=12)
        body.pack(fill=tk.X)
        if drafts is None:
            drafts = [_latest_draft(store, e, s, m, j.job_id) for e, s, m, j, _ in runs]
        if validated is None:
            validated = [_latest_validated(store, e, s, m, j.job_id) for e, s, m, j, _ in runs]
        # a draft started after the validation is a QC being redone: the block opens on it, unfolded
        done = [v if v is not None and not (d is not None and v.validated_at and d.started_at > v.validated_at)
                else None for d, v in zip(drafts, validated)]
        order = sorted(range(len(runs)), key=lambda i: done[i] is not None)    # still to check first
        for i in order:
            block_exam_id, segment, method, job, label = runs[i]
            self.blocks.append(BlockForm(body, block_exam_id, segment, method, job,
                                         on_change=self._refresh_summary, on_copy=self._copy_into, label=label,
                                         on_redo=self._redo if on_redo is not None else None, validated=done[i]))
        self._fill_summary(summary)
        self.top.update_idletasks()
        fit_to_screen(self.top, max(self.top.winfo_reqwidth(), 900), body.winfo_reqheight() + 360)
        self._resume_drafts([drafts[i] if done[i] is None else None for i in order])
        self._refresh_summary()
        self._tick()

    def _style(self):
        self.top.option_add("*QCReview*Font", ("Helvetica", 10))
        style = ttk.Style()
        style.configure("QC.TRadiobutton", background=BG, font=("Helvetica", 10))
        style.configure("QC.TLabelframe", background=BG, bordercolor=PRIMARY)
        style.configure("QC.TLabelframe.Label", foreground=PRIMARY, background=BG, font=("Helvetica", 11, "bold"))
        for name, colour in (("QCDraft", ORANGE), ("QCShown", GREEN), ("QCRemoved", RED)):
            style.configure(f"{name}.TLabelframe", background=BG, bordercolor=colour)
            style.configure(f"{name}.TLabelframe.Label", foreground=colour, background=BG, font=("Helvetica", 11, "bold"))

    def _build_header(self):
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text="MuReport : Contrôle qualité", fg="white", bg=PRIMARY, font=("Helvetica", 13, "bold")).pack()
        info = tk.Frame(self.top, bg=BG, pady=6, padx=12)
        info.pack(fill=tk.X)
        tk.Label(info, text=f"Examen {self.exam_id}", bg=BG, fg=PRIMARY, font=("Helvetica", 12, "bold")).pack(side=tk.LEFT)
        tk.Label(info, text=f"   technicien : {self.author}", bg=BG, fg=GREY).pack(side=tk.LEFT)
        self._timer = tk.Label(info, text="", bg=BG, fg=PRIMARY, font=("Helvetica", 12, "bold"))
        self._timer.pack(side=tk.RIGHT)

    def _summary_frame(self):
        frame = tk.LabelFrame(self.top, text="  Ce que le rapport contiendra  ", bg="#eef2f7", fg=PRIMARY,
                              font=("Helvetica", 11, "bold"), bd=1, relief="solid", padx=10, pady=4)
        frame.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=(2, 6))
        return frame

    def _fill_summary(self, frame):
        self._summary_lines = [tk.Label(frame, text="", bg="#eef2f7", anchor="w") for _ in self.blocks]
        for label in self._summary_lines:
            label.pack(fill=tk.X)

    def _build_actions(self):
        actions = tk.Frame(self.top, bg=BG, pady=6)
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        self._validate_btn = tk.Button(actions, text="Valider le QC", bg=PRIMARY, fg="white", relief="flat",
                                       padx=18, pady=4, font=("Helvetica", 11, "bold"), command=self._validate)
        self._validate_btn.pack(side=tk.RIGHT)
        self._drafts_btn = tk.Button(actions, text="Enregistrer (reprendre plus tard)", bg=BUTTON, fg=PRIMARY,
                                     relief="flat", padx=12, pady=4, command=self._save_drafts)
        self._drafts_btn.pack(side=tk.RIGHT, padx=8)
        self._hint = tk.Label(actions, text="Chaque bloc rempli est enregistré comme un QC à part. "
                              "Un bloc sans QC validé ne paraît pas dans le rapport.", bg=BG, fg=GREY)
        self._hint.pack(side=tk.LEFT)
        self._busy = BusyLine(actions, BG, PRIMARY)   # shown in place of the hint while saving

    def _tick(self):
        if not self.top.winfo_exists():
            return
        elapsed = int((datetime.now() - self.started_at).total_seconds())
        self._timer.config(text=f"Temps : {elapsed // 60:02d}:{elapsed % 60:02d}")
        self.top.after(1000, self._tick)

    def _resume_drafts(self, drafts=None):
        """A draft left on the current run of a block is filled back in (the most recent one)."""
        if drafts is None:
            drafts = [_latest_draft(self.store, block.exam_id, block.segment, block.method, block.job.job_id)
                      for block in self.blocks]
        for block, draft in zip(self.blocks, drafts):
            if draft is not None:
                block.resume(draft)

    def _refresh_summary(self):
        """What the report will contain, from section_plan of what is entered."""
        if not hasattr(self, "_summary_lines"):
            return   # blocks notify while the window is still being built
        for block, label in zip(self.blocks, self._summary_lines):
            name = block.title
            if not block.touched() and block.validated is None:
                label.config(text=f"{name} : non contrôlé, section retirée", fg=RED)
            else:
                qc = block.validated if not block.touched() else block.to_qc(ReviewStatus.VALIDATED, self.author,
                                                                              self.started_at)
                plan = section_plan(qc)
                if plan.fate is SectionFate.SHOWN:
                    label.config(text=f"{name} : paraît", fg=GREEN)
                else:
                    reason = f" ({plan.reason})" if plan.reason else ""
                    label.config(text=f"{name} : section retirée, {MENTIONS[plan.mention]}{reason}", fg=RED)

    def _copy_into(self, target):
        """'Copier le QC du FF/T2': entries of the other block of the same segment, through copy_entries."""
        sources = [b for b in self.blocks if b is not target and b.segment == target.segment
                   and b.exam_id == target.exam_id]
        if not sources:
            messagebox.showinfo("Copier", "L'autre bloc de ce segment n'a pas de run : rien à copier.", parent=self.top)
            return
        source = sources[0]
        if target.folded:     # copying redoes the QC of this block: it is shown whole, so what is validated is seen
            target.unfold()
        entries = (source.validated if source.validated is not None and not source.touched()
                   else source.to_qc(ReviewStatus.DRAFT, self.author, self.started_at))
        copied = copy_entries(entries, target.to_qc(ReviewStatus.DRAFT, self.author, self.started_at))
        target.fill_from(copied, f"entrées copiées depuis {source.title} : à vérifier avant de valider")
        self._refresh_summary()

    def _redo(self, block):
        """'Corriger un swap': which side, then confirm. What is entered in the window is kept as drafts (taken
        back when the QC is reopened), then the window closes and the main window computes."""
        action = ask_swap_side(self.top, block.title)
        if action is None:
            return
        if not messagebox.askyesno(
                "Corriger un swap",
                f"{block.title} sera recalculé avec la correction choisie, dans un nouveau run "
                f"(l'ancien est conservé).\n\nCe qui est saisi dans cette fenêtre est enregistré en brouillon "
                f"et sera repris à la réouverture du Contrôle qualité.\nLe nouveau run de ce bloc sera à "
                f"contrôler une fois le calcul terminé.\n\nContinuer ?", parent=self.top):
            return
        drafts = [b.to_qc(ReviewStatus.DRAFT, self.author, self.started_at) for b in self._filled_blocks()]

        def work():
            for qc in drafts:
                self.store.save(qc)

        def done(result, error):
            self._saving(False)
            if error is not None:
                messagebox.showerror("Corriger un swap", f"Enregistrement des brouillons impossible, rien n'est "
                                     f"relancé :\n{error}", parent=self.top)
                return
            self.top.destroy()
            self.on_redo(block.job.job_id, action, block.title)
        self._saving(True)
        in_background(self.top, work, done)

    def _filled_blocks(self):
        return [block for block in self.blocks if block.touched()]

    def _save(self, qcs, done_message, offer_report=False):
        """Write the QCs in the background (large files on the network share); buttons and closing wait."""
        def work():
            for qc in qcs:
                self.store.save(qc)
        self._saving(True)
        in_background(self.top, work, lambda result, error: self._saved(error, done_message, offer_report))

    def _saving(self, on):
        """While the QCs are written: buttons off, the window can't be closed, a bar says it is writing."""
        state = "disabled" if on else "normal"
        self._validate_btn.config(state=state)
        self._drafts_btn.config(state=state)
        self.top.protocol("WM_DELETE_WINDOW", (lambda: None) if on else self.top.destroy)
        if on:
            self._hint.pack_forget()
            self._busy.frame.pack(side=tk.LEFT)
            self._busy.show("Enregistrement des QC, ne pas fermer la fenêtre...")
        else:
            self._busy.hide()
            self._busy.frame.pack_forget()
            self._hint.pack(side=tk.LEFT)

    def _saved(self, error, done_message, offer_report):
        self._saving(False)
        if error is not None:
            messagebox.showerror("QC", f"Enregistrement impossible :\n{error}", parent=self.top)
            return
        report_now = False
        if offer_report and self.on_validated is not None:
            report_now = messagebox.askyesno("QC", done_message + "\n\nGénérer le rapport maintenant ?", parent=self.top)
        else:
            messagebox.showinfo("QC", done_message, parent=self.top)
        self.top.destroy()
        if report_now:
            self.on_validated(self.exam_id)

    def _save_drafts(self):
        """Keep what is entered, unchecked, to finish later (design doc: Should)."""
        blocks = self._filled_blocks()
        if not blocks:
            messagebox.showinfo("QC", "Aucun bloc rempli : rien à enregistrer.", parent=self.top)
            return
        drafts = [block.to_qc(ReviewStatus.DRAFT, self.author, self.started_at) for block in blocks]
        self._save(drafts, f"{len(drafts)} brouillon(s) enregistré(s), à reprendre en rouvrant le contrôle qualité "
                           f"de l'examen {self.exam_id}. Un brouillon ne compte pas pour le rapport.")

    def _validate(self):
        """Check every filled block with check_complete; save them all only if none is missing anything."""
        now = datetime.now()
        duration_s = int((now - self.started_at).total_seconds())
        to_save, problems = [], []
        for block in self._filled_blocks():
            qc = block.to_qc(ReviewStatus.VALIDATED, self.author, self.started_at, now, duration_s)
            missing = [MISSING_FR.get(text, text) for text in check_complete(qc, GRADE_RULES)]
            if missing:
                problems.append(f"{block.title} :\n  - " + "\n  - ".join(missing))
            else:
                to_save.append(qc)
        if problems:
            messagebox.showwarning("QC incomplet", "Rien n'est enregistré. À compléter :\n\n" + "\n\n".join(problems),
                                   parent=self.top)
            return
        if not to_save:
            messagebox.showinfo("QC", "Aucun bloc rempli : rien à valider.", parent=self.top)
            return
        self._save(to_save, f"{len(to_save)} QC validé(s) pour l'examen {self.exam_id}.", offer_report=True)


SWAP_SIDES = [   # (button text, Dixon action); the patient's side, as in the sections' Correction (Dixon)
    ("Droite du patient\n(à gauche de l'image)", "swap-right"),
    ("Gauche du patient\n(à droite de l'image)", "swap-left"),
    ("Les deux côtés", "global-swap"),
]


def ask_swap_side(parent, title):
    """Small window: on which side of the patient is the swap? Returns the Dixon action, or None (closed)."""
    dialog = tk.Toplevel(parent, bg=BG)
    dialog.title("Corriger un swap")
    dialog.transient(parent)
    chosen = {}
    tk.Label(dialog, text=f"{title}\nOù est le swap ? (l'aperçu est en vue radiologique : la droite du patient "
             f"est à gauche de l'image)", bg=BG, fg=PRIMARY, justify="left", padx=12, pady=8).pack(fill=tk.X)
    buttons = tk.Frame(dialog, bg=BG, padx=12, pady=8)
    buttons.pack()
    for text, action in SWAP_SIDES:
        tk.Button(buttons, text=text, bg=BUTTON, fg=PRIMARY, relief="flat", padx=10, pady=4, width=22,
                  command=lambda action=action: (chosen.update(action=action), dialog.destroy())
                  ).pack(side=tk.LEFT, padx=4)
    tk.Button(dialog, text="Annuler", bg=BG, relief="flat", command=dialog.destroy).pack(pady=(0, 8))
    dialog.grab_set()
    dialog.wait_window()
    return chosen.get("action")


def _french_date(iso):
    """"2025-06-12" -> "12/06/2025" (unchanged if not in that form)."""
    parts = iso.split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else iso
