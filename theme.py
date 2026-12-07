"""Shared colors, fonts and small Tk helpers."""

from __future__ import annotations

import tkinter as tk

BG = "#16121d"
PANEL = "#1c1627"
CARD = "#221a30"
CARD_HOVER = "#2b223d"
SELECTED = "#2c2039"
BORDER = "#362c4a"
TEXT = "#f3edff"
MUTED = "#b9b1cc"
DIM = "#8f88a6"
ACCENT = "#ff8fc7"
ACCENT_HOVER = "#ffa8d4"
ACCENT_DARK = "#1a1220"
ROSE = "#ff7a90"
FONT = "Microsoft YaHei UI"
FONT_TITLE = "Segoe UI Variable Display"
MAX_SESSION_CARDS = 120


def bind_click(widget, command, double=None, right=None):
    widget.bind("<Button-1>", lambda _e: command())
    if double:
        widget.bind("<Double-Button-1>", lambda _e: double())
    if right:
        widget.bind("<Button-3>", lambda e: right(e))
    try:
        widget.configure(cursor="hand2")
    except Exception:
        pass
