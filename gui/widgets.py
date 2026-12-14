"""
gui/widgets.py
Small reusable widget helpers shared by the MuReport windows.
"""

import threading
import tkinter as tk
from tkinter import ttk


def make_shadow_button(parent, text, command, bg, fg, active_bg, width=None,
                        offset=3, shadow_color="#b9bcc2"):
    """A tk.Button with a simple offset-frame drop shadow.

    Tkinter has no native box-shadow, so this fakes one: a plain darker Frame
    sits a few pixels behind the button (via place()), peeking out on the
    bottom-right edge.

    Returns (container, button): grid/pack the container, not the button.
    """
    container = tk.Frame(parent, bg=parent.cget("bg"))

    btn = tk.Button(
        container, text=text, command=command,
        bg=bg, fg=fg, activebackground=active_bg, activeforeground=fg,
        relief="flat", width=width,
    )
    btn.update_idletasks()
    w = btn.winfo_reqwidth()
    h = btn.winfo_reqheight()
    container.config(width=w + offset, height=h + offset)

    shadow = tk.Frame(container, bg=shadow_color, width=w, height=h)
    shadow.place(x=offset, y=offset)
    btn.place(x=0, y=0, width=w, height=h)
    btn.lift()  # btn was created before shadow, so it stacks *below* it by default; force it back on top

    return container, btn


def bring_back(window):
    """Show again a window that is already open (raised, focused, given a short shake) instead of opening another."""
    window.deiconify()
    window.lift()
    window.focus_force()
    window.bell()
    x, y = window.winfo_x(), window.winfo_y()
    for i, dx in enumerate((12, -12, 9, -9, 5, -5, 0)):
        window.after(40 * i, lambda dx=dx: window.winfo_exists() and window.geometry(f"+{x + dx}+{y}"))


def in_background(top, work, done):
    """Run work() in a thread, then done(result, error) back on the Tk thread. For what takes seconds (a PACS
    search, results read on the network share): MuReport must not freeze. Nothing is called if top was closed."""
    box = {}

    def target():
        try:
            box["result"] = work()
        except Exception as error:      # shown to the user by done(); not raised in a thread where nobody sees it
            box["error"] = error
    thread = threading.Thread(target=target, daemon=True)
    thread.start()

    def poll():
        if not top.winfo_exists():
            return
        if thread.is_alive():
            top.after(100, poll)
            return
        done(box.get("result"), box.get("error"))
    top.after(100, poll)


class BusyLine:
    """A message with a small bar going back and forth, so the user sees something is being searched or read."""

    def __init__(self, parent, bg, fg, style=None):
        self.frame = tk.Frame(parent, bg=bg)
        self.label = tk.Label(self.frame, text="", bg=bg, fg=fg, anchor="w")
        self.label.pack(side=tk.LEFT)
        self.bar = ttk.Progressbar(self.frame, mode="indeterminate", length=120,
                                   **({"style": style} if style else {}))

    def show(self, text):
        self.label.config(text=text)
        self.bar.pack(side=tk.LEFT, padx=10)
        self.bar.start(15)

    def hide(self):
        self.label.config(text="")
        self.bar.stop()
        self.bar.pack_forget()


_scrolled = []   # canvases of the ScrollFrames alive: the mouse wheel scrolls the one under the pointer
_wheel_bound = False


def _on_wheel(event):
    """One handler for every window: X11 sends Button-4/5 (xpra at the station), Windows sends MouseWheel."""
    path = str(event.widget)
    for canvas in list(_scrolled):
        try:
            if not canvas.winfo_exists():
                _scrolled.remove(canvas)
                continue
            if path.startswith(str(canvas)) and canvas.yview() != (0.0, 1.0):   # content taller than the window
                step = -1 if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0 else 1
                canvas.yview_scroll(step * 3, "units")
                return
        except tk.TclError:
            _scrolled.remove(canvas)


class ScrollFrame:
    """A part of a window that scrolls (bar on the right, mouse wheel) when its content is taller than the window.
    Put the content in .inner; pack .outer where the part goes."""

    def __init__(self, parent, bg):
        self.outer = tk.Frame(parent, bg=bg)
        self.canvas = tk.Canvas(self.outer, bg=bg, highlightthickness=0)
        bar = ttk.Scrollbar(self.outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        global _wheel_bound
        if not _wheel_bound:
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                parent.bind_all(sequence, _on_wheel, add="+")
            _wheel_bound = True
        _scrolled.append(self.canvas)


def fit_to_screen(window, width, height):
    """Size a window as asked, but never larger than the screen (xpra: what is off screen can't be reached)."""
    window.update_idletasks()
    width = min(width, window.winfo_screenwidth() - 40)
    height = min(height, window.winfo_screenheight() - 80)
    window.geometry(f"{width}x{height}+20+20")
