"""界面主题与小部件。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = "#EEF3F8"
CARD = "#FFFFFF"
CARD_ALT = "#F8FAFC"
BORDER = "#DCE5EF"
TEXT = "#0F172A"
MUTED = "#64748B"
FAINT = "#94A3B8"
ACCENT = "#2563EB"
ACCENT_DARK = "#1D4ED8"
ACCENT_SOFT = "#EFF6FF"
GREEN = "#059669"
GREEN_SOFT = "#ECFDF5"
RED = "#DC2626"
RED_SOFT = "#FEF2F2"
AMBER = "#B45309"
AMBER_SOFT = "#FFFBEB"

LOCK_BG = "#080F1F"
LOCK_CARD = "#111C33"
LOCK_BORDER = "#21314F"
LOCK_TEXT = "#E8EEF9"
LOCK_MUTED = "#93A4C0"
LOCK_ACCENT = "#60A5FA"

FONT_FAMILY = "Microsoft YaHei UI"


def font(size: int = 10, weight: str = "normal") -> tuple:
    return (FONT_FAMILY, size, weight)


def apply_theme(root: tk.Misc) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", font=font(10))
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT, font=font(10))
    style.configure("Card.TLabel", background=CARD, foreground=TEXT, font=font(10))
    style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=font(9))
    style.configure("BG.TLabel", background=BG, foreground=MUTED, font=font(9))

    style.configure(
        "TNotebook",
        background=BG,
        borderwidth=0,
        tabmargins=(0, 6, 0, 0),
        padding=0,
    )
    style.configure(
        "TNotebook.Tab",
        background=BG,
        foreground=MUTED,
        padding=(22, 10),
        font=font(10, "bold"),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", CARD), ("active", "#E4ECF6")],
        foreground=[("selected", ACCENT), ("active", TEXT)],
    )

    style.configure("TSeparator", background=BORDER)

    style.configure(
        "Accent.TButton",
        background=ACCENT,
        foreground="#FFFFFF",
        borderwidth=0,
        focusthickness=0,
        padding=(16, 9),
        font=font(10, "bold"),
    )
    style.map(
        "Accent.TButton",
        background=[("active", ACCENT_DARK), ("disabled", "#A9C4F5")],
        foreground=[("disabled", "#F4F8FF")],
    )

    style.configure(
        "Ghost.TButton",
        background=CARD,
        foreground=TEXT,
        borderwidth=1,
        focusthickness=0,
        padding=(12, 8),
        font=font(9),
    )
    style.map(
        "Ghost.TButton",
        background=[("active", "#F1F5F9")],
        bordercolor=[("!disabled", BORDER)],
    )

    style.configure(
        "Danger.TButton",
        background=CARD,
        foreground=RED,
        borderwidth=1,
        padding=(12, 8),
        font=font(9),
    )
    style.map("Danger.TButton", background=[("active", RED_SOFT)])

    style.configure(
        "Card.TRadiobutton",
        background=CARD,
        foreground=TEXT,
        font=font(10),
        padding=(0, 6),
    )
    style.map(
        "Card.TRadiobutton",
        background=[("active", CARD)],
        indicatorcolor=[("selected", ACCENT), ("!selected", "#CBD5E1")],
    )
    style.configure(
        "Card.TCheckbutton",
        background=CARD,
        foreground=TEXT,
        font=font(9),
        padding=(0, 3),
    )
    style.map(
        "Card.TCheckbutton",
        background=[("active", CARD)],
        indicatorcolor=[("selected", ACCENT), ("!selected", "#CBD5E1")],
    )
    style.configure(
        "Card.TCombobox",
        fieldbackground="#FFFFFF",
        background="#FFFFFF",
        foreground=TEXT,
        arrowcolor=MUTED,
        bordercolor=BORDER,
        padding=(6, 4),
    )
    style.configure(
        "Card.Horizontal.TScale",
        background=ACCENT,
        troughcolor="#E2E8F0",
        bordercolor=CARD,
        lightcolor=CARD,
        darkcolor=CARD,
        sliderlength=18,
        sliderthickness=16,
    )
    style.map(
        "Card.Horizontal.TScale",
        background=[("active", ACCENT_DARK)],
    )

    style.configure("TEntry", padding=(8, 7), fieldbackground="#FFFFFF")
    return style


def card(parent: tk.Misc, **kwargs) -> tk.Frame:
    return tk.Frame(
        parent,
        bg=CARD,
        highlightbackground=BORDER,
        highlightcolor=BORDER,
        highlightthickness=1,
        bd=0,
        **kwargs,
    )


def label(
    parent: tk.Misc,
    text: str,
    size: int = 10,
    weight: str = "normal",
    fg: str = TEXT,
    bg: str = CARD,
    **kwargs,
) -> tk.Label:
    return tk.Label(
        parent,
        text=text,
        font=font(size, weight),
        fg=fg,
        bg=bg,
        anchor="w",
        justify="left",
        **kwargs,
    )


def chip(
    parent: tk.Misc,
    text: str,
    fg: str = ACCENT,
    bg: str = ACCENT_SOFT,
    size: int = 9,
) -> tk.Label:
    return tk.Label(
        parent,
        text=text,
        font=font(size, "bold"),
        fg=fg,
        bg=bg,
        padx=9,
        pady=3,
    )


def hline(parent: tk.Misc, bg: str = BORDER) -> tk.Frame:
    return tk.Frame(parent, bg=bg, height=1)


class ScrollableFrame(tk.Frame):
    """带纵向滚动条的容器，鼠标滚轮只在指针位于容器内时生效。"""

    def __init__(self, parent: tk.Misc, bg: str = BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw"
        )
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.winfo_toplevel().bind_all("<MouseWheel>", self._on_wheel, add="+")

    def _on_inner_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_wheel(self, event) -> None:
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None:
            if widget is self.canvas:
                delta = int(event.delta)
                if delta == 0:
                    return
                step = int(-delta / 120) or (-1 if delta > 0 else 1)
                self.canvas.yview_scroll(step, "units")
                return
            widget = getattr(widget, "master", None)

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0.0)
