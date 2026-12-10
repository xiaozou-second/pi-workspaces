"""Lightweight canvas widgets that stand in for the heavy CTk ones."""

from __future__ import annotations

import tkinter as tk

from customtkinter.windows.widgets.scaling import ScalingTracker

from theme import BORDER, CARD, CARD_HOVER, DIM, PANEL, TEXT, round_points


class CanvasButton(tk.Canvas):
    """Rounded button drawn on one canvas: two items instead of CTk's stack.

    CTkButton builds a canvas, a label and dozens of Tcl configure round-trips;
    on X11 that is ~15 ms per button. This keeps the same look and a
    text/state-compatible `configure`/`cget` for the callers that tweak labels.
    """

    def __init__(
        self,
        master,
        text: str = "",
        command=None,
        *,
        width: int = 100,
        height: int = 34,
        radius: int = 9,
        font=None,
        bg: str = PANEL,
        fg_color: str = CARD,
        hover_color: str = CARD_HOVER,
        text_color: str = TEXT,
        border_width: int = 0,
        border_color: str = BORDER,
        text_color_disabled: str = DIM,
    ) -> None:
        # CTk widgets scale both themselves and their fonts for HiDPI monitors.
        scale = ScalingTracker.get_widget_scaling(master)
        if scale != 1:
            width, height, radius = (round(v * scale) for v in (width, height, radius))
            if hasattr(font, "create_scaled_tuple"):
                font = font.create_scaled_tuple(scale)
        super().__init__(
            master, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0, cursor="hand2",
        )
        self._command = command
        self._text = text
        self._state = "normal"
        self._fg_color = fg_color or bg
        self._hover_color = hover_color
        self._text_color = text_color
        self._text_color_disabled = text_color_disabled
        self._border_color = border_color
        self._border_width = border_width
        self._hovered = False

        half = height / 2
        self._shape = self.create_polygon(
            round_points(0.5, 0.5, width - 0.5, height - 0.5, min(radius, half - 1)),
            smooth=True, splinesteps=3,
            fill=self._fg_color,
            outline=border_color if border_width else "",
            width=border_width or 0,
        )
        self._label = self.create_text(
            width / 2, half, text=text, font=font, fill=text_color, anchor="center",
        )
        self.bind("<Enter>", lambda _e: self._paint(True))
        self.bind("<Leave>", lambda _e: self._paint(False))
        self.bind("<Button-1>", self._clicked)

    # ------------------------------------------------------------ appearance

    def _paint(self, hovered: bool | None = None, text: str | None = None) -> None:
        if hovered is not None:
            self._hovered = hovered
        if text is not None:
            self._text = text
        disabled = self._state != "normal"
        fill = self._fg_color
        if not disabled and self._hovered and self._hover_color:
            fill = self._hover_color
        self.itemconfigure(
            self._shape, fill=fill,
            outline=self._border_color if self._border_width else "",
        )
        self.itemconfigure(self._label, text=self._text)
        self.itemconfigure(
            self._label,
            fill=self._text_color_disabled if disabled else self._text_color,
        )
        self.configure(cursor="arrow" if disabled else "hand2")

    def _clicked(self, _event=None) -> None:
        if self._state == "normal" and self._command is not None:
            self._command()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif cnf is not None:
            return super().configure(cnf, **kw)
        text = kw.pop("text", None)
        state = kw.pop("state", None)
        if kw:
            super().configure(**kw)
        if text is not None or state is not None:
            if state is not None:
                self._state = str(state)
            self._paint(text=None if text is None else str(text))

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)
