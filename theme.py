"""Shared colors, fonts and small Tk helpers."""

from __future__ import annotations

import math
import sys
import tkinter.font as tkfont

BG = "#120d1a"
PANEL = "#191222"
CARD = "#20172c"
CARD_HOVER = "#2a1e3b"
SELECTED = "#2e2040"
BORDER = "#362a49"
SPINE = "#3f3060"
CHIP = "#2a2038"
CHIP_TEXT = "#cfbdec"
BADGE = "#31233f"
PILL_BORDER = "#4c3a63"
TEXT = "#f5efff"
MUTED = "#bdb4d0"
DIM = "#8d84a5"
ACCENT = "#ff8fc7"
ACCENT_HOVER = "#ffacd6"
ACCENT_DARK = "#1c1020"
ROSE = "#ff7f93"
TEAL = "#7ee2b8"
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
_MEASURE_LIMIT = 4096


def measure(font: tkfont.Font, text: str) -> int:
    """Cached pixel width; Tk font measurement is a relatively slow Tcl call."""
    cache = getattr(font, "_pi_widths", None)
    if cache is None:
        cache = {}
        try:
            font._pi_widths = cache
        except Exception:
            return font.measure(text)
    width = cache.get(text)
    if width is None:
        width = font.measure(text)
        if len(cache) >= _MEASURE_LIMIT:
            cache.clear()
        cache[text] = width
    return width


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
    """Clip text on the right so it fits `width` pixels.

    The old binary search measured ~8 distinct prefixes per title. A cached
    average-width estimate plus a short local search needs 2-4 measurements
    and keeps the same pixel-exact result.
    """
    if not text:
        return ""
    if width <= 8:
        return "…"
    if measure(font, text) <= width:
        return text
    tail = "…"
    room = width - measure(font, tail)
    if room <= 0:
        return tail
    sample = text[:min(24, len(text))]
    per = measure(font, sample) / len(sample)
    guess = len(text) - 1 if per <= 0 else int(room / per)
    low = max(0, min(guess - 3, len(text) - 1))
    high = min(len(text), guess + 4)
    if measure(font, text[:low].rstrip()) > room:
        low, high = 0, low
    elif high < len(text) and measure(font, text[:high].rstrip()) <= room:
        low, high = high, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if measure(font, text[:mid].rstrip()) <= room:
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
    if measure(font, text) <= width:
        return text
    tail = "…"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        head = (mid + 1) // 2
        rest = mid - head
        probe = text[:head] + tail + (text[-rest:] if rest else "")
        if measure(font, probe) <= width:
            low = mid
        else:
            high = mid - 1
    head = (low + 1) // 2
    rest = low - head
    return text[:head] + tail + (text[-rest:] if rest else "")
