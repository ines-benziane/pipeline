"""Find an exam on the PACS when its Exam ID is not known in full.

- Only the start typed in an Exam ID field ("CL2WH", the date left out): complete_exam_id searches in the background
  when the field is left; one exam found fills the field, several open the list to choose from.
- Not even that: the search window ("Rechercher"), by the patient's name AND the exam's date; the birth date
  (optional) narrows down.
The technicien picks a line: its Exam ID fills the field, and everything goes on with the Exam ID as before.
The name and the birth date are typed and shown in this window only: never written in a file, a log or a message."""

import re
import tkinter as tk
from datetime import date
from tkinter import font as tkfont, ttk

from widgets import BusyLine, bring_back, fit_to_screen, in_background

PRIMARY = "#2c3e50"   # same colours as the other windows
BG = "#f5f6f8"
GREY = "#7a7f87"
ORANGE = "#d35400"
MIN_ID_START = 5      # as the PACS catalog: protocol prefix + initials

_open_windows = {}    # key (the field it fills) -> its search window while it is open


def parse_date(text):
    """"12/03/1985" (or 12-03-1985, 12.03.1985) -> "1985-03-12"; "" -> None. ValueError if not a real date."""
    text = text.strip()
    if not text:
        return None
    for separator in "-.":
        text = text.replace(separator, "/")
    day, month, year = (int(part) for part in text.split("/"))
    if year < 100:
        raise ValueError("year on 4 digits")
    return date(year, month, day).isoformat()


def french_date(iso):
    """"1985-03-12" -> "12/03/1985"."""
    parts = iso.split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else iso


def looks_partial(text):
    """True for the start of an Exam ID ("CL2WH", "CL2WH26"): a full one ends with the 6 digits of its date."""
    text = text.strip()
    return len(text) >= MIN_ID_START and not re.search(r"\d{6}$", text)


def complete_exam_id(parent, key, entry, catalog, say, on_completed=None):
    """If the field holds only the start of an Exam ID, search the PACS in the background: one exam fills the field,
    several open the list (window `key`) to choose from, none is said. say(text): message next to the field.
    on_completed(): once the field holds the full Exam ID. Returns True if a search was started."""
    typed = entry.get().strip()
    if not looks_partial(typed):
        return False

    def fill(exam_id):
        entry.delete(0, tk.END)
        entry.insert(0, exam_id)
        if on_completed is not None:
            on_completed()

    def done(exams, error):
        if entry.get().strip() != typed:      # typed again meanwhile: this answer is out of date
            return
        if error is not None:
            say(f"Recherche de l'Exam ID au PACS impossible ({type(error).__name__}).")
        elif not exams:
            say(f"Aucun examen ne commence par {typed.upper()} (ou PACS injoignable).")
        elif len(exams) == 1:
            say(f"Exam ID complété : {exams[0].exam_id} ({french_date(exams[0].exam_date)}).")
            fill(exams[0].exam_id)
        else:
            say(f"{len(exams)} examens commencent par {typed.upper()} : choisir dans la liste.")
            open_exam_search(parent, key, catalog, fill).show_found(typed.upper(), exams)

    say(f"Recherche des examens qui commencent par {typed.upper()}...")
    in_background(parent, lambda: catalog.find_exams(exam_id_start=typed), done)
    return True


def open_exam_search(parent, key, catalog, on_chosen):
    """The search window for one Exam ID field (key); on_chosen(exam_id) when a line is used.
    Already open for this field: brought back instead of opening a second one."""
    window = _open_windows.get(key)
    if window is not None and window.top.winfo_exists():
        bring_back(window.top)
        return window
    window = _open_windows[key] = ExamSearch(parent, catalog, on_chosen)
    return window


class ExamSearch:
    def __init__(self, parent, catalog, on_chosen):
        self.catalog, self.on_chosen = catalog, on_chosen
        self.exams = []
        self.top = tk.Toplevel(parent, bg=BG)
        self.top.title("MuReport : Rechercher un examen")
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text="Rechercher un examen au PACS", fg="white", bg=PRIMARY,
                 font=("Helvetica", 13, "bold")).pack()

        actions = tk.Frame(self.top, bg=BG, pady=6)          # packed first: always visible at the bottom
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        self.use_button = tk.Button(actions, text="Utiliser cet examen", bg=PRIMARY, fg="white", relief="flat",
                                    padx=18, pady=4, font=("Helvetica", 11, "bold"), command=self._use,
                                    state="disabled")
        self.use_button.pack(side=tk.RIGHT)
        tk.Button(actions, text="Annuler", bg="#e4e6e9", fg=PRIMARY, relief="flat", padx=12, pady=4,
                  command=self.top.destroy).pack(side=tk.RIGHT, padx=8)

        form = tk.Frame(self.top, bg=BG)
        form.pack(fill=tk.X, padx=12, pady=(10, 4))
        self.name_entry = self._field(form, 0, "Nom du patient", "nom, ou nom prénom")
        self.date_entry = self._field(form, 1, "Date de l'examen", "JJ/MM/AAAA")
        self.birth_entry = self._field(form, 2, "Date de naissance", "facultative")
        self.search_button = tk.Button(form, text="Rechercher", bg=PRIMARY, fg="white", relief="flat", padx=14,
                                       command=self.search)
        self.search_button.grid(row=3, column=1, sticky="w", padx=(8, 0), pady=(8, 0))
        tk.Label(form, text="Le début de l'Exam ID (ex. CL2WH) se tape directement dans le champ Exam ID.",
                 bg=BG, fg=GREY, font=("Helvetica", 10, "italic")).grid(row=4, column=0, columnspan=3, sticky="w",
                                                                         pady=(8, 0))
        for entry in (self.name_entry, self.birth_entry, self.date_entry):
            entry.bind("<Return>", lambda event: self.search())

        self.message = tk.Label(self.top, text="", bg=BG, fg=ORANGE, anchor="w", justify="left")
        self.message.pack(fill=tk.X, padx=12)
        self.busy = BusyLine(self.top, BG, ORANGE)
        self.busy.frame.pack(fill=tk.X, padx=12)

        # rows as high as the text (the default height cuts it on a scaled screen)
        style = ttk.Style(self.top)
        font = tkfont.nametofont(style.lookup("Treeview", "font") or "TkDefaultFont")
        style.configure("Search.Treeview", rowheight=font.metrics("linespace") + 8)
        columns = ("exam_id", "date", "patient", "birth", "description")
        self.table = ttk.Treeview(self.top, columns=columns, show="headings", height=8, selectmode="browse",
                                  style="Search.Treeview")
        for column, title, width in zip(columns, ("Exam ID", "Date", "Patient", "Né(e) le", "Description"),
                                        (13, 11, 22, 11, 20)):     # in characters: right on every screen scale
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=width * font.measure("0"), anchor="w")
        self.table.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)
        self.table.bind("<<TreeviewSelect>>", lambda event: self.use_button.config(state="normal"))
        self.table.bind("<Double-1>", lambda event: self._use())
        fit_to_screen(self.top, 1100, 760)
        self.name_entry.focus_set()

    def _field(self, form, row, label, hint):
        tk.Label(form, text=label, bg=BG).grid(row=row, column=0, sticky="w", pady=2)
        entry = tk.Entry(form, width=24)
        entry.grid(row=row, column=1, sticky="w", padx=(8, 8), pady=2)
        tk.Label(form, text=hint, bg=BG, fg=GREY).grid(row=row, column=2, sticky="w")
        return entry

    def _say(self, text):
        self.message.config(text=text)

    def _criteria(self):
        """The search typed, or a message saying what is wrong (never with the name in it)."""
        name = self.name_entry.get().strip()
        try:
            birth = parse_date(self.birth_entry.get())
        except ValueError:
            return None, "Date de naissance : au format JJ/MM/AAAA."
        try:
            exam_date = parse_date(self.date_entry.get())
        except ValueError:
            return None, "Date de l'examen : au format JJ/MM/AAAA."
        if not name or not exam_date:
            return None, "Remplir le nom et la date de l'examen."
        return dict(patient_name=name, birth_date=birth, exam_date=exam_date), None

    def search(self):
        criteria, problem = self._criteria()
        if problem:
            self._say(problem)
            return
        self._say("")
        self.search_button.config(state="disabled")
        self.use_button.config(state="disabled")
        self.table.delete(*self.table.get_children())
        self.busy.show("Recherche au PACS...")
        in_background(self.top, lambda: self.catalog.find_exams(**criteria), self._show)

    def _show(self, exams, error):
        self.busy.hide()
        self.search_button.config(state="normal")
        if error is not None:       # the type only: the message could hold what was typed
            self._say(f"Recherche au PACS impossible ({type(error).__name__}).")
            return
        self.exams = exams
        if not exams:
            self._say("Aucun examen trouvé (ou PACS injoignable).")
            return
        for exam in exams:
            self.table.insert("", tk.END, iid=exam.exam_id, values=(
                exam.exam_id, french_date(exam.exam_date), exam.patient_name, french_date(exam.birth_date),
                exam.description))
        if len(exams) == 1:
            self.table.selection_set(exams[0].exam_id)

    def show_found(self, start, exams):
        """The exams found from the start of an Exam ID typed in the field, to choose from."""
        self._say(f"Examens qui commencent par {start} : choisir la ligne.")
        self.table.delete(*self.table.get_children())
        self._show(exams, None)

    def _use(self):
        selected = self.table.selection()
        if not selected:
            return
        self.top.destroy()
        self.on_chosen(selected[0])
