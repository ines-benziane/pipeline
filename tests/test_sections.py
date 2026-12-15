"""A section of the main window: Source directory is optional, left empty the images come from the PACS.
Skipped where no display is available (e.g. over plain SSH on the station)."""

import sys
import tkinter as tk
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
from sections import SectionForm  # noqa: E402


@pytest.fixture
def root(tk_root):
    """The Tk root shared by every window test of the session (see conftest.py)."""
    return tk_root


def _filled(root, source_dir=None):
    section = SectionForm(root)
    for entry, value in [(section.exam_id_entry, "CL0TEST"), (section.method_entry, "dixon3pt"),
                         (section.output_dir_entry, "out"), (section.series_entry, "18,19")]:
        entry.insert(0, value)
    section.acquisition_id_entry.insert(0, "thighs::1.0")
    if source_dir:
        section.source_dir_entry.delete(0, tk.END)
        section.source_dir_entry.insert(0, source_dir)
    return section


def test_empty_source_directory_is_accepted_and_means_the_pacs(root):
    section = _filled(root)

    assert section.validate() is None
    assert section.to_kwargs()["source_dir"] is None          # not the placeholder text


def test_a_given_source_directory_is_passed_on(root):
    assert _filled(root, "/data/CL0TEST").to_kwargs()["source_dir"] == "/data/CL0TEST"


@pytest.mark.parametrize("shown, action", [("Aucune", None),
                                            ("Swap : droite du patient (gauche image)", "swap-right"),
                                            ("Swap : gauche du patient (droite image)", "swap-left"),
                                            ("Swap : les deux côtés", "global-swap")])
def test_the_correction_read_by_the_user_becomes_the_method_action(root, shown, action):
    section = _filled(root)
    section.action_entry.set(shown)

    assert section.to_kwargs()["action"] == action


def test_clear_empties_the_section_and_keeps_it(root):
    section = _filled(root)
    section.action_entry.set("Swap : les deux côtés")
    section.series_uids = {18: "1.2.s18"}

    section.clear()

    assert section.exam_id() == "" and section.series_entry.get() == "" and section.output_dir_entry.get() == ""
    assert section.get_value(section.acquisition_id_entry) == "" and section.get_value(section.source_dir_entry) == ""
    assert section.action_entry.get() == "Aucune" and section.qc_mode_entry.get() == "global"
    assert section.series_uids == {} and section.wrapper.winfo_exists()


def test_acquisition_proposes_the_segments(root):
    section = _filled(root)
    assert list(section.acquisition_id_entry["values"]) == ["thighs", "legs"]
    section.acquisition_id_entry.set("legs")
    assert section.to_kwargs()["acquisition_id"] == {None: {"legs": None}}


# --- segmentation: automatic (museg-ai) or manual (a folder chosen by the user)

def _manual(section, folder="/data/seg"):
    section.segmentation_entry.set("Manuelle")
    section._on_segmentation_choice()
    section.seg_dir_entry.insert(0, folder)
    return section


def test_automatic_by_default_no_folder_is_passed_on(root):
    kwargs = _filled(root).to_kwargs()

    assert kwargs["ext_seg"] is None
    assert str(_filled(root).seg_dir_entry.cget("state")) == "disabled"


def test_manual_passes_the_folder_on_and_not_the_segmentation_series(root):
    section = _filled(root)
    section.seg_series_entry.insert(0, "16,17")

    kwargs = _manual(section).to_kwargs()

    assert kwargs["ext_seg"] == Path("/data/seg")
    assert kwargs["seg_series"] is None
    assert str(section.seg_series_entry.cget("state")) == "disabled"


def test_manual_without_a_folder_is_refused(root):
    section = _manual(_filled(root), folder="")

    assert "Dossier de segmentation" in section.validate()


def test_back_to_automatic_forgets_the_folder(root):
    section = _manual(_filled(root))
    section.segmentation_entry.set("Automatique")
    section._on_segmentation_choice()

    assert section.validate() is None
    assert section.to_kwargs()["ext_seg"] is None


def test_clear_goes_back_to_automatic_and_empties_the_folder(root):
    section = _manual(_filled(root))

    section.clear()

    assert section.segmentation_entry.get() == "Automatique"
    assert section.seg_dir_entry.get() == ""
    assert str(section.seg_series_entry.cget("state")) == "normal"
