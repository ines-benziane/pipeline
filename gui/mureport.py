"""
gui/mureport.py
Mureport main window.
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from runner import methods_registry
from methods.dixon3pt import Dixon3ptMethod
from methods.t2map_3exp import T2Map3ExpMethod

from sections import SectionForm
from session import ReportSession
from widgets import BusyLine, ScrollFrame, fit_to_screen, in_background, make_shadow_button
from qc_review_window import open_qc_review
from doctor_note_window import open_doctor_note_window
from prior_exam_window import open_prior_exam_window
from report_plan_window import open_report_plan_window
from exam_search_window import complete_exam_id, open_exam_search
from adapters.storage.file_job_store import FileJobStore
from adapters.storage.file_qc_review_store import FileQCReviewStore
from runner.application.prior_exam_checking import current_series_from_runs
from runner.application.redo_from_qc import redo_from_qc
from adapters.images.image_sources import image_source_for
from runner.domain.prior_exam import BlockSeries


methods_registry.register(Dixon3ptMethod)
methods_registry.register(T2Map3ExpMethod)

PRIMARY = "#2c3e50"
BG = "#f5f6f8"

class MainApp():
    """Builds the window, wires user actions to a ReportSession, reflects its callbacks."""

    def __init__(self):
        #Create main window
        self.root = tk.Tk()
        style = ttk.Style()
        style.theme_use("clam")
        self.root.configure(bg=BG)
        style.configure("TLabelframe", background=BG, bordercolor=PRIMARY)
        style.configure("TLabelframe.Label", foreground=PRIMARY, font=("Helvetica", 12, "bold"))
        style.configure("Accent.Horizontal.TProgressbar", background=PRIMARY, troughcolor=BG)
        style.configure("Running.TLabelframe", background=BG, bordercolor="#0589c2")
        style.configure("Running.TLabelframe.Label", foreground="#0589c2", font=("Helvetica", 12, "bold"))
        style.configure("Done.TLabelframe", background=BG, bordercolor="#27ae60")
        style.configure("Done.TLabelframe.Label", foreground="#27ae60", font=("Helvetica", 12, "bold"))
        style.configure("Error.TLabelframe", background=BG, bordercolor="#c0392b")
        style.configure("Error.TLabelframe.Label", foreground="#c0392b", font=("Helvetica", 12, "bold"))
        self.root.title("MuReport")
        fit_to_screen(self.root, 1900, 1000)
        self.root.resizable(True, True)
        self.sections = []
        self._prior_running = False   # True while door 2 computes a prior exam (its outcome goes to the bottom status)
        # one QC store for every window: the results files it has read stay in memory (they are large, on the share)
        self.qc_store = FileQCReviewStore()

        self._closed = False   # True once the window is closed: what the background threads send back is dropped
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.session = ReportSession(
            on_progress=self._set_status,
            on_section_status=lambda section, status: self._later(section.set_status, status),
            on_done=lambda error: self._later(self._finish, error),
            on_report_done=lambda error, pdf_path: self._later(self._finish_report, error, pdf_path),
        )

        self.root.option_add("*Font", ("Helvetica", 14))
        ttk.Style().configure(".", font=("Helvetica", 14))

        self._build_header()
        # Run, report and their messages stay at the bottom, always visible; the sections scroll above them
        self.footer = tk.Frame(self.root, bg=BG)
        self.footer.pack(side=tk.BOTTOM, fill=tk.X)
        self._scroll = scroll = ScrollFrame(self.root, BG, horizontal=True)
        scroll.outer.pack(fill=tk.BOTH, expand=True)
        self.sections_frame = tk.Frame(scroll.inner, bg=BG)
        self.sections_frame.pack(fill=tk.X)
        self._add_section()
        sections_actions = tk.Frame(scroll.inner, bg=BG)
        sections_actions.pack(pady=(0, 6))
        self._add_section_btn = tk.Button(
            sections_actions, text="+ Ajouter une section",
            command=self._add_section,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        )
        self._add_section_btn.pack(side=tk.LEFT)
        # door 1: choose the prior exam before the Run, so that one Run computes it too
        tk.Button(
            sections_actions, text="Antécédent (avant le Run)", command=self._on_prior_exam_before_run,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._build_footer()

    def _build_header(self):
        """Create and place widgets in the window."""

        #Header
        header = tk.Frame(self.root, bg="#2c3e50", pady=8)
        header.pack(fill=tk.X)
        tk.Label(
            header,
            text="MuReport",
            fg="white", bg="#2c3e50",
            font=("Helvetica", 13, "bold"),
        ).pack()

    def _add_section(self):
        """Create a new SectionForm inside sections_frame and track it. It starts with the Exam ID and the Output
        directory of the previous section: the sections of one Run are usually on the same exam."""
        section = SectionForm(
            parent=self.sections_frame, on_delete=self._remove_section,
            default_name=f"Section {len(self.sections) + 1}",
        )
        if self.sections:
            copy_exam_and_output(self.sections[-1], section)
        self.sections.append(section)
        if len(self.sections) > 1:      # show the new section, even below the bottom of the window
            self.root.after_idle(lambda: self._scroll.canvas.yview_moveto(1.0))

    def _remove_section(self, section):
        """Destroy a section's widgets and stop tracking it. Always keep at least one."""
        if len(self.sections) <= 1:
            self._set_status("Il faut garder au moins une section.")
            return
        section.wrapper.destroy()
        self.sections.remove(section)

    def _build_footer(self):
        prog_frame = tk.Frame(self.footer)
        prog_frame.pack(fill=tk.X, padx=10, pady=(4, 2))
        self._progress = ttk.Progressbar(
            prog_frame, mode="indeterminate", maximum=100,
            style="Accent.Horizontal.TProgressbar",
        )
        self._progress.pack(fill=tk.X)

        self._status_var = tk.StringVar(value="Prêt.")
        tk.Label(self.footer, textvariable=self._status_var, anchor="w").pack(fill=tk.X, padx=10, pady=(0, 6))

        run_container, self._run_btn = make_shadow_button(
            self.footer, "Run", self._on_manage,
            bg=PRIMARY, fg="white", active_bg="#1a252f", width=22,
        )
        run_container.pack(pady=(0, 8))

        report_frame = tk.Frame(self.footer, bg=BG)
        report_frame.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Label(report_frame, text="Exam ID (QC, note, rapport)", bg=BG).pack(side=tk.LEFT)
        self._exam_id_entry = tk.Entry(report_frame, width=15)
        self._exam_id_entry.pack(side=tk.LEFT, padx=(6, 4))
        tk.Button(
            report_frame, text="Rechercher", command=self._search_review_exam,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT, padx=(0, 12))
        # only the start of the Exam ID typed ("CL2WH"): completed from the PACS when the field is left
        for event in ("<FocusOut>", "<Return>"):
            self._exam_id_entry.bind(event, lambda event: self._complete_review_exam_id(), add="+")
        tk.Label(report_frame, text="Dossier du rapport", bg=BG).pack(side=tk.LEFT)
        self._report_dir_entry = tk.Entry(report_frame, width=40)
        self._report_dir_entry.pack(side=tk.LEFT, padx=(6, 4))
        tk.Button(
            report_frame, text="Parcourir", command=self._browse_report_dir,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT)
        tk.Label(report_frame, text="Langue", bg=BG).pack(side=tk.LEFT, padx=(12, 0))
        self._report_lang = ttk.Combobox(report_frame, values=["fr", "en"], width=4, state="readonly")
        self._report_lang.set("fr")     # French by default, English on demand
        self._report_lang.pack(side=tk.LEFT, padx=(6, 0))
        # review of the exam typed above: on a row of its own, always visible whatever the window width
        review_frame = tk.Frame(self.footer, bg=BG)
        review_frame.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Button(
            review_frame, text="Contrôle qualité", command=self._on_qc_review,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT)
        tk.Button(
            review_frame, text="Note du médecin", command=self._on_doctor_note,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT, padx=(8, 0))
        # door 2: choose (or change) the prior exam at report time, and compute what it misses
        tk.Button(
            review_frame, text="Antécédent", command=self._on_prior_exam_at_report,
            bg="#e4e6e9", fg=PRIMARY, relief="flat",
        ).pack(side=tk.LEFT, padx=(8, 0))

        report_container, self._report_btn = make_shadow_button(
            self.footer, "Générer le rapport", self._on_generate_report,
            bg=PRIMARY, fg="white", active_bg="#1a252f", width=22,
        )
        report_container.pack(pady=(0, 4))
        # long work of the bottom part (report, prior exam): its own moving bar, next to its message
        self._review_busy = BusyLine(self.footer, BG, PRIMARY, style="Accent.Horizontal.TProgressbar")
        self._review_busy.frame.pack(fill=tk.X, padx=10)
        # messages of the bottom part (QC, doctor's note, report) appear here, next to the fields they are about
        self._review_status_var = tk.StringVar(value="")
        tk.Label(self.footer, textvariable=self._review_status_var, anchor="w", bg=BG).pack(fill=tk.X, padx=10, pady=(0, 6))

    def _later(self, func, *args):
        """Call func(*args) on the Tk thread (from a background thread too). Nothing once the window is closed:
        a Run or a report still finishing would otherwise show its message in a window that no longer exists."""
        if self._closed:
            return
        try:
            self.root.after(0, lambda: None if self._closed else func(*args))
        except (RuntimeError, tk.TclError):     # window destroyed between the test and the call
            pass

    def _busy(self):
        """True while a Run, a report, a prior exam or a swap correction is being computed (Run button off)."""
        return str(self._run_btn["state"]) == "disabled"

    def _on_close(self):
        """The window's cross: if something is being computed, say it will be interrupted and ask first."""
        if self._busy() and not messagebox.askyesno(
                "Fermer MuReport", "Un calcul est en cours (Run, rapport ou correction).\n"
                "Fermer MuReport l'interrompt : il faudra le relancer.\n\nFermer quand même ?", parent=self.root):
            return
        self._closed = True
        self.root.destroy()

    def _set_status(self, text: str):
        """Update the status label of the sections and Run (thread-safe)."""
        self._later(self._status_var.set, text)

    def _set_review_status(self, text: str):
        """Update the status label of the bottom part: QC, doctor's note, report (thread-safe)."""
        self._later(self._review_status_var.set, text)

    def _review_exam_id(self):
        """The exam of the bottom part: the Exam ID typed there, else the one all the sections share
        (then written in the field, so it is visible); "" if there is none."""
        exam_id = self._exam_id_entry.get().strip()
        if not exam_id:
            exam_id = self.session.shared_exam_id(self.sections) or ""
            self._exam_id_entry.insert(0, exam_id)
        return exam_id

    def _complete_review_exam_id(self):
        from adapters.pacs.pacs_exam_catalog import PacsExamCatalog
        complete_exam_id(self.root, "review", self._exam_id_entry, PacsExamCatalog(), self._set_review_status)

    def _search_review_exam(self):
        """Exam ID of the bottom part not known in full: search the PACS; the line used fills the field."""
        from adapters.pacs.pacs_exam_catalog import PacsExamCatalog

        def chosen(exam_id):
            self._exam_id_entry.delete(0, tk.END)
            self._exam_id_entry.insert(0, exam_id)
        open_exam_search(self.root, "review", PacsExamCatalog(), chosen)

    def _browse_report_dir(self):
        """Open a folder picker and fill the report output directory field."""
        path = filedialog.askdirectory()
        if path:
            self._report_dir_entry.delete(0, tk.END)
            self._report_dir_entry.insert(0, path)

    def _on_qc_review(self):
        """Open the QC window on the exam of the bottom part (no section needed)."""
        exam_id = self._review_exam_id()
        if not exam_id:
            self._set_review_status("Champ manquant : Exam ID (QC, note, rapport)")
            return
        self._set_review_status("")
        open_qc_review(self.root, exam_id, store=self.qc_store, busy=self._review_busy,
                       on_validated=lambda exam_id: self._on_generate_report(after_qc=True), on_redo=self._redo_block)

    def _redo_block(self, job_id, action, title):
        """'Corriger un swap' in the QC: the block's finished run is computed again with the correction
        (redo_from_qc, in the background). The QC of the new run is done by reopening Contrôle qualité."""
        for button in (self._run_btn, self._add_section_btn, self._report_btn):
            button.config(state="disabled")
        self._set_review_status("")
        self._review_busy.show(f"{title} : nouveau calcul avec le swap en cours, ne pas fermer MuReport...")

        def done(result, error):
            self._review_busy.hide()
            for button in (self._run_btn, self._add_section_btn, self._report_btn):
                button.config(state="normal")
            if error is not None:
                self._set_review_status("Erreur, voir le message")
                messagebox.showerror("Corriger un swap", f"{title} :\n{type(error).__name__}: {error}",
                                     parent=self.root)
                return
            self._set_review_status(f"{title} recalculé : à contrôler dans Contrôle qualité.")
            messagebox.showinfo("Corriger un swap", f"{title} est recalculé.\nCliquer sur Contrôle qualité pour "
                                "contrôler le nouveau run.", parent=self.root)

        in_background(self.root, lambda: redo_from_qc(job_id, action, image_source_for, FileJobStore()), done)

    def _on_doctor_note(self):
        """Open the doctor's note window on the exam of the bottom part."""
        exam_id = self._review_exam_id()
        if not exam_id:
            self._set_review_status("Champ manquant : Exam ID (QC, note, rapport)")
            return
        self._set_review_status("")
        open_doctor_note_window(self.root, exam_id, qc_store=self.qc_store)

    def _on_prior_exam_before_run(self):
        """Door 1: prior exam of the exam of the sections; the current exam's series are those of the sections."""
        exam_id = self.session.shared_exam_id(self.sections)
        if not exam_id:
            self._set_status("Antécédent : toutes les sections doivent avoir le même Exam ID.")
            return
        self._set_status("")
        open_prior_exam_window(self.root, exam_id, self._series_of_sections(), qc_store=self.qc_store,
                               on_saved=lambda choice: self._show_prior_lines())

    def _show_prior_lines(self):
        """Under each section, what the prior exam chosen for the sections' exam needs for that block."""
        exam_id = self.session.shared_exam_id(self.sections)
        choice = self.session.prior_store.load(exam_id) if exam_id else None
        qc_store = self.qc_store
        for section in self.sections:
            block = section.block()
            if choice is None or block is None:
                section.show_prior_line("")
                continue
            prior = f"Antérieur du {_french_date(choice.prior_date)} ({choice.prior_id})"
            if block in choice.prior_series:
                series = choice.prior_series[block]
                seg = f", segmentation {_numbers(series.seg_series)}" if series.seg_series else ""
                section.show_prior_line(f"{prior} : séries {_numbers(series.series)}{seg}, calculé au prochain Run")
            elif qc_store.report_run_id(choice.prior_id, *block) is not None:
                section.show_prior_line(f"{prior} : déjà calculé, rien à refaire")
            else:
                section.show_prior_line(f"{prior} : sans séries, non calculé (ne paraîtra pas)")

    def _series_of_sections(self):
        """{(segment, method): BlockSeries} of the sections whose method, acquisition and series are filled."""
        current = {}
        for section in self.sections:
            try:
                kwargs = section.to_kwargs()
                method = kwargs["method"][0]
                segment = next(iter(next(iter(kwargs["acquisition_id"].values()))))
            except Exception:       # a section not filled yet (or malformed): it has no block to compare
                continue
            if method and segment and kwargs["series"]:
                current[(segment, method)] = BlockSeries(tuple(kwargs["series"]), tuple(kwargs["seg_series"] or ()))
        return current

    def _on_prior_exam_at_report(self):
        """Door 2: prior exam of the exam of the bottom part; the current exam's series are those of its runs."""
        exam_id = self._review_exam_id()
        if not exam_id:
            self._set_review_status("Champ manquant : Exam ID (QC, note, rapport)")
            return
        self._set_review_status("")
        current = current_series_from_runs(exam_id, self.qc_store, FileJobStore())
        open_prior_exam_window(self.root, exam_id, current, qc_store=self.qc_store, on_compute=self._compute_prior_exam)

    def _compute_prior_exam(self, exam_id):
        """Compute, after door 2, the blocks of the chosen prior exam without results. Their QC images go to the
        Report output directory (else the first section's Output directory)."""
        output_dir = self._report_dir_entry.get().strip() or self.sections[0].output_dir_entry.get().strip()
        if not output_dir:
            self._set_review_status("Champ manquant : Dossier du rapport (où vont les images de QC de l'antérieur)")
            messagebox.showwarning("Antécédent", "Remplir Dossier du rapport, puis cliquer à nouveau sur Antécédent : "
                                   "le choix est gardé.", parent=self.root)
            return
        self._prior_running = True
        self._run_btn.config(state="disabled")
        self._add_section_btn.config(state="disabled")
        self._report_btn.config(state="disabled")
        self._set_review_status("")
        self._review_busy.show(f"Calcul de l'antérieur de {exam_id} en cours, ne pas fermer MuReport...")
        self.session.run_prior_exam(exam_id, output_dir)

    def _on_manage(self):
        """Validate every section (main thread), then run them all via the session."""
        error = self.session.validate_all(self.sections)
        if error:
            self._set_status(error)
            return

        self._run_btn.config(state="disabled")
        self._add_section_btn.config(state="disabled")
        self._progress.start()
        self.session.run_all(self.sections)

    def _finish(self, error):
        """Runs back on the main thread: stop progress, re-enable buttons, report the outcome."""
        self._progress.stop()
        self._review_busy.hide()
        self._run_btn.config(state="normal")
        self._add_section_btn.config(state="normal")
        prior_only, self._prior_running = getattr(self, "_prior_running", False), False
        if error:
            (self._set_review_status if prior_only else self._set_status)("Erreur, voir le message")
            messagebox.showerror("Erreur", error, parent=self.root)
        elif prior_only:
            self._report_btn.config(state="normal")
            self._set_review_status("Antérieur calculé : à contrôler dans Contrôle qualité, puis générer le rapport.")
        else:
            self._set_status("Toutes les sections sont terminées.")
            self._show_prior_lines()      # blocks of the prior exam computed by this Run: now "déjà calculé"
            self._report_btn.config(state="normal")
            exam_id = self.session.shared_exam_id(self.sections)
            if exam_id:     # sections on different exams: the field is left as typed
                self._exam_id_entry.delete(0, tk.END)
                self._exam_id_entry.insert(0, exam_id)

    def _on_generate_report(self, after_qc=False):
        """Validate exam_id + report dir, then show what the report will contain; the user generates it there."""
        exam_id = self._review_exam_id()
        report_dir = self._report_dir_entry.get().strip()
        missing = [name for name, value in [("Exam ID", exam_id), ("Dossier du rapport", report_dir)] if not value]
        if missing:     # also reached right after a QC validation: a dialog, the status bar is easy to miss
            self._set_review_status("Champ manquant : " + ", ".join(missing))
            saved = "\nLe QC qui vient d'être validé est enregistré." if after_qc else ""
            messagebox.showwarning("Rapport", "Remplir " + " et ".join(missing) + ", puis cliquer sur Générer le rapport."
                                   + saved, parent=self.root)
            return
        open_report_plan_window(self.root, exam_id, lambda exam_id: self._start_report(exam_id, report_dir),
                                qc_store=self.qc_store)

    def _start_report(self, exam_id, report_dir):
        """Generate the report in the background (session); _finish_report shows the outcome."""
        self._report_btn.config(state="disabled")
        self._run_btn.config(state="disabled")
        self._add_section_btn.config(state="disabled")
        self._set_review_status("")
        self._review_busy.show("Génération du rapport en cours, ne pas fermer MuReport...")
        self.session.generate_report(exam_id, report_dir, self._report_lang.get())

    def _finish_report(self, error, pdf_path):
        """Runs back on the main thread: stop progress, re-enable buttons, report the outcome."""
        self._review_busy.hide()
        self._run_btn.config(state="normal")
        self._add_section_btn.config(state="normal")
        self._report_btn.config(state="normal")
        if error:
            self._set_review_status("Erreur, voir le message")
            messagebox.showerror("Erreur", error, parent=self.root)
        else:
            self._set_review_status(f"Rapport généré : {pdf_path}")
            messagebox.showinfo("Rapport", f"Le rapport est prêt :\n{pdf_path}", parent=self.root)


def copy_exam_and_output(previous, section):
    """Fill the new section with the Exam ID and Output directory of the previous one."""
    for source, target in ((previous.exam_id_entry, section.exam_id_entry),
                           (previous.output_dir_entry, section.output_dir_entry)):
        target.delete(0, tk.END)
        target.insert(0, source.get().strip())


def _french_date(iso):
    """"2025-06-12" -> "12/06/2025"."""
    parts = iso.split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else iso


def _numbers(series):
    return ",".join(map(str, series))


if __name__ == "__main__":
    app = MainApp()
    app.root.mainloop()
