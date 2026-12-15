"""Series picker of a section: the series of the exam as the PACS lists them, to tick instead of typing numbers.

When two studies of the exam use the same number (e.g. two series 13, only one is the T2), each one is shown with
its acquisition time, and the one ticked is remembered by its SeriesInstanceUID (never shown): the Run then asks
the PACS for that one. Also used by the section to warn, right after typing, about such numbers."""

import tkinter as tk
from collections import Counter
from tkinter import messagebox

from widgets import BusyLine, ScrollFrame, bring_back, fit_to_screen, in_background

PRIMARY = "#2c3e50"   # same colours as the other windows
BG = "#f5f6f8"
GREY = "#7a7f87"
ORANGE = "#d35400"

_open_windows = {}   # (section id, field) -> its picker while it is open


def duplicated_numbers(series):
    """Numbers used by several series of the exam (several studies): {number: [SeriesSummary]}."""
    count = Counter(s.series_id for s in series)
    return {int(n): [s for s in series if s.series_id == n] for n, c in count.items() if c > 1}


def series_problems(series, typed, chosen_uids):
    """What is wrong with the typed numbers, given the exam's series on the PACS: messages for the section.
    chosen_uids: {number: SeriesInstanceUID} ticked in the picker; a duplicated number ticked there is fine."""
    known = {int(s.series_id) for s in series}
    problems = [f"Série {n} absente de cet examen sur le PACS." for n in typed if n not in known]
    duplicated = duplicated_numbers(series)
    for n in typed:
        uids = {s.series_instance_uid for s in duplicated.get(n, [])}
        if uids and chosen_uids.get(n) not in uids:
            problems.append(f"Série {n} présente dans {len(uids)} études de cet examen : "
                            "choisir la bonne avec le bouton Choisir.")
    return problems


def when(summary):
    """"20261203", "103200.000" -> "03/12 à 10h32" ("" when the PACS gave no time)."""
    date, time = summary.series_date, summary.series_time
    day = f"{date[6:8]}/{date[4:6]}" if len(date) >= 8 else ""
    hour = f"{time[0:2]}h{time[2:4]}" if len(time) >= 4 else ""
    return " à ".join(part for part in (day, hour) if part)


def open_series_picker(parent, key, exam_id, field_name, typed, chosen_uids, catalog, on_chosen):
    """The series of exam_id to tick for one field of a section ("Series" or "Segmentation series").
    typed: numbers already in the field (ticked at opening). on_chosen(numbers, {number: uid}) on "Utiliser"."""
    window = _open_windows.get(key)
    if window is not None and window.top.winfo_exists():
        bring_back(window.top)
        return window
    window = SeriesPicker(parent, exam_id, field_name, typed, chosen_uids, catalog, on_chosen)
    _open_windows[key] = window
    return window


class SeriesPicker:
    def __init__(self, parent, exam_id, field_name, typed, chosen_uids, catalog, on_chosen):
        self.exam_id, self.typed, self.chosen_uids, self.on_chosen = exam_id, typed, chosen_uids, on_chosen
        self.rows = []   # (SeriesSummary, BooleanVar)
        self.top = tk.Toplevel(parent, bg=BG)
        self.top.title(f"MuReport : Séries de {exam_id}")
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text=f"Séries de {exam_id} pour le champ {field_name}", fg="white", bg=PRIMARY,
                 font=("Helvetica", 13, "bold")).pack()
        actions = tk.Frame(self.top, bg=BG, pady=6)          # packed first: always visible at the bottom
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        self.use_button = tk.Button(actions, text="Utiliser ces séries", bg=PRIMARY, fg="white", relief="flat",
                                    padx=18, pady=4, font=("Helvetica", 11, "bold"), command=self._use,
                                    state="disabled")
        self.use_button.pack(side=tk.RIGHT)
        tk.Button(actions, text="Annuler", bg="#e4e6e9", fg=PRIMARY, relief="flat", padx=12, pady=4,
                  command=self.top.destroy).pack(side=tk.RIGHT, padx=8)
        self.busy = BusyLine(self.top, BG, ORANGE)
        self.busy.frame.pack(fill=tk.X, padx=12, pady=(6, 0))
        self.busy.show("Recherche des séries au PACS...")
        scroll = ScrollFrame(self.top, BG)
        scroll.outer.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)
        self.list = scroll.inner
        fit_to_screen(self.top, 700, 600)
        in_background(self.top, lambda: catalog.show_series(exam_id), self._show)

    def _show(self, series, error):
        self.busy.hide()
        if error is not None:
            messagebox.showerror("Séries", f"Recherche au PACS impossible :\n{error}", parent=self.top)
            self.top.destroy()
            return
        duplicated = duplicated_numbers(series)
        if duplicated:
            tk.Label(self.list, text="Les numéros en orange existent dans plusieurs études de cet examen : "
                     "cocher celle qui convient (l'heure d'acquisition les distingue).", bg=BG, fg=ORANGE,
                     anchor="w", justify="left", wraplength=620).pack(fill=tk.X, pady=(0, 6))
        for summary in series:
            number = int(summary.series_id)
            if number in duplicated:     # ticked only if it is the one chosen before: never one at random
                ticked = self.chosen_uids.get(number) == summary.series_instance_uid
                text = f"{number}, {summary.description}   (acquise le {when(summary)})"
            else:
                ticked = number in self.typed
                text = f"{number}, {summary.description}"
            var = tk.BooleanVar(value=ticked)
            tk.Checkbutton(self.list, text=text, variable=var, bg=BG, anchor="w",
                           fg=ORANGE if number in duplicated else PRIMARY).pack(fill=tk.X)
            self.rows.append((summary, var))
        self.use_button.config(state="normal")

    def _use(self):
        ticked = [summary for summary, var in self.rows if var.get()]
        twice = sorted({int(s.series_id) for s in ticked if sum(t.series_id == s.series_id for t in ticked) > 1})
        if twice:
            messagebox.showwarning("Séries", "Une seule série par numéro : " + ", ".join(map(str, twice))
                                   + " cochée plusieurs fois.", parent=self.top)
            return
        numbers = sorted(int(s.series_id) for s in ticked)
        uids = {int(s.series_id): s.series_instance_uid for s in ticked if s.series_instance_uid}
        self.top.destroy()
        self.on_chosen(numbers, uids)
