"""Closing MuReport while something is computed: asked first, and what the computation sends back afterwards
is dropped (it used to raise 'application has been destroyed' in the terminal)."""

import sys
import tkinter as tk
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))   # the GUI imports its neighbours as top-level modules
import mureport  # noqa: E402


@pytest.fixture
def app(tk_root, monkeypatch):
    """The parts of the main window closing needs, without building it all (one Tk root per test session)."""
    window = mureport.MainApp.__new__(mureport.MainApp)
    window.root = tk.Toplevel(tk_root)
    window._closed = False
    window._run_btn = tk.Button(window.root)
    window.asked = []
    monkeypatch.setattr(mureport.messagebox, "askyesno",
                        lambda title, message, **kw: window.asked.append(message) or window.answer)
    window.answer = True
    yield window
    if window.root.winfo_exists():
        window.root.destroy()


def test_nothing_computed_closes_without_asking(app):
    app._on_close()
    assert app.asked == [] and not app.root.winfo_exists()


@pytest.mark.parametrize("answer", [True, False])
def test_closing_during_a_computation_is_asked_first(app, answer):
    app._run_btn.config(state="disabled")
    app.answer = answer
    app._on_close()
    assert len(app.asked) == 1
    assert bool(app.root.winfo_exists()) is (not answer)


def test_what_a_computation_sends_after_closing_is_dropped(app, tk_root):
    called = []
    app._later(called.append, "before")
    tk_root.update()
    app._on_close()
    app._later(called.append, "after")       # e.g. the report finishing once MuReport is closed: no error
    tk_root.update()
    assert called == ["before"]
