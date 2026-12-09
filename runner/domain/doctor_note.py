"""A doctor's note on one block (segment x method) of an exam: an additional comment and up to 4 images,
printed under that section of the report. Definitions and rules only: no file, no window (like qc_review.py)."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from enum import Enum

MAX_IMAGES = 4

class NoteProblem(Enum):
    EMPTY = "empty"
    TOO_MANY_IMAGES = "too_many_images"

@dataclass(frozen=True)
class NoteImage:
    """One image attached to a doctor's note: its file in the note store, and an optional caption."""
    file : str
    caption : str = ""

@dataclass(frozen=True)
class DoctorNote:
    """The doctor's note on one block of an exam. Tied to the exam, segment and method, not to a run:
    it survives a rerun; seen_job_id keeps the run the doctor looked at, to warn when results changed since."""
    exam_id : str
    segment : str
    method : str
    text : str
    images : tuple[NoteImage, ...]
    seen_job_id : str | None
    author : str
    updated_at : datetime

class NoteProblem(Enum):
    """What can be wrong with a note; the interface turns it into a sentence in its language (gui/i18n.py)."""
    EMPTY = "empty"                         # no text and no image
    TOO_MANY_IMAGES = "too_many_images"     # more than MAX_IMAGES


def check(note: DoctorNote) -> list[NoteProblem]:
    """What is wrong with the note; empty when it can be saved."""
    problems = []
    if not note.text.strip() and not note.images:
        problems.append(NoteProblem.EMPTY)
    if len(note.images) > MAX_IMAGES:
        problems.append(NoteProblem.TOO_MANY_IMAGES)
    return problems