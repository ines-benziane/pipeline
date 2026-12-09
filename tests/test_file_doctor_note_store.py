"""FileDoctorNoteStore in a temporary folder: notes and images written, read back, replaced, cleaned."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from adapters.storage.file_doctor_note_store import MAX_SIDE, FileDoctorNoteStore
from runner.domain.doctor_note import DoctorNote, NoteImage


@pytest.fixture
def store(tmp_path):
    return FileDoctorNoteStore(tmp_path / "notes")


def _picture(tmp_path, name="photo.jpg", size=(4000, 3000), mode="RGB"):
    path = tmp_path / name
    Image.new(mode, size).save(path)
    return str(path)


def _note(*images, text="Infiltration asymétrique, à corréler à l'échographie."):
    return DoctorNote(exam_id="CL0TEST", segment="thighs", method="dixon3pt", text=text,
                      images=tuple(images), seen_job_id="CL0TEST-job", author="dr",
                      updated_at=datetime(2026, 12, 9, 15, 40))


def test_no_note_yet(store):
    assert store.load_note("CL0TEST", "thighs", "dixon3pt") is None


def test_a_saved_note_comes_back_identical(store, tmp_path):
    name = store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path))
    note = _note(NoteImage(name, "Échographie cuisse gauche"))
    store.save(note)

    assert store.load_note("CL0TEST", "thighs", "dixon3pt") == note


def test_images_get_free_names_and_are_reduced_keeping_proportions(store, tmp_path):
    first = store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path))
    second = store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path, "small.png", (300, 600)))

    assert (first, second) == ("1.png", "2.png")
    note = _note(NoteImage(first), NoteImage(second))
    with Image.open(store.image_path(note, note.images[0])) as big, Image.open(store.image_path(note, note.images[1])) as small:
        assert big.size == (MAX_SIDE, 1200)          # 4000x3000 reduced, 4:3 kept
        assert small.size == (300, 600)              # never enlarged


def test_a_cmyk_photo_is_accepted(store, tmp_path):
    assert store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path, "print.jpg", mode="CMYK")) == "1.png"


def test_saving_again_replaces_the_note_and_deletes_the_images_it_dropped(store, tmp_path):
    kept = store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path))
    dropped = store.add_image("CL0TEST", "thighs", "dixon3pt", _picture(tmp_path))
    store.save(_note(NoteImage(kept), NoteImage(dropped)))

    second = _note(NoteImage(kept), text="Texte revu.")
    store.save(second)

    assert store.load_note("CL0TEST", "thighs", "dixon3pt") == second
    assert Path(store.image_path(second, NoteImage(kept))).exists()
    assert not Path(store.image_path(second, NoteImage(dropped))).exists()


def test_each_block_has_its_own_note(store):
    store.save(_note(text="Cuisses FF."))
    store.save(replace(_note(text="Jambes T2."), segment="legs", method="t2map_3exp"))

    assert store.load_note("CL0TEST", "thighs", "dixon3pt").text == "Cuisses FF."
    assert store.load_note("CL0TEST", "legs", "t2map_3exp").text == "Jambes T2."
