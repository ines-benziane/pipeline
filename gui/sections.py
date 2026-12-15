import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog

from runner import methods_registry
from runner.parsing import parse_acquisition, parse_method, parse_series
from series_picker import open_series_picker, series_problems
from exam_search_window import complete_exam_id, open_exam_search
from widgets import in_background, make_shadow_button


NO_CORRECTION = "Aucune"
# what the user reads -> the action of the method (dixon3pt: swap of water and fat, side of the patient)
# sides are the patient's: on the radiological overview, the patient's right is on the left of the image
SWAP_RIGHT = "Swap : droite du patient (gauche image)"
SWAP_LEFT = "Swap : gauche du patient (droite image)"
SWAP_BOTH = "Swap : les deux côtés"
CORRECTIONS = {NO_CORRECTION: None, SWAP_RIGHT: "swap-right", SWAP_LEFT: "swap-left", SWAP_BOTH: "global-swap"}
# automatic: museg-ai segments the images; manual: a segmentation folder chosen by the user replaces it
SEG_AUTO = "Automatique"
SEG_MANUAL = "Manuelle"

class SectionForm:
    def __init__(self, parent, on_delete=None, default_name="Section", catalog=None):
        # wrapper: a plain frame holding the section box + the delete button as SIBLINGS,
        # so the button can float outside the box's border (a child can never be
        # positioned outside its own parent's bounds — it gets clipped).
        self.wrapper = tk.Frame(parent, bg=parent.cget("bg"))
        self.wrapper.pack(fill=tk.X, padx=8, pady=4)

        self.default_name = default_name
        self.frame = ttk.LabelFrame(self.wrapper, text=default_name, padding=8, style="TLabelframe")
        self.frame.pack(fill=tk.X, pady=(18, 0))
        # under the box: what the chosen prior exam needs for this section's block (empty: no prior exam chosen)
        self.prior_line = tk.Label(self.wrapper, text="", anchor="w", justify="left",
                                   bg=self.wrapper.cget("bg"), fg="#7a7f87")
        # under the box too: a series typed that the PACS does not have, or has in two studies (orange)
        self.series_line = tk.Label(self.wrapper, text="", anchor="w", justify="left",
                                    bg=self.wrapper.cget("bg"), fg="#d35400")
        self.on_delete = on_delete
        self.catalog = catalog              # None: the PACS, created at first use (tests give a fake)
        self.series_uids = {}               # {number: SeriesInstanceUID} ticked in the series picker
        self._series_on_pacs = (None, None)  # (exam_id, its series): asked once per exam

        self._build_ui()
        self._load_defaults()
        self._build_delete_button()
        self.refresh_title()
        self.method_entry.bind("<FocusOut>", lambda event: self.refresh_title())
        self.acquisition_id_entry.bind("<FocusOut>", lambda event: self.refresh_title(), add="+")
        self.acquisition_id_entry.bind("<<ComboboxSelected>>", lambda event: self.refresh_title(), add="+")
        for entry in (self.exam_id_entry, self.series_entry, self.seg_series_entry):
            entry.bind("<FocusOut>", lambda event: self.check_series(), add="+")
        # only the start of the Exam ID typed ("CL2WH"): completed from the PACS when the field is left
        for event in ("<FocusOut>", "<Return>"):
            self.exam_id_entry.bind(event, lambda event: self.complete_exam_id(), add="+")

    def display_name(self):
        """Human-readable label for this section, e.g. 'dixon3pt (thighs)'."""
        method = self.get_value(self.method_entry)
        if not method:
            return self.default_name
        try:
            parsed = parse_acquisition(self.get_value(self.acquisition_id_entry))
            _, seg_dict = next(iter(parsed.items()))
            segment, _ = next(iter(seg_dict.items()))
        except Exception:
            return method
        return f"{method} ({segment})"

    def block(self):
        """(segment, method) of this section, or None while it is not filled in."""
        try:
            kwargs = self.to_kwargs()
            return next(iter(next(iter(kwargs["acquisition_id"].values())))), kwargs["method"][0]
        except Exception:
            return None

    def show_prior_line(self, text):
        """Show (or hide, with "") the prior exam line under the section box."""
        self.prior_line.config(text=text)
        if text:
            self.prior_line.pack(fill=tk.X, padx=(24, 0), pady=(2, 0))
        else:
            self.prior_line.pack_forget()

    def refresh_title(self):
        """Update the section box's visible title from current field values."""
        self.frame.config(text=self.display_name())

    STATUS_STYLES = {
        "pending": "TLabelframe",
        "running": "Running.TLabelframe",
        "done": "Done.TLabelframe",
        "error": "Error.TLabelframe",
    }

    def set_status(self, status):
        """Recolor the section box border to reflect its run status."""
        self.frame.config(style=self.STATUS_STYLES[status])

    def exam_id(self):
        """This section's exam_id, or empty string if not filled."""
        return self.exam_id_entry.get().strip()

    def validate(self):
        """Return an error string if required fields are missing, else None."""
        required = {
            "Exam ID": self.exam_id_entry,
            "Méthode": self.method_entry,
            "Acquisition ID": self.acquisition_id_entry,
            "Dossier de sortie": self.output_dir_entry,
            "Séries": self.series_entry,
        }
        if self.manual_segmentation():
            required["Dossier de segmentation"] = self.seg_dir_entry
        missing = [label for label, entry in required.items() if not self.get_value(entry)]
        if missing:
            return "Champs manquants : " + ", ".join(missing)
        return None

    def to_kwargs(self):
        """Read this section's fields into run_pipeline kwargs."""
        return dict(
            source_dir=self.get_value(self.source_dir_entry) or None,   # empty: images from the PACS
            acquisition_id=parse_acquisition(self.get_value(self.acquisition_id_entry)),
            method=parse_method(self.method_entry.get().strip()),
            output_dir=self.output_dir_entry.get().strip(),
            series=parse_series(self.series_entry.get().strip()),
            qc=self.qc_mode_entry.get().strip() or "global",
            exam_id=self.exam_id_entry.get().strip() or None,
            exam_date=self.date_entry.get().strip() or None,
            debug=self.debug_var.get(),
            action=CORRECTIONS.get(self.action_entry.get().strip(), self.action_entry.get().strip() or None),
            multicenter=self.multicenter_var.get(),
            seg_series=None if self.manual_segmentation() else parse_series(self.seg_series_entry.get().strip()),
            series_uids=self._chosen_uids(),
            ext_seg=Path(self.get_value(self.seg_dir_entry)) if self.manual_segmentation() else None,
        )

    # --- segmentation: automatic (museg-ai) or manual (a folder)

    def manual_segmentation(self):
        return self.segmentation_entry.get() == SEG_MANUAL

    def _on_segmentation_choice(self, event=None):
        """Manual: the folder is asked for, the segmentation series are not used (the folder replaces them)."""
        manual = self.manual_segmentation()
        self.seg_dir_entry.config(state="normal" if manual else "disabled")
        self.seg_series_entry.config(state="disabled" if manual else "normal")

    # --- series: picked in the PACS list, checked as soon as typed

    def _numbers(self, entry):
        try:
            return parse_series(entry.get().strip()) or []
        except Exception:
            return []

    def _chosen_uids(self):
        """The UIDs ticked in the picker for the numbers still in the fields (None: none)."""
        numbers = set(self._numbers(self.series_entry)) | set(self._numbers(self.seg_series_entry))
        uids = {n: uid for n, uid in self.series_uids.items() if n in numbers}
        return uids or None

    def _pacs(self):
        if self.catalog is None:
            from adapters.pacs.pacs_exam_catalog import PacsExamCatalog
            self.catalog = PacsExamCatalog()
        return self.catalog

    def complete_exam_id(self):
        """The start of an Exam ID typed: the PACS completes it (in the background), then the series are checked."""
        complete_exam_id(self.wrapper, (id(self), "Exam ID"), self.exam_id_entry, self._pacs(),
                         self.show_series_line, self.check_series)

    def search_exam(self, entry):
        """Exam ID not known in full: search the PACS (name + birth date, or start of the ID); fills the field."""
        def chosen(exam_id):
            entry.delete(0, tk.END)
            entry.insert(0, exam_id)
            self.check_series()
        open_exam_search(self.wrapper, (id(self), "Exam ID"), self._pacs(), chosen)

    def pick_series(self, entry, field_name):
        """The series picker for one field; the ticked numbers replace the field's content."""
        exam_id = self.exam_id()
        if not exam_id:
            self.show_series_line("Remplir d'abord l'Exam ID, puis cliquer sur Choisir.")
            return

        def chosen(numbers, uids):
            entry.delete(0, tk.END)
            entry.insert(0, ",".join(map(str, numbers)))
            self.series_uids.update(uids)
            self.check_series()
        open_series_picker(self.wrapper, (id(self), field_name), exam_id, field_name, self._numbers(entry),
                           self.series_uids, self._pacs(), chosen)

    def check_series(self):
        """Right after typing: warn under the section about a series the PACS does not have, or has in two studies
        (the Run would stop on it). Images from a Source directory: nothing to check against the PACS."""
        exam_id = self.exam_id()
        typed = self._numbers(self.series_entry) + self._numbers(self.seg_series_entry)
        if not exam_id or not typed or self.get_value(self.source_dir_entry):
            self.show_series_line("")
            return
        known_exam, series = self._series_on_pacs
        if known_exam == exam_id:
            self.show_series_line("\n".join(series_problems(series, typed, self.series_uids)))
            return

        def done(series, error):
            if error is not None:
                return          # PACS unreachable or unknown exam: the Run will say so, with its message
            self._series_on_pacs = (exam_id, series)
            self.check_series()
        in_background(self.wrapper, lambda: self._pacs().show_series(exam_id), done)

    def show_series_line(self, text):
        """Show (or hide, with "") the series message under the section box."""
        self.series_line.config(text=text)
        if text:
            self.series_line.pack(fill=tk.X, padx=(24, 0), pady=(2, 0))
        else:
            self.series_line.pack_forget()

    def clear(self):
        """Empty every field of the section (the section stays), back to how a new section starts."""
        self.segmentation_entry.set(SEG_MANUAL)     # every field editable, to be emptied (a disabled one can't)
        self._on_segmentation_choice()
        self.seg_series_entry.config(state="normal")
        self.seg_dir_entry.delete(0, tk.END)
        self.segmentation_entry.set(SEG_AUTO)
        self._on_segmentation_choice()
        for entry in (self.exam_id_entry, self.method_entry, self.acquisition_id_entry, self.output_dir_entry,
                      self.series_entry, self.date_entry, self.qc_mode_entry, self.seg_series_entry):
            entry.delete(0, tk.END)
        entry = self.source_dir_entry    # back to its grey hint
        entry.delete(0, tk.END)
        entry.insert(0, entry.placeholder)
        entry.config(fg="grey")
        self.action_entry.set(NO_CORRECTION)
        for var in (self.debug_var, self.open_qc_var, self.multicenter_var):
            var.set(False)
        self.series_uids = {}
        self.show_series_line("")
        self._load_defaults()
        self.refresh_title()

    def _build_delete_button(self):
        """Small X button, floating above the section box's top-right corner, outside it; Clear next to it."""
        tk.Button(
            self.wrapper, text="Effacer", command=self.clear,
            bg=self.wrapper.cget("bg"), fg="#2c3e50", relief="flat", bd=0,
            font=("Helvetica", 9), padx=4, pady=0,
        ).place(relx=1.0, x=-24, y=1, anchor="ne")   # no fixed size: as wide as its text on every screen
        if self.on_delete is None:
            return
        tk.Button(
            self.wrapper, text="X", command=lambda: self.on_delete(self),
            bg=self.wrapper.cget("bg"), fg="#c0392b", relief="flat", bd=0,
            font=("Helvetica", 9), padx=0, pady=0,
        ).place(relx=1.0, x=-2, y=2, width=16, height=16, anchor="ne")

    def _browse_dir(self, entry):
        """Open a folder picker and fill the given entry with the chosen path."""
        path = filedialog.askdirectory()
        if path:
            if entry is self.seg_dir_entry:     # choosing a segmentation folder means a manual segmentation
                self.segmentation_entry.set(SEG_MANUAL)
                self._on_segmentation_choice()
            entry.delete(0, tk.END)
            entry.insert(0, path)
            entry.config(fg="black")   # the grey placeholder colour would stay otherwise

    def _add_placeholder(self, entry, text):
        """Show `text` in grey until the user types something (Tkinter has no native placeholder)."""
        entry.placeholder = text
        entry.insert(0, text)
        entry.config(fg="grey")

        def on_focus_in(event):
            if entry.get() == text and str(entry.cget("fg")) == "grey":
                entry.delete(0, tk.END)
                entry.config(fg="black")

        def on_focus_out(event):
            if not entry.get():
                entry.insert(0, text)
                entry.config(fg="grey")

        entry.bind("<FocusIn>", on_focus_in)
        entry.bind("<FocusOut>", on_focus_out)

    def get_value(self, entry):
        """Read an entry's text, treating an untouched placeholder as empty."""
        text = entry.get().strip()
        if text == getattr(entry, "placeholder", None):
            return ""
        return text

    def _build_ui(self):
        """Create and place widgets in the window."""

        columns_frame = tk.Frame(self.frame)
        columns_frame.pack()
        columns = [tk.Frame(columns_frame) for _ in range(3)]
        for col in columns:
            col.pack(side=tk.LEFT, anchor="n", padx=(0, 20))
            col.columnconfigure(1, minsize=130)
        rows = [0, 0, 0]

        def add_entry(col_index, label_text, values=None, browse=False, button=None):
            """Add one Label+Entry row, return the Entry widget. button: (text, command(entry)) on its right."""
            frame = columns[col_index]
            row = rows[col_index]

            tk.Label(frame, text=label_text).grid(row=row, column=0, sticky="w", pady=3)
            if values:
                entry = ttk.Combobox(frame, values=values)
            else:
                entry = tk.Entry(frame)
            entry.grid(row=row, column=1, sticky="ew", pady=3)
            if browse:
                browse_container, _ = make_shadow_button(
                    frame, "Parcourir", (lambda e=entry: self._browse_dir(e)),
                    bg="#e4e6e9", fg="#2c3e50", active_bg="#d3d6da",
                )
                browse_container.grid(row=row, column=2, padx=(7, 0), pady=3)
            if button:
                text, command = button
                container, _ = make_shadow_button(
                    frame, text, (lambda e=entry: command(e)),
                    bg="#e4e6e9", fg="#2c3e50", active_bg="#d3d6da",
                )
                container.grid(row=row, column=2, padx=(7, 0), pady=3)
            rows[col_index] += 1
            return entry

        def add_checkbox(col_index, label_text):
            """Add one Checkbutton row, return its BooleanVar."""
            frame = columns[col_index]
            row = rows[col_index]
            var = tk.BooleanVar(value=False)
            tk.Checkbutton(frame, text=label_text, variable=var).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=3
            )
            rows[col_index] += 1
            return var

        self.exam_id_entry = add_entry(0, "Exam ID", button=("Rechercher", lambda e: self.search_exam(e)))
        self.source_dir_entry = add_entry(0, "Dossier source", browse=True)
        self._add_placeholder(self.source_dir_entry, "vide = PACS")
        self.method_entry = add_entry(0, "Méthode", list(methods_registry.list_methods().keys()))
        # the segment proposed (no typing error); "segment:side:acquisition" can still be typed
        self.acquisition_id_entry = add_entry(0, "Acquisition ID", ["thighs", "legs"])

        self.output_dir_entry = add_entry(1, "Dossier de sortie", browse=True)
        self.series_entry = add_entry(1, "Séries", button=("Choisir", lambda e: self.pick_series(e, "Séries")))
        self.date_entry = add_entry(1, "Date")
        self.qc_mode_entry = add_entry(1, "Mode QC", ["off","checkpoint","global"])

        self.segmentation_entry = add_entry(2, "Segmentation", [SEG_AUTO, SEG_MANUAL])
        self.segmentation_entry.config(state="readonly")
        self.segmentation_entry.set(SEG_AUTO)
        self.segmentation_entry.bind("<<ComboboxSelected>>", self._on_segmentation_choice, add="+")
        self.seg_dir_entry = add_entry(2, "Dossier de segmentation", browse=True)
        self.seg_series_entry = add_entry(2, "Séries de segmentation",
                                          button=("Choisir", lambda e: self.pick_series(e, "Séries de segmentation")))
        self._on_segmentation_choice()
        self.action_entry = add_entry(2, "Correction (Dixon)", list(CORRECTIONS))
        self.action_entry.config(state="readonly", width=36)
        self.action_entry.set(NO_CORRECTION)
        self.debug_var = add_checkbox(2, "Debug")
        self.open_qc_var = add_checkbox(2, "Ouvrir le dossier QC")
        self.multicenter_var = add_checkbox(2, "Multicentre")

    def _load_defaults(self):
        """Pre-fill the fields with default data."""
        self.qc_mode_entry.insert(0, "global")
