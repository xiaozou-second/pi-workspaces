"""Shared colors, fonts and small Tk helpers."""

from __future__ import annotations

import tkinter.font as tkfont

BG = "#16121d"
PANEL = "#1c1627"
CARD = "#221a30"
CARD_HOVER = "#2b223d"
SELECTED = "#2c2039"
BORDER = "#362c4a"
SPINE = "#3a2d50"
CHIP = "#2a2138"
CHIP_TEXT = "#c9b7e6"
BADGE = "#32233f"
PILL_BORDER = "#4a3a5e"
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


def elide(font: tkfont.Font, text: str, width: int) -> str:
    """Clip text on the right so it fits `width` pixels."""
    if not text:
        return ""
    if width <= 8:
        return "…" if text else ""
    if font.measure(text) <= width:
        return text
    tail = "…"
    room = width - font.measure(tail)
    if room <= 0:
        return tail
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if font.measure(text[:mid]) <= room:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + tail


def elide_middle(font: tkfont.Font, text: str, width: int) -> str:
    """Keep both ends of a long path visible."""
    if not text:
        return ""
    if width <= 8:
        return "…"
    if font.measure(text) <= width:
        return text
    tail = "…"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        head = (mid + 1) // 2
        rest = mid - head
        probe = text[:head] + tail + (text[-rest:] if rest else "")
        if font.measure(probe) <= width:
            low = mid
        else:
            high = mid - 1
    head = (low + 1) // 2
    rest = low - head
    return text[:head] + tail + (text[-rest:] if rest else "")
