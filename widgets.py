"""Small canvas-drawn Tk widgets used by the launcher.

The app used to depend on customtkinter for rounded buttons, segments and the
search box. Drawing them directly on Tk canvases removes a 150 ms import from
every launch, drops the Pillow/NumPy import chain, and gives exact control over
hover and disabled states.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

from theme import (
    ACCENT,
    ACCENT_DARK,
    ACCENT_HOVER,
    BG,
    BORDER,
    CARD,
    CARD_HOVER,
    CHIP,
    CHIP_TEXT,
    DIM,
    MUTED,
    PANEL,
    TEXT,
    round_points,
)


def _parent_bg(widget, fallback: str = PANEL) -> str:
    try:
        return str(widget.cget("bg"))
    except Exception:
        return fallback


class Button(tk.Canvas):
    """A rounded flat button with hover, disabled and keyboard invocation."""

    def __init__(
        self,
        master,
        text: str,
        command=None,
        *,
        width: int = 100,
        height: int = 32,
        radius: int = 9,
        font=None,
        fill: str = PANEL,
        hover: str = CARD_HOVER,
        text_color: str = TEXT,
        outline: str = "",
        hover_text_color: str | None = None,
        command_key: bool = True,
    ) -> None:
        bg = _parent_bg(master)
        super().__init__(
            master, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0, cursor="hand2", takefocus=1,
        )
        self._cw, self._ch = width, height
        self._fill, self._hover = fill, hover
        self._text_color = text_color
        self._hover_text_color = hover_text_color or text_color
        self._outline = outline
        self._command = command
        self._text = text
        self._state = "normal"
        self._over = False
        self._pressed = False
        self._shape_id = self.create_polygon(
            round_points(0.5, 0.5, width - 0.5, height - 0.5, radius),
            smooth=True, splinesteps=3, fill=fill, outline=outline,
        )
        self._label_id = self.create_text(
            width / 2, height / 2, text=text, font=font, fill=text_color,
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        if command_key:
            self.bind("<Return>", self._on_key)
            self.bind("<space>", self._on_key)

    # ------------------------------------------------------------- options

    def invoke(self) -> None:
        if self._state == "normal" and self._command is not None:
            self._command()

    def configure(self, cnf=None, **kwargs):
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        if text is not None and text != self._text:
            self._text = text
            self.itemconfigure(self._label_id, text=text)
        if state is not None and state != self._state:
            self._state = state
            self._paint()
        if cnf or kwargs:
            return super().configure(cnf, **kwargs)
        return None

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled")

    # --------------------------------------------------------------- paint

    def _paint(self) -> None:
        if self._state == "disabled":
            fill, outline, ink = PANEL, BORDER, DIM
        else:
            active = self._over or self._pressed
            fill = self._hover if active else self._fill
            outline = self._outline
            ink = self._hover_text_color if active else self._text_color
        self.itemconfigure(self._shape_id, fill=fill, outline=outline)
        self.itemconfigure(self._label_id, fill=ink)
        self.configure(cursor="hand2" if self._state == "normal" else "arrow")

    def _on_key(self, _event=None):
        self.invoke()
        return "break"

    def _on_enter(self, _event=None) -> None:
        self._over = True
        self._paint()

    def _on_leave(self, _event=None) -> None:
        self._over = False
        self._pressed = False
        self._paint()

    def _on_press(self, _event=None) -> None:
        if self._state == "normal":
            self._pressed = True
            self._paint()

    def _on_release(self, event) -> None:
        was = self._pressed
        self._pressed = False
        self._paint()
        if was and 0 <= event.x <= self._cw and 0 <= event.y <= self._ch:
            self.invoke()


class Pill(tk.Canvas):
    """A tiny rounded count badge."""

    def __init__(self, master, text: str = "", *, width: int = 32, height: int = 19,
                 font=None, fill: str = CHIP, ink: str = CHIP_TEXT) -> None:
        bg = _parent_bg(master)
        super().__init__(
            master, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0,
        )
        self._shape_id = self.create_polygon(
            round_points(0.5, 0.5, width - 0.5, height - 0.5, height / 2),
            smooth=True, splinesteps=3, fill=fill, outline="",
        )
        self._label_id = self.create_text(
            width / 2, height / 2, text=text, font=font, fill=ink,
        )
        self._text = text

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.itemconfigure(self._label_id, text=text)


class Segmented(tk.Canvas):
    """A compact segmented control (tab / scope switches)."""

    def __init__(
        self,
        master,
        values,
        variable: tk.StringVar,
        command=None,
        *,
        width: int = 148,
        height: int = 32,
        radius: int = 9,
        font=None,
        track: str = PANEL,
        selected: str = CARD_HOVER,
        hover: str = CARD,
        text: str = TEXT,
        muted: str = MUTED,
    ) -> None:
        bg = _parent_bg(master)
        super().__init__(
            master, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0, cursor="hand2",
        )
        self._values = list(values)
        self._variable = variable
        self._command = command
        self._track_color, self._selected_color = track, selected
        self._hover_color, self._text_color, self._muted = hover, text, muted
        self._hover_index = -1
        self._shapes = []
        self._labels = []
        self._segment = width / max(1, len(self._values))
        self.create_polygon(
            round_points(0.5, 0.5, width - 0.5, height - 0.5, radius),
            smooth=True, splinesteps=3, fill=track, outline=BORDER,
        )
        for index, value in enumerate(self._values):
            x1 = index * self._segment + 2
            x2 = (index + 1) * self._segment - 2
            shape = self.create_polygon(
                round_points(x1, 3, x2, height - 3, 7),
                smooth=True, splinesteps=3, fill=track, outline="",
            )
            label = self.create_text(
                (x1 + x2) / 2, height / 2, text=value,
                font=font, fill=muted,
            )
            self._shapes.append(shape)
            self._labels.append(label)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self._redraw()

    def set(self, value: str) -> None:
        self._variable.set(value)
        self._redraw()

    def _redraw(self) -> None:
        current = self._variable.get()
        for index, value in enumerate(self._values):
            active = value == current
            hovered = index == self._hover_index and not active
            self.itemconfigure(
                self._shapes[index],
                fill=self._selected_color if active else (
                    self._hover_color if hovered else self._track_color
                ),
            )
            self.itemconfigure(
                self._labels[index],
                fill=self._text_color if active else self._muted,
            )

    def _index_at(self, x: float) -> int:
        return max(0, min(len(self._values) - 1, int(x // self._segment)))

    def _on_click(self, event) -> None:
        index = self._index_at(event.x)
        value = self._values[index]
        if value != self._variable.get():
            self._variable.set(value)
            self._redraw()
            if self._command is not None:
                self._command(value)
        else:
            self._redraw()

    def _on_motion(self, event) -> None:
        index = self._index_at(event.x)
        if index != self._hover_index:
            self._hover_index = index
            self._redraw()

    def _on_leave(self, _event=None) -> None:
        if self._hover_index != -1:
            self._hover_index = -1
            self._redraw()


class SearchEntry(tk.Canvas):
    """Rounded search field with a drawn magnifier and a real placeholder."""

    def __init__(
        self,
        master,
        placeholder: str = "",
        *,
        width: int = 400,
        height: int = 34,
        font=None,
        radius: int = 9,
        on_clear=None,
    ) -> None:
        bg = _parent_bg(master)
        super().__init__(
            master, width=width, height=height, bg=bg, bd=0,
            highlightthickness=0, cursor="xterm",
        )
        self._placeholder = placeholder
        self._placeholder_on = False
        self._radius = radius
        self._font = font
        self._on_clear = on_clear
        self._clear_visible = False
        self._clear_hover = False
        self._width = width
        self._shape_id = self.create_polygon(
            round_points(0.5, 0.5, width - 0.5, height - 0.5, radius),
            smooth=True, splinesteps=3, fill=CARD, outline=BORDER,
        )
        # A drawn magnifier keeps the icon crisp at every DPI.
        self.create_oval(12, 12, 20, 20, outline=DIM, width=1)
        self.create_line(19, 19, 23, 23, fill=DIM, width=1)
        self.entry = tk.Entry(
            self, bd=0, highlightthickness=0, relief="flat",
            bg=CARD, fg=TEXT, insertbackground=TEXT,
            font=font, exportselection=False,
        )
        self._window_id = self.create_window(
            30, height / 2, window=self.entry, anchor="w",
            width=width - 58, height=height - 12,
        )
        self._clear_id = self.create_text(
            width - 16, height / 2, text="×", font=font, fill=DIM,
            state="hidden", tags=("clear",),
        )
        # The configure/click handlers belong to the canvas, not the inner
        # Entry: `self.bind` is delegated to the Entry for app shortcuts.
        tk.Canvas.bind(self, "<Configure>", self._layout)
        tk.Canvas.bind(self, "<Button-1>", self._on_click)
        tk.Canvas.bind(self, "<Motion>", self._on_motion)
        tk.Canvas.bind(self, "<Leave>", self._on_leave)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<KeyRelease>", self._sync_clear, add="+")
        if self._placeholder:
            self._show_placeholder()

    def _on_click(self, event) -> None:
        if self._clear_visible and event.x >= self._width - 30:
            self._do_clear()
            return
        self.entry.focus_set()

    def _on_motion(self, event) -> None:
        over = self._clear_visible and event.x >= self._width - 30
        if over != self._clear_hover:
            self._clear_hover = over
            self.configure(cursor="hand2" if over else "xterm")
            self.itemconfigure(self._clear_id, fill=ACCENT if over else DIM)

    def _on_leave(self, _event=None) -> None:
        if self._clear_hover:
            self._clear_hover = False
            self.configure(cursor="xterm")
            self.itemconfigure(self._clear_id, fill=DIM)

    def _do_clear(self) -> None:
        self.entry.delete(0, "end")
        self._placeholder_on = False
        self.entry.configure(fg=TEXT)
        self._sync_clear()
        if self._on_clear is not None:
            self._on_clear()
        self.entry.focus_set()

    # ---------------------------------------------------------- Tk surface

    def get(self) -> str:
        return "" if self._placeholder_on else self.entry.get()

    def insert(self, index, text: str) -> None:
        self._clear_placeholder()
        self.entry.insert(index, text)
        self._sync_clear()

    def delete(self, first, last=None) -> None:
        self._clear_placeholder()
        self.entry.delete(first, last)
        self._sync_clear()

    def focus_set(self) -> None:
        self.entry.focus_set()

    def bind(self, sequence=None, func=None, add=None):
        if sequence is None:
            return super().bind()
        # Keep the widget's own KeyRelease hook when the app binds its filter.
        return self.entry.bind(sequence, func, "+" if add is None else add)

    def configure(self, cnf=None, **kwargs):
        state = kwargs.pop("state", None)
        if state is not None:
            self.entry.configure(state=state)
        if cnf or kwargs:
            return super().configure(cnf, **kwargs)
        return None

    def cget(self, key):
        if key == "state":
            return self.entry.cget("state")
        return super().cget(key)

    def _activate_placeholder(self) -> None:
        if not self.entry.get() and self.focus_get() is not self.entry:
            self._show_placeholder()
        else:
            self._clear_placeholder()

    # -------------------------------------------------------------- drawing

    def _layout(self, event) -> None:
        width, height = max(40, event.width), max(24, event.height)
        self._width = width
        self.coords(
            self._shape_id,
            *round_points(0.5, 0.5, width - 0.5, height - 0.5, self._radius),
        )
        self.coords(self._window_id, 30, height / 2)
        self.coords(self._clear_id, width - 16, height / 2)
        line = max(16, self._font.metrics("linespace") + 4)
        self.itemconfigure(
            self._window_id, width=max(20, width - 58), height=line
        )

    def _show_placeholder(self) -> None:
        if not self._placeholder:
            return
        self._placeholder_on = True
        self.entry.delete(0, "end")
        self.entry.insert(0, self._placeholder)
        self.entry.configure(fg=DIM)
        self._sync_clear()

    def _clear_placeholder(self) -> None:
        if self._placeholder_on:
            self._placeholder_on = False
            self.entry.delete(0, "end")
            self.entry.configure(fg=TEXT)
            self._sync_clear()

    def _sync_clear(self, _event=None) -> None:
        has = not self._placeholder_on and bool(self.entry.get())
        if has != self._clear_visible:
            self._clear_visible = has
            self.itemconfigure(self._clear_id, state="normal" if has else "hidden")
        if not has and self._clear_hover:
            self._clear_hover = False
            self.configure(cursor="xterm")
            self.itemconfigure(self._clear_id, fill=DIM)

    def _on_focus_in(self, _event=None) -> None:
        self._clear_placeholder()
        self.itemconfigure(self._shape_id, outline=ACCENT)

    def _on_focus_out(self, _event=None) -> None:
        self.itemconfigure(self._shape_id, outline=BORDER)
        if not self.entry.get():
            self._show_placeholder()


def ask_text(parent, title: str, prompt: str, font, initial: str = ""):
    """A tiny themed modal prompt; returns the text or None on cancel."""
    win = tk.Toplevel(parent)
    win.withdraw()
    win.title(title)
    win.configure(bg=BG)
    win.resizable(False, False)
    win.transient(parent)
    body = tk.Frame(win, bg=PANEL, padx=20, pady=16)
    body.pack(fill="both", expand=True)
    tk.Label(
        body, text=prompt, font=font, fg=TEXT, bg=PANEL, anchor="w",
    ).pack(fill="x")
    entry = tk.Entry(
        body, font=font, bg=CARD, fg=TEXT, insertbackground=TEXT,
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=BORDER, highlightcolor=ACCENT,
    )
    entry.pack(fill="x", pady=(10, 14), ipady=6)
    if initial:
        entry.insert(0, initial)
        entry.select_range(0, "end")
        entry.icursor("end")
    result = {"value": None}

    def ok() -> None:
        result["value"] = entry.get()
        win.destroy()

    def cancel() -> None:
        win.destroy()

    row = tk.Frame(body, bg=PANEL)
    row.pack(fill="x")
    Button(
        row, "确定", ok, width=76, height=30, font=font,
        fill=ACCENT, hover=ACCENT_HOVER, text_color=ACCENT_DARK,
    ).pack(side="right")
    Button(
        row, "取消", cancel, width=76, height=30, font=font,
        fill=PANEL, hover=CARD_HOVER, text_color=MUTED, outline=BORDER,
    ).pack(side="right", padx=(0, 8))
    win.bind("<Return>", lambda _e: ok())
    win.bind("<Escape>", lambda _e: cancel())
    win.protocol("WM_DELETE_WINDOW", cancel)
    win.update_idletasks()
    _dark_titlebar(win)
    px, py = parent.winfo_rootx(), parent.winfo_rooty()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    win.geometry(f"+{max(0, px + (pw - w) // 2)}+{max(0, py + (ph - h) // 3)}")
    win.deiconify()
    entry.focus_set()
    win.grab_set()
    parent.wait_window(win)
    return result["value"]


def _dark_titlebar(window) -> None:
    if not sys.platform.startswith("win"):
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        for attr in (20, 19):
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


def round_corners(panel: tk.Frame, radius: int = 16, fill: str = PANEL,
                  outer: str = BG) -> None:
    """Clip a rectangular frame's corners with four antialiased overlays.

    Tk has no border-radius, and insetting every child by the radius would
    change the layout. Small pixel images on top of the frame keep the layout
    intact while blending the corner pixels into the window background.
    """
    labels = []
    for vertical in ("n", "s"):
        for horizontal in ("w", "e"):
            image = tk.PhotoImage(width=radius, height=radius)
            rows = []
            for y in range(radius):
                row = []
                for x in range(radius):
                    # Arc centers in corner-local coordinates.
                    cx = radius if horizontal == "w" else 0
                    cy = radius if vertical == "n" else 0
                    dx = x + 0.5 - cx if horizontal == "w" else cx - (x + 0.5)
                    dy = y + 0.5 - cy if vertical == "n" else cy - (y + 0.5)
                    dist = (dx * dx + dy * dy) ** 0.5
                    coverage = max(0.0, min(1.0, radius - dist + 0.5))
                    row.append(_blend(outer, fill, coverage))
                rows.append("{" + " ".join(row) + "}")
            image.put(" ".join(rows))
            label = tk.Label(
                panel, image=image, bg=fill, bd=0, highlightthickness=0,
            )
            label._corner_image = image
            labels.append(label)
    labels[0].place(x=0, rely=0)
    labels[1].place(relx=1.0, rely=0, anchor="ne")
    labels[2].place(x=0, rely=1.0, anchor="sw")
    labels[3].place(relx=1.0, rely=1.0, anchor="se")
    for label in labels:
        label.lift()
    panel._corner_labels = labels


def _blend(outer: str, inner: str, amount: float) -> str:
    amount = max(0.0, min(1.0, amount))
    a = tuple(int(outer[i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(inner[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(
        int(round(x + (y - x) * amount)) for x, y in zip(a, b)
    )
