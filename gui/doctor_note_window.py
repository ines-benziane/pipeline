"""Doctor's note window: one tab per block (thighs/legs x FF/T2) of an exam, where the doctor writes an additional
comment and attaches up to 4 images; printed under that section of the report (see medical_report doctor_note).

Opened from the main window (button "Note du médecin", Exam ID field). Talks to the note store only through its port
(load_note, add_image, save, image_path) and asks the QC store which run the report reads, to tell the doctor what
the note will sit under."""

import getpass
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import i18n
from widgets import bring_back
from adapters.storage.file_doctor_note_store import FileDoctorNoteStore
from adapters.storage.file_qc_review_store import FileQCReviewStore
from runner.domain.blocks import BIOMARKERS, BLOCKS
from runner.domain.doctor_note import MAX_IMAGES, DoctorNote, NoteImage, check
from runner.domain.qc_review import SectionFate, latest_validated, section_plan

PRIMARY = "#2c3e50"   # same colours as gui/mureport.py and the QC window
BG = "#f5f6f8"
GREY = "#7a7f87"
BUTTON = "#e4e6e9"
ORANGE = "#d35400"

SEGMENT_NAMES = {"thighs": "Cuisses", "legs": "Jambes"}
THUMBNAIL = 110          # px, side of the image previews
IMAGE_TYPES = [("Images", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp"), ("Tous les fichiers", "*.*")]


_open_windows = {}   # exam_id -> its note window while it is open: one window per exam


def open_doctor_note_window(parent, exam_id, note_store=None, qc_store=None, *, block=None, on_saved=None):
    """The note window of the exam, on the file stores unless others are given (tests).
    block: (segment, method) whose tab is shown first. on_saved(): called after notes are saved.
    Already open for this exam: that window is brought back (and shaken) instead of opening a second one."""
    window = _open_windows.get(exam_id)
    if window is not None and window.top.winfo_exists():
        window.show_block(block)
        if on_saved is not None:
            window.on_saved = on_saved
        bring_back(window.top)
        return window
    note_store = note_store if note_store is not None else FileDoctorNoteStore()
    qc_store = qc_store if qc_store is not None else FileQCReviewStore()
    window = DoctorNoteWindow(parent, exam_id, note_store, qc_store, on_saved)
    window.show_block(block)
    _open_windows[exam_id] = window
    return window


def _block_title(segment, method):
    return f"{SEGMENT_NAMES[segment]} {BIOMARKERS[method]}"


class NoteTab:
    """The note of one block: text, images, and a line saying where the note will appear in the report."""

    def __init__(self, notebook, exam_id, segment, method, note_store, qc_store):
        self.exam_id, self.segment, self.method = exam_id, segment, method
        self.note_store = note_store
        self.title = _block_title(segment, method)
        self.run_id = qc_store.report_run_id(exam_id, segment, method)
        self.shown = self.run_id is not None and section_plan(latest_validated(
            [qc for qc in qc_store.list_for_block(exam_id, segment, method) if qc.job_id == self.run_id]
        )).fate is SectionFate.SHOWN
        self.saved = note_store.load_note(exam_id, segment, method)
        self.images = []        # [{"file": name in the store, "caption": StringVar}], in display order
        self._photos = []       # Tk keeps an image only while Python references it

        self.frame = tk.Frame(notebook, bg=BG, padx=12, pady=10)
        notebook.add(self.frame, text=f"  {self.title}  ")
        self.status = tk.Label(self.frame, text=self.status_text(), bg=BG, anchor="w", justify="left",
                               fg=ORANGE if self._needs_attention() else GREY, wraplength=640)
        self.status.pack(fill=tk.X, pady=(0, 8))
        tk.Label(self.frame, text="Commentaire", bg=BG, fg=PRIMARY, anchor="w").pack(fill=tk.X)
        self.text = tk.Text(self.frame, height=7, wrap="word", font=("Helvetica", 11))
        self.text.pack(fill=tk.X, pady=(2, 10))
        header = tk.Frame(self.frame, bg=BG)
        header.pack(fill=tk.X)
        tk.Label(header, text=f"Images ({MAX_IMAGES} au plus, facultatives)", bg=BG, fg=PRIMARY).pack(side=tk.LEFT)
        self.add_button = tk.Button(header, text="+ Ajouter une image", bg=BUTTON, fg=PRIMARY, relief="flat",
                                    padx=8, command=self._choose_image)
        self.add_button.pack(side=tk.RIGHT)
        self.gallery = tk.Frame(self.frame, bg=BG)
        self.gallery.pack(fill=tk.X, pady=(6, 0))

        if self.saved is not None:
            self.text.insert("1.0", self.saved.text)
            self.images = [{"file": image.file, "caption": tk.StringVar(value=image.caption)}
                           for image in self.saved.images]
        self._draw_gallery()

    # --- where the note will appear

    def _needs_attention(self):
        return not self.shown or self._recalculated()

    def _recalculated(self):
        return self.saved is not None and self.saved.seen_job_id is not None and self.saved.seen_job_id != self.run_id

    def status_text(self):
        if self.run_id is None:
            where = "Pas de résultat pour ce bloc : la note paraîtra sous « Pas de résultat pour cet examen »."
        elif not self.shown:
            where = "QC de ce bloc non validé ou rejeté : la note paraîtra sous « Pas de résultat pour cet examen »."
        else:
            where = f"La note paraîtra sous la section {self.title} (run {self.run_id})."
        if self._recalculated():
            where += "\nRésultats recalculés depuis votre note : à relire."
        return where

    # --- images

    def add_image(self, source):
        """Copy the chosen image into the store (reduced) and show it; it is kept once the note is saved."""
        name = self.note_store.add_image(self.exam_id, self.segment, self.method, source)
        self.images.append({"file": name, "caption": tk.StringVar()})
        self._draw_gallery()

    def remove_image(self, index):
        del self.images[index]
        self._draw_gallery()

    def _choose_image(self):
        source = filedialog.askopenfilename(parent=self.frame, title="Choisir une image", filetypes=IMAGE_TYPES)
        if source:
            try:
                self.add_image(source)
            except OSError as error:   # not an image Pillow can read, or unreadable file
                messagebox.showerror("Image", f"Image illisible :\n{error}", parent=self.frame)

    def _draw_gallery(self):
        for child in self.gallery.winfo_children():
            child.destroy()
        self._photos = []
        draft = self._note("", None)   # only to ask the store where each image is
        for index, image in enumerate(self.images):
            card = tk.Frame(self.gallery, bg=BG, padx=4)
            card.grid(row=0, column=index, sticky="n")
            with Image.open(self.note_store.image_path(draft, NoteImage(image["file"]))) as picture:
                picture.thumbnail((THUMBNAIL, THUMBNAIL))
                photo = ImageTk.PhotoImage(picture)
            self._photos.append(photo)
            tk.Label(card, image=photo, bg="#e8edf3", width=THUMBNAIL, height=THUMBNAIL).pack()
            tk.Entry(card, textvariable=image["caption"], width=16).pack(pady=(4, 2))
            tk.Button(card, text="Retirer", bg=BUTTON, fg=PRIMARY, relief="flat",
                      command=lambda i=index: self.remove_image(i)).pack()
        self.add_button.config(state="normal" if len(self.images) < MAX_IMAGES else "disabled")

    # --- the note

    def _note(self, author, updated_at):
        return DoctorNote(
            exam_id=self.exam_id, segment=self.segment, method=self.method,
            text=self.text.get("1.0", "end-1c").strip(),
            images=tuple(NoteImage(image["file"], image["caption"].get().strip()) for image in self.images),
            seen_job_id=self.run_id, author=author, updated_at=updated_at)

    def changed(self):
        """True if the doctor wrote or changed something since the window opened (or since the last save)."""
        current = self._note("", None)
        if self.saved is None:
            return bool(current.text or current.images)
        return (current.text, current.images) != (self.saved.text, self.saved.images)

    def note(self, author, updated_at):
        return self._note(author, updated_at)


class DoctorNoteWindow:
    """Secondary window of MuReport, opened on one exam."""

    def __init__(self, parent, exam_id, note_store, qc_store, on_saved=None):
        self.exam_id = exam_id
        self.note_store = note_store
        self.on_saved = on_saved
        self.author = getpass.getuser()
        self.top = tk.Toplevel(parent, bg=BG)
        self.top.title(f"MuReport · Note du médecin · {exam_id}")
        bar = tk.Frame(self.top, bg=PRIMARY, pady=6)
        bar.pack(fill=tk.X)
        tk.Label(bar, text=f"Note du médecin · examen {exam_id}", fg="white", bg=PRIMARY,
                 font=("Helvetica", 13, "bold")).pack()
        # the buttons are packed before the tabs, at the bottom: whatever the window size, "Enregistrer" stays visible
        actions = tk.Frame(self.top, bg=BG, pady=6)
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        tk.Button(actions, text="Enregistrer", bg=PRIMARY, fg="white", relief="flat", padx=18, pady=4,
                  font=("Helvetica", 11, "bold"), command=self._save).pack(side=tk.RIGHT)
        tk.Label(actions, text="Chaque onglet modifié est enregistré. La note paraît dans le prochain rapport généré.",
                 bg=BG, fg=GREY).pack(side=tk.LEFT)
        self.notebook = ttk.Notebook(self.top)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)
        self.tabs = [NoteTab(self.notebook, exam_id, segment, method, note_store, qc_store)
                     for segment, method in BLOCKS]
        self._fit_to_screen()

    def show_block(self, block):
        """Bring the tab of block (segment, method) to the front; None: leave the tabs as they are."""
        for tab in self.tabs:
            if (tab.segment, tab.method) == block:
                self.notebook.select(tab.frame)

    def _fit_to_screen(self):
        """Open at the size the content needs, but never larger than the screen (it then stays resizable)."""
        self.top.update_idletasks()
        width = min(max(self.top.winfo_reqwidth(), 820), self.top.winfo_screenwidth() - 60)
        height = min(max(self.top.winfo_reqheight(), 720), self.top.winfo_screenheight() - 100)
        self.top.geometry(f"{width}x{height}+30+30")
        self.top.minsize(600, 480)

    def _save(self):
        """Check every changed tab; save them all only if none has a problem (like the QC window)."""
        now = datetime.now()
        to_save, problems = [], []
        for tab in self.tabs:
            if not tab.changed():
                continue
            note = tab.note(self.author, now)
            found = check(note)
            if found:
                problems.append(f"{tab.title} :\n  - " + "\n  - ".join(i18n.message(p) for p in found))
            else:
                to_save.append((tab, note))
        if problems:
            messagebox.showwarning("Note du médecin", "Rien n'est enregistré. À compléter :\n\n" + "\n\n".join(problems),
                                   parent=self.top)
            return
        if not to_save:
            messagebox.showinfo("Note du médecin", "Aucune modification à enregistrer.", parent=self.top)
            return
        for tab, note in to_save:
            self.note_store.save(note)
            tab.saved = note
        messagebox.showinfo("Note du médecin", f"{len(to_save)} note(s) enregistrée(s) pour l'examen {self.exam_id}.",
                            parent=self.top)
        if self.on_saved is not None:
            self.on_saved()
