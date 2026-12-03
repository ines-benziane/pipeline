"""A section of the main window: Source directory is optional, left empty the images come from the PACS.
Skipped where no display is available (e.g. over plain SSH on the station)."""

import sys
import tkinter as tk
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
from sections import SectionForm  # noqa: E402


@pytest.fixture(scope="module")
def root():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    yield root
    root.destroy()


def _filled(root, source_dir=None):
    section = SectionForm(root)
    for entry, value in [(section.exam_id_entry, "CL0TEST"), (section.method_entry, "dixon3pt"),
                         (section.output_dir_entry, "out"), (section.series_entry, "18,19")]:
        entry.insert(0, value)
    section.acquisition_id_entry.delete(0, tk.END)          # drop the grey placeholder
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
