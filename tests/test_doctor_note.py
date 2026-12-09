"""Doctor's note (runner/domain/doctor_note.py): its validity rule; and its sentences in each language (gui/i18n.py)."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

from runner.domain.doctor_note import MAX_IMAGES, DoctorNote, NoteImage, NoteProblem, check

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))
import i18n  # noqa: E402


def _note(text="Infiltration asymétrique.", n_images=0):
    return DoctorNote(exam_id="CL0TEST", segment="thighs", method="dixon3pt", text=text,
                      images=tuple(NoteImage(f"{i + 1}.png") for i in range(n_images)),
                      seen_job_id="CL0TEST-job", author="dr", updated_at=datetime(2026, 12, 9, 15))


@pytest.mark.parametrize("text, n_images", [("Texte seul.", 0), ("", 1), ("Texte et images.", MAX_IMAGES)])
def test_a_text_or_an_image_is_enough(text, n_images):
    assert check(_note(text, n_images)) == []


@pytest.mark.parametrize("text", ["", "   \n "])
def test_a_note_without_text_nor_image_is_refused(text):
    assert check(_note(text, 0)) == [NoteProblem.EMPTY]


def test_at_most_four_images():
    assert check(_note(n_images=MAX_IMAGES + 1)) == [NoteProblem.TOO_MANY_IMAGES]


def test_an_image_caption_is_optional():
    assert NoteImage("1.png").caption == ""


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_every_problem_has_a_sentence_in_each_language(lang):
    for problem in NoteProblem:
        assert i18n.message(problem, lang)
