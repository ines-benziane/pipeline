"""Prior exam window: choose the earlier exam of the same patient that the report compares this exam to.

Two doors open it (gui/mureport.py): before the Run ("Rechercher un antécédent", series from the sections), so one
Run computes everything; and at report time ("Antécédent", series from the runs), with "Calculer maintenant" for
what is missing. For each block of the current exam it shows what is left to do for the prior exam (prêt / QC à
faire / à calculer) and, for the blocks to compute, the prior exam's series found by their description, which the
user confirms or types. The choice is kept by the prior exam store; nothing is computed by this window."""

import getpass
import threading
from collections import Counter
import tkinter as tk
from datetime import datetime
from tkinter import messagebox

from adapters.pacs.pacs_exam_catalog import PacsExamCatalog
from adapters.storage.file_prior_exam_store import FilePriorExamStore
from adapters.storage.file_qc_review_store import FileQCReviewStore
from runner.application.prior_exam_checking import check_prior_exam
from runner.domain.blocks import BIOMARKERS
from runner.domain.prior_exam import BlockSeries, BlockState, PriorExamChoice, SeriesProblem
from runner.parsing import parse_series
from widgets import bring_back

PRIMARY = "#2c3e50"   # same colours as the other windows
BG = "#f5f6f8"
GREY = "#7a7f87"
BUTTON = "#e4e6e9"
GREEN = "#27ae60"
ORANGE = "#d35400"

SEGMENT_NAMES = {"thighs": "Cuisses", "legs": "Jambes"}
STATES = {BlockState.READY: ("Prêt : déjà calculé et contrôlé, rien à refaire", GREEN),
          BlockState.QC_TO_DO: ("Déjà calculé : seulement son QC à faire", ORANGE),
          BlockState.NOT_COMPUTED: ("À calculer", PRIMARY)}
PROBLEMS = {SeriesProblem.MISSING: "Séries introuvables dans l'examen antérieur : à saisir (voir la liste).",
            SeriesProblem.AMBIGUOUS: "Plusieurs séries possibles dans l'examen antérieur : à choisir (voir la liste)."}

_open_windows = {}   # exam_id -> its window while it is open: one window per exam


NO_BLOCK_BEFORE_RUN = ("Aucun bloc dans les sections : remplis au moins une section (Method, Acquisition ID, "
                       "Series). Pour un examen déjà calculé, utilise le bouton « Antécédent » en bas.")
NO_BLOCK_AFTER_RUN = "Aucun résultat récent pour cet examen : lance d'abord son calcul (Run)."


def open_prior_exam_window(parent, exam_id, current, *, catalog=None, qc_store=None, prior_store=None,
                           on_compute=None, on_saved=None):
    """The prior exam window of exam_id, opened at once: the PACS is searched in the background (it takes a few
    seconds) and the window says so meanwhile. None when the current exam has no block to compare.
    current: {(segment, method): BlockSeries} of the current exam (sections before the Run, runs afterwards).
    on_compute(exam_id): given at report time only; offered after saving when blocks are left to compute.
    on_saved(choice): called once the choice is saved (the main window shows it under the sections)."""
    window = _open_windows.get(exam_id)
    if window is not None and window.top.winfo_exists():
        bring_back(window.top)
        return window
    if not current:
        message = NO_BLOCK_AFTER_RUN if on_compute is not None else NO_BLOCK_BEFORE_RUN   # door 2 / door 1
        messagebox.showinfo("Antécédent", message, parent=parent)
        return None
    catalog = _CachedCatalog(catalog if catalog is not None else PacsExamCatalog())
    window = PriorExamWindow(parent, exam_id, current, catalog,
                             qc_store if qc_store is not None else FileQCReviewStore(),
                             prior_store if prior_store is not None else FilePriorExamStore(), on_compute, on_saved)
    _open_windows[exam_id] = window
    return window


class BlockRow:
    """One block of the current exam: what is left to do for the prior exam, and its series when to compute."""

    def __init__(self, parent, row, check):
        self.check = check
        self.series = tk.StringVar()
        self.seg_series = tk.StringVar()
        self.series_entry = None        # the Series box, when the block is to compute
        title = f"{SEGMENT_NAMES[check.segment]} {BIOMARKERS[check.method]}"
        tk.Label(parent, text=title, bg=BG, fg=PRIMARY, font=("Helvetica", 11, "bold"), anchor="w").grid(
            row=row, column=0, sticky="nw", padx=(0, 12), pady=4)
        text, colour = STATES[check.state]
        cell = tk.Frame(parent, bg=BG)
        cell.grid(row=row, column=1, sticky="w", pady=4)
        tk.Label(cell, text=text, bg=BG, fg=colour, anchor="w").pack(anchor="w")
        if check.state is not BlockState.NOT_COMPUTED:
            return
        entries = tk.Frame(cell, bg=BG)
        entries.pack(anchor="w")
        tk.Label(entries, text="Series", bg=BG).pack(side=tk.LEFT)
        self.series_entry = _entry(entries, self.series)
        self.series_entry.pack(side=tk.LEFT, padx=(4, 12))
        if check.method != "dixon3pt":          # a T2 needs the Dixon of the same segment for its segmentation
            tk.Label(entries, text="Segmentation series", bg=BG).pack(side=tk.LEFT)
            _entry(entries, self.seg_series).pack(side=tk.LEFT, padx=(4, 0))
        if check.proposed is not None:
            self.series.set(",".join(map(str, check.proposed.series)))
            self.seg_series.set(",".join(map(str, check.proposed.seg_series)))
        if check.problem is not None:
            tk.Label(cell, text=PROBLEMS[check.problem], bg=BG, fg=ORANGE, anchor="w").pack(anchor="w")

    def block_series(self):
        """The series typed for a block to compute; None if the block is not to compute or left empty.
        Raises ValueError on a malformed entry (e.g. "21,a")."""
        if self.check.state is not BlockState.NOT_COMPUTED or not self.series.get().strip():
            return None
        series = parse_series(self.series.get().strip())
        seg_series = parse_series(self.seg_series.get().strip()) or []
        return BlockSeries(tuple(series), tuple(seg_series))


class PriorExamWindow:
    """Secondary window of MuReport, opened on one exam."""

    def __init__(self, parent, exam_id, current, catalog, qc_store, prior_store, on_compute=None, on_saved=None):
        self.exam_id, self.current, self.related = exam_id, current, []
        self.catalog, self.qc_store, self.prior_store = catalog, qc_store, prior_store
        self.on_compute, self.on_saved = on_compute, on_saved
        self.saved = prior_store.load(exam_id)
        self.rows = []
        self.top = tk.Toplevel(parent, bg=BG)
        self.top.title(f"MuReport · Examen antérieur · {exam_id}")
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text=f"Examen antérieur de {exam_id}", fg="white", bg=PRIMARY,
                 font=("Helvetica", 13, "bold")).pack()

        actions = tk.Frame(self.top, bg=BG, pady=6)          # packed first: always visible at the bottom
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        tk.Button(actions, text="Enregistrer le choix", bg=PRIMARY, fg="white", relief="flat", padx=18, pady=4,
                  font=("Helvetica", 11, "bold"), command=self._save).pack(side=tk.RIGHT)
        tk.Label(actions, text="Un seul examen antérieur : c'est lui que le rapport compare. Un bloc déjà calculé "
                 "n'est jamais recalculé.", bg=BG, fg=GREY).pack(side=tk.LEFT)

        body = tk.Frame(self.top, bg=BG, padx=12, pady=10)
        body.pack(fill=tk.BOTH, expand=True)
        tk.Label(body, text="Examens antérieurs du patient (PACS)", bg=BG, fg=PRIMARY, anchor="w").pack(fill=tk.X)
        self.searching = tk.Label(body, text="Recherche des examens antérieurs au PACS...", bg=BG, fg=ORANGE,
                                  anchor="w")
        self.searching.pack(fill=tk.X)
        self.exams = tk.Frame(body, bg=BG)
        self.exams.pack(fill=tk.X)
        self.choice = tk.StringVar(value=self.saved.prior_id if self.saved else "")
        self.blocks = tk.Frame(body, bg=BG, pady=10)
        self.blocks.pack(fill=tk.X)
        self.prior_list = tk.Label(body, text="", bg=BG, fg=GREY, justify="left", anchor="w", font=("Courier", 10))
        self.prior_list.pack(fill=tk.X)
        _in_background(self.top, lambda: self.catalog.find_prior_exams(exam_id), self._show_exams)

    def _show_exams(self, related, error):
        """The prior exams found at the PACS (back on the Tk thread), or why there are none."""
        self.searching.config(text="")
        if error is not None or not related:
            text = (f"Recherche au PACS impossible :\n{error}" if error is not None
                    else f"Aucun examen antérieur trouvé au PACS pour le patient de {self.exam_id}.")
            (messagebox.showerror if error is not None else messagebox.showinfo)("Antécédent", text, parent=self.top)
            self.top.destroy()
            return
        self.related = related
        for exam in related:
            mark = "   (choix actuel)" if self.saved and exam.exam_id == self.saved.prior_id else ""
            tk.Radiobutton(self.exams, text=f"{_french_date(exam.exam_date)} · {exam.description or 'sans description'}"
                           f" · {exam.exam_id}{mark}", variable=self.choice, value=exam.exam_id, bg=BG,
                           anchor="w", command=self._show_blocks).pack(fill=tk.X)
        if self.choice.get():
            self._show_blocks()

    def _show_blocks(self):
        """What is left to do for the selected exam, block by block. Both exams' series are asked to the PACS in
        the background (the current exam's only once per window)."""
        for child in self.blocks.winfo_children():
            child.destroy()
        self.rows = []
        self.prior_list.config(text="")
        prior_id = self.choice.get()
        self.searching.config(text="Recherche des séries au PACS...")

        def work():
            return (check_prior_exam(self.exam_id, self.current, prior_id, self.catalog, self.qc_store),
                    self.catalog.show_series(prior_id))
        _in_background(self.top, work, lambda result, error: self._fill_blocks(prior_id, result, error))

    def _fill_blocks(self, prior_id, result, error):
        if prior_id != self.choice.get():
            return                      # another exam was clicked meanwhile: its own answer will fill the blocks
        self.searching.config(text="")
        if error is not None:
            messagebox.showerror("Antécédent", f"Recherche au PACS impossible :\n{error}", parent=self.top)
            return
        checks, prior_series = result
        for row, check in enumerate(checks):
            self.rows.append(BlockRow(self.blocks, row, check))
        if self.saved and self.saved.prior_id == prior_id:          # series confirmed earlier: shown again
            for block_row in self.rows:
                kept = self.saved.prior_series.get((block_row.check.segment, block_row.check.method))
                if kept is not None:
                    block_row.series.set(",".join(map(str, kept.series)))
                    block_row.seg_series.set(",".join(map(str, kept.seg_series)))
        if any(r.check.state is BlockState.NOT_COMPUTED for r in self.rows):
            counts = Counter(s.series_id for s in prior_series)
            self.prior_list.config(text="Séries de l'examen antérieur :\n" + "\n".join(
                f"  {s.series_id:>4}  {s.description}" + ("   (plusieurs études, inutilisable)" if counts[s.series_id] > 1 else "")
                for s in prior_series))
        else:
            self.prior_list.config(text="")
        self._focus_first_empty()

    def _focus_first_empty(self):
        """Give the window the keyboard (xpra may leave it to the main window) and put the cursor in the first
        series box left empty, if any."""
        self.top.focus_force()
        entry = self._first_empty_entry()
        if entry is not None:
            entry.focus_set()

    def _first_empty_entry(self):
        return next((row.series_entry for row in self.rows if row.series_entry is not None and not row.series.get()),
                    None)

    def _save(self):
        prior_id = self.choice.get()
        if not prior_id:
            messagebox.showwarning("Antécédent", "Choisis un examen antérieur.", parent=self.top)
            return
        prior_series, skipped = {}, []      # blocks to compute, with their series / left without series
        for row in self.rows:
            block = (row.check.segment, row.check.method)
            try:
                series = row.block_series()
            except ValueError:
                messagebox.showwarning("Antécédent", "Séries mal écrites : des numéros séparés par des virgules, "
                                       "par exemple 21,22.", parent=self.top)
                return
            if series is not None:
                prior_series[block] = series
            elif row.check.state is BlockState.NOT_COMPUTED:
                skipped.append(block)
        prior_date = next(e.exam_date for e in self.related if e.exam_id == prior_id)
        self.saved = PriorExamChoice(self.exam_id, prior_id, prior_date, prior_series, getpass.getuser(),
                                     datetime.now())
        self.prior_store.save(self.saved)
        if self.on_saved is not None:
            self.on_saved(self.saved)
        message = f"Examen antérieur du {_french_date(prior_date)} enregistré pour {self.exam_id}."
        if skipped:
            message += "\nSans séries, non calculés (ne paraîtront pas) : " + ", ".join(
                f"{SEGMENT_NAMES[s]} {BIOMARKERS[m]}" for s, m in skipped)
        if not self.top.winfo_exists():
            return          # MuReport was closed meanwhile: the choice is saved, nobody left to tell
        try:
            if prior_series and self.on_compute is not None:
                if messagebox.askyesno("Antécédent", message + "\n\nCalculer maintenant les blocs manquants ?",
                                       parent=self.top):
                    self.top.destroy()
                    self.on_compute(self.exam_id)
                    return
            else:
                if prior_series:
                    message += "\nLes blocs manquants seront calculés au prochain Run."
                messagebox.showinfo("Antécédent", message, parent=self.top)
            self.top.destroy()
        except tk.TclError:
            pass            # the window or MuReport closed while the message was opening: the choice is saved


class _CachedCatalog:
    """The PACS catalog, each exam's series asked once per window (clicking several prior exams asks the current
    exam's series again otherwise)."""

    def __init__(self, catalog):
        self.catalog = catalog
        self._series = {}

    def find_prior_exams(self, exam_id):
        return self.catalog.find_prior_exams(exam_id)

    def show_series(self, exam_id):
        if exam_id not in self._series:
            self._series[exam_id] = self.catalog.show_series(exam_id)
        return self._series[exam_id]


def _in_background(top, work, done):
    """Run work() in a thread (a PACS search takes seconds: MuReport must not freeze), then done(result, error)
    back on the Tk thread. Nothing is called if the window was closed meanwhile."""
    box = {}

    def target():
        try:
            box["result"] = work()
        except Exception as error:      # shown to the user by done(); not raised in a thread where nobody sees it
            box["error"] = error
    thread = threading.Thread(target=target, daemon=True)
    thread.start()

    def poll():
        if not top.winfo_exists():
            return
        if thread.is_alive():
            top.after(100, poll)
            return
        done(box.get("result"), box.get("error"))
    top.after(100, poll)


def _entry(parent, variable):
    """A series box that takes the keyboard when clicked, even when xpra left the focus to the main window."""
    entry = tk.Entry(parent, textvariable=variable, width=12)
    entry.bind("<Button-1>", lambda event: (event.widget.focus_force(), None)[1])
    return entry


def _french_date(iso):
    """"2025-06-12" -> "12/06/2025" (unchanged if not in that form)."""
    parts = iso.split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else iso
