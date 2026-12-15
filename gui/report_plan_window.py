"""Report window: what the report of an exam will contain, shown before generating it.

For each block (thighs/legs x FF/T2): whether it can appear (its QC), whether it is kept, its doctor's note and
whether the chosen prior exam is compared. The user may leave blocks and notes out; that choice is kept per exam
(the next report is the same). "Générer le PDF" saves it, then the main window generates exactly that."""

import getpass
import tkinter as tk
from datetime import datetime
from tkinter import messagebox

from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
from adapters.storage.file_prior_exam_store import FilePriorExamStore
from adapters.storage.file_qc_review_store import FileQCReviewStore
from adapters.storage.file_report_choice_store import FileReportChoiceStore
from doctor_note_window import open_doctor_note_window
from runner.application.report_plan import plan_report
from runner.domain.blocks import BIOMARKERS
from runner.domain.report_plan import Availability, ReportChoice
from widgets import BusyLine, bring_back, in_background

PRIMARY = "#2c3e50"   # same colours as the other windows
BG = "#f5f6f8"
GREY = "#7a7f87"
GREEN = "#27ae60"
ORANGE = "#d35400"
RED = "#c0392b"

SEGMENT_NAMES = {"thighs": "Cuisses", "legs": "Jambes"}
WHY_NOT = {Availability.NOT_CHECKED: ("QC non fait : ne peut pas paraître (Contrôle qualité)", ORANGE),
           Availability.REJECTED: ("QC rejeté : retiré du rapport", RED),
           Availability.NO_RESULT: ("Pas de résultat pour ce bloc", GREY)}

_open_windows = {}   # exam_id -> its window while it is open: one window per exam


def open_report_plan_window(parent, exam_id, on_generate, *, qc_store=None, note_store=None, prior_store=None,
                            choice_store=None):
    """The report window of exam_id. on_generate(exam_id): called after "Générer le PDF" (the choice is saved)."""
    window = _open_windows.get(exam_id)
    if window is not None and window.top.winfo_exists():
        bring_back(window.top)
        return window
    window = ReportPlanWindow(parent, exam_id, on_generate,
                              qc_store if qc_store is not None else FileQCReviewStore(),
                              note_store if note_store is not None else FileDoctorNoteStore(),
                              prior_store if prior_store is not None else FilePriorExamStore(),
                              choice_store if choice_store is not None else FileReportChoiceStore())
    _open_windows[exam_id] = window
    return window


class PlanRow:
    """One block: can it appear, is it kept, its note (written from here too), the prior exam."""

    def __init__(self, parent, row, plan, prior_chosen, write_note):
        self.plan = plan
        available = plan.availability is Availability.SHOWN
        self.kept = tk.BooleanVar(value=plan.included)
        self.note = tk.BooleanVar(value=plan.note_included)
        title = f"{SEGMENT_NAMES[plan.segment]} {BIOMARKERS[plan.method]}"
        self.block_box = tk.Checkbutton(parent, text=title, variable=self.kept, bg=BG, anchor="w",
                                        font=("Helvetica", 11, "bold"), command=self._kept_changed,
                                        state="normal" if available else "disabled")
        self.block_box.grid(row=row, column=0, sticky="w", pady=3)
        if available:
            text, colour = f"run du {_run_date(plan.run_id)}, QC validé", GREEN
        else:
            text, colour = WHY_NOT[plan.availability]
        tk.Label(parent, text=text, bg=BG, fg=colour, anchor="w").grid(row=row, column=1, sticky="w", padx=12)
        tk.Button(parent, text="Modifier la note du médecin" if plan.has_note else "Écrire la note du médecin", bg="#e4e6e9", fg=PRIMARY,
                  relief="flat", padx=8, command=lambda: write_note((plan.segment, plan.method))).grid(
            row=row, column=2, sticky="w", padx=(12, 0))
        self.note_box = None
        if plan.has_note:
            self.note_box = tk.Checkbutton(parent, text="Mettre la note dans le rapport", variable=self.note, bg=BG, anchor="w")
            self.note_box.grid(row=row, column=3, sticky="w", padx=6)
            prior = ("comparé à l'examen antérieur" if plan.prior_shown
                     else "pas de comparaison : antérieur non calculé ou QC à faire")
            tk.Label(parent, text=prior, bg=BG, fg=GREEN if plan.prior_shown else GREY, anchor="w").grid(
                row=row, column=4, sticky="w", padx=12)
        self._kept_changed()

    def _kept_changed(self):
        """A block left out takes its note with it: the note box follows the block box."""
        if self.note_box is None:
            return
        left_out = self.plan.availability is Availability.SHOWN and not self.kept.get()
        self.note_box.config(state="disabled" if left_out else "normal")

    def left_out(self):
        """(block left out?, note left out?) by the user in this window."""
        block = self.plan.availability is Availability.SHOWN and not self.kept.get()
        return block, self.plan.has_note and not self.note.get()


class ReportPlanWindow:
    """Secondary window of MuReport, opened on one exam."""

    def __init__(self, parent, exam_id, on_generate, qc_store, note_store, prior_store, choice_store):
        self.exam_id, self.on_generate = exam_id, on_generate
        self.stores = dict(qc_store=qc_store, note_store=note_store, prior_store=prior_store, choice_store=choice_store)
        self.choice_store = choice_store
        self.rows, self.prior_chosen = [], False
        self.top = tk.Toplevel(parent, bg=BG)
        self.top.title(f"MuReport : Rapport ({exam_id})")
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text=f"Ce que contiendra le rapport de {exam_id}", fg="white", bg=PRIMARY,
                 font=("Helvetica", 13, "bold")).pack()

        actions = tk.Frame(self.top, bg=BG, pady=6)          # packed first: always visible at the bottom
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        self.generate_button = tk.Button(actions, text="Générer le PDF", bg=PRIMARY, fg="white", relief="flat",
                                         padx=18, pady=4, font=("Helvetica", 11, "bold"), command=self._generate)
        self.generate_button.pack(side=tk.RIGHT)
        self.generate_button.config(state="disabled")           # until the plan is read
        tk.Button(actions, text="Annuler", bg="#e4e6e9", fg=PRIMARY, relief="flat", padx=12, pady=4,
                  command=self.top.destroy).pack(side=tk.RIGHT, padx=8)
        tk.Label(actions, text="Ce choix est gardé pour cet examen : le prochain rapport sera le même.",
                 bg=BG, fg=GREY).pack(side=tk.LEFT)

        self.body = tk.Frame(self.top, bg=BG, padx=12, pady=10)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.reading = BusyLine(self.body, BG, GREY)
        self.reading.frame.pack(fill=tk.X)
        self.reading.show("Lecture des résultats et des QC...")
        self.status = tk.Label(self.body, text="", bg=BG, fg=PRIMARY, anchor="w")
        self.status.pack(fill=tk.X, pady=(0, 8))
        self.grid = tk.Frame(self.body, bg=BG)
        self.grid.pack(fill=tk.X)
        # the results are on the network share: read in the background, the window shows at once
        in_background(self.top, self._read_plan, self._show_plan)

    def _read_plan(self):
        return plan_report(self.exam_id, **self.stores), self.stores["prior_store"].load(self.exam_id)

    def _show_plan(self, result, error):
        self.reading.hide()
        if error is not None:
            self.status.config(text=f"Lecture impossible : {error}", fg=RED)
            return
        plans, prior = result
        self.prior_chosen = prior is not None
        self.status.config(fg=PRIMARY, text=f"Comparé à l'examen du {_french_date(prior.prior_date)} ({prior.prior_id})"
                           if prior else "Aucun examen antérieur choisi (bouton Antécédent)")
        self.rows = self._make_rows(plans)
        if any(p.availability is Availability.SHOWN for p in plans):
            self.generate_button.config(state="normal")
        else:
            tk.Label(self.body, text="Aucun bloc ne peut paraître : fais d'abord le Contrôle qualité.", bg=BG,
                     fg=RED, anchor="w").pack(fill=tk.X, pady=(8, 0))

    def _make_rows(self, plans):
        return [PlanRow(self.grid, row, plan, self.prior_chosen, self._write_note) for row, plan in enumerate(plans)]

    def _write_note(self, block):
        """The note window, on this block's tab; the rows are refreshed once a note is saved."""
        open_doctor_note_window(self.top, self.exam_id, self.stores["note_store"], self.stores["qc_store"],
                                block=block, on_saved=self.refresh_notes)

    def refresh_notes(self):
        """Read the notes again, keeping the boxes the user already changed here (nothing is saved before Générer).
        A new note comes in ticked."""
        if not self.top.winfo_exists():
            return
        ticked = {(r.plan.segment, r.plan.method): (r.kept.get(), r.note.get(), r.plan.has_note) for r in self.rows}
        self.generate_button.config(state="disabled")
        self.reading.show("Lecture des notes...")
        in_background(self.top, lambda: plan_report(self.exam_id, **self.stores),
                      lambda plans, error: self._show_notes(plans, error, ticked))

    def _show_notes(self, plans, error, ticked):
        self.reading.hide()
        self.generate_button.config(state="normal")
        if error is not None:
            messagebox.showerror("Rapport", f"Lecture impossible : {error}", parent=self.top)
            return
        for widget in self.grid.winfo_children():
            widget.destroy()
        self.rows = self._make_rows(plans)
        for row in self.rows:
            kept, note, had_note = ticked[(row.plan.segment, row.plan.method)]
            if row.plan.availability is Availability.SHOWN:
                row.kept.set(kept)
            if had_note and row.plan.has_note:
                row.note.set(note)
            row._kept_changed()

    def _generate(self):
        blocks, notes = [], []
        for row in self.rows:
            block_out, note_out = row.left_out()
            key = (row.plan.segment, row.plan.method)
            if block_out:
                blocks.append(key)
            if note_out:
                notes.append(key)
        kept = [r for r in self.rows if r.plan.availability is Availability.SHOWN and not r.left_out()[0]]
        if not kept:
            messagebox.showwarning("Rapport", "Garder au moins un bloc dans le rapport.", parent=self.top)
            return
        self.choice_store.save(ReportChoice(self.exam_id, tuple(blocks), tuple(notes), getpass.getuser(),
                                            datetime.now()))
        self.top.destroy()
        self.on_generate(self.exam_id)


def _run_date(job_id):
    """The date in a job_id <exam>-<YYYYMMDD>-<HHMMSS>-<4 characters>, as dd/mm/yyyy."""
    try:
        day = job_id.split("-")[-3]
        return f"{day[6:8]}/{day[4:6]}/{day[0:4]}"
    except (AttributeError, IndexError):
        return "?"


def _french_date(iso):
    """"2025-06-12" -> "12/06/2025"."""
    parts = iso.split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else iso
