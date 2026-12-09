"""A light vertical scroll area with an overlay scrollbar.

Two jobs: keep Tk from creating a heavyweight scrollbar widget per area, and
scroll with the wheel on X11, where Tk reports buttons 4/5 instead of
`<MouseWheel>`.
"""

from __future__ import annotations

import sys
import tkinter as tk

from theme import ACCENT, PANEL, round_points

WHEEL_PIXELS = 48       # pixels per detent; touchpads send fractions of 120
BAR_WIDTH = 6
THUMB_MIN = 28
THUMB_IDLE = "#4a3a5e"
THUMB_HOVER = ACCENT


class ScrollArea(tk.Frame):
    """Inner frame on a canvas, with a thin overlay scrollbar on the right.

    The instance is the content frame itself, so
    children pack into it normally; `grid`/`pack`/`place` place the outer box.
    """

    def __init__(self, master, bg: str = PANEL) -> None:
        self._parent_frame = tk.Frame(master, bg=bg, bd=0, highlightthickness=0)
        canvas = tk.Canvas(
            self._parent_frame, bg=bg, bd=0, highlightthickness=0,
            yscrollincrement=1,
        )
        bar = tk.Canvas(
            self._parent_frame, width=BAR_WIDTH, bg=bg, bd=0,
            highlightthickness=0, cursor="arrow",
        )
        tk.Frame.__init__(self, master=canvas, bg=bg, bd=0, highlightthickness=0)
        self._parent_canvas = canvas
        self._bar = bar
        self._window = canvas.create_window(0, 0, window=self, anchor="nw")
        self._thumb = bar.create_polygon(
            round_points(2, 0, BAR_WIDTH - 2, 0, 2), smooth=True, splinesteps=3,
            fill=THUMB_IDLE, outline="",
        )
        self._wheel_acc = 0.0

        self._parent_frame.grid_columnconfigure(0, weight=1)
        self._parent_frame.grid_rowconfigure(0, weight=1)
        canvas.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=self._sync_thumb)
        self.bind("<Configure>", self._sync_region)
        canvas.bind("<Configure>", self._fit_window)

        bar.bind("<Configure>", lambda _e: self._resize_thumb())
        bar.bind("<Button-1>", self._bar_press)
        bar.bind("<B1-Motion>", self._bar_drag)
        bar.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_drag", None))
        bar.bind("<Enter>", lambda _e: self._hover_thumb(True))
        bar.bind("<Leave>", lambda _e: self._hover_thumb(False))
        self._drag = None
        self._region = None
        self._thumb_span_cache = None

        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self._parent_frame.bind_all(sequence, self._wheel, add="+")

    # ------------------------------------------------------------ placement

    def grid(self, **kwargs):
        return self._parent_frame.grid(**kwargs)

    def pack(self, **kwargs):
        return self._parent_frame.pack(**kwargs)

    def place(self, **kwargs):
        return self._parent_frame.place(**kwargs)

    def grid_remove(self):
        return self._parent_frame.grid_remove()

    # ----------------------------------------------------------- scrolling

    def _sync_region(self, _event=None) -> None:
        """Never let the region end above the viewport, so short lists sit still."""
        canvas = self._parent_canvas
        bbox = canvas.bbox("all")
        if not bbox:
            return
        width = max(bbox[2], canvas.winfo_width())
        height = max(bbox[3], canvas.winfo_height())
        region = (0, 0, width, height)
        if region != self._region:
            self._region = region
            canvas.configure(scrollregion=region)
        if bbox[3] <= canvas.winfo_height():
            canvas.yview_moveto(0)

    def _fit_window(self, event) -> None:
        self._parent_canvas.itemconfigure(self._window, width=event.width)
        self._sync_region()
        self._thumb_span_cache = None
        self._sync_thumb(*self._parent_canvas.yview())

    def _resize_thumb(self) -> None:
        self._thumb_span_cache = None
        self._sync_thumb(*self._parent_canvas.yview())

    def _sync_thumb(self, first: str, last: str) -> None:
        first, last = float(first), float(last)
        needs = first > 0.0 or last < 1.0
        self._bar.itemconfigure(self._thumb, state="normal" if needs else "hidden")
        if not needs:
            return
        span = (first, last)
        if span == self._thumb_span_cache:
            return
        self._thumb_span_cache = span
        top, bottom = self._thumb_span(first, last)
        self._bar.coords(
            self._thumb, *round_points(1, top, BAR_WIDTH - 1, bottom, 2)
        )

    def _thumb_span(self, first: float, last: float) -> tuple[int, int]:
        """Thumb pixels in the 1px-per-viewport track, floored at THUMB_MIN."""
        height = max(1, self._parent_canvas.winfo_height())
        top = int(first * height)
        bottom = int(last * height)
        if bottom - top < THUMB_MIN:
            middle = (top + bottom) // 2
            top = middle - THUMB_MIN // 2
            bottom = top + THUMB_MIN
            if bottom > height:
                bottom = height
                top = max(0, bottom - THUMB_MIN)
        return max(0, top), min(height, bottom)

    def _inside(self, event) -> bool:
        """True when the event came from this area; wheel is bound on `all`."""
        widget = getattr(event, "widget", None)
        while widget is not None:
            if widget is self._parent_frame:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _wheel(self, event) -> None:
        if not self._inside(event):
            return
        if getattr(event, "num", 0) in (4, 5):
            self._wheel_acc = -WHEEL_PIXELS if event.num == 4 else WHEEL_PIXELS
        else:
            delta = getattr(event, "delta", 0)
            if not delta:
                return
            if sys.platform == "darwin":
                self._wheel_acc += -delta * WHEEL_PIXELS
            else:
                self._wheel_acc += -delta * WHEEL_PIXELS / 120
        step = int(self._wheel_acc)
        if not step:
            return
        self._wheel_acc -= step
        self._parent_canvas.yview_scroll(step, "units")

    # ----------------------------------------------------------- scrollbar

    def _hover_thumb(self, hover: bool) -> None:
        self._bar.itemconfigure(
            self._thumb, fill=THUMB_HOVER if hover else THUMB_IDLE
        )

    def _bar_press(self, event) -> None:
        first, last = self._parent_canvas.yview()
        top, bottom = self._thumb_span(first, last)
        if top <= event.y <= bottom:
            self._drag = (event.y, first)
            return
        self._drag = None
        page = (last - first) or 1.0
        self._parent_canvas.yview_moveto(
            max(0.0, min(1.0, first - page if event.y < top else first + page))
        )

    def _bar_drag(self, event) -> None:
        if not self._drag:
            return
        start_y, first = self._drag
        height = max(1, self._parent_canvas.winfo_height())
        self._parent_canvas.yview_moveto(
            max(0.0, min(1.0, first + (event.y - start_y) / height))
        )
