"""Shared colors, fonts and small Tk helpers."""

from __future__ import annotations

import math
import sys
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
if sys.platform.startswith("win"):
    FONT = "Microsoft YaHei UI"
    FONT_TITLE = "Segoe UI Variable Display"
else:
    FONT = "Noto Sans CJK SC"
    FONT_TITLE = "Noto Sans CJK SC"
# First installed family wins; Tk stretches CJK with whichever is available.
FONT_FALLBACKS = (
    "Noto Sans CJK SC", "Source Han Sans SC", "Noto Sans CJK TC",
    "WenQuanYi Micro Hei", "DejaVu Sans", "Liberation Sans",
)
TITLE_FALLBACKS = FONT_FALLBACKS
MAX_SESSION_CARDS = 120
CARD_BATCH = 8


def round_points(x1: float, y1: float, x2: float, y2: float, radius: float,
                 steps: int = 4) -> list[float]:
    """Smooth polygon points for a rounded rectangle (Tk canvas has no radius)."""
    radius = max(0.0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    if radius < 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    quarter = math.pi / 2
    corners = (
        (x1 + radius, y1 + radius, math.pi),
        (x2 - radius, y1 + radius, 1.5 * math.pi),
        (x2 - radius, y2 - radius, 0.0),
        (x1 + radius, y2 - radius, 0.5 * math.pi),
    )
    points: list[float] = []
    for cx, cy, start in corners:
        for step in range(steps + 1):
            angle = start + quarter * step / steps
            points += [cx + radius * math.cos(angle), cy + radius * math.sin(angle)]
    return points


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
