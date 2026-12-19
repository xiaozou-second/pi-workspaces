"""Incremental Tk row rendering mixed into the launcher window."""

from __future__ import annotations

import time
import tkinter as tk
from datetime import date
from pathlib import Path

import core
from theme import (
    ACCENT,
    ACCENT_DARK,
    AVATAR_INK,
    BADGE,
    BORDER,
    CARD,
    CARD_BATCH,
    CARD_HOVER,
    CHIP,
    CHIP_TEXT,
    DIM,
    LINE,
    MAX_SESSION_CARDS,
    MUTED,
    PANEL,
    PILL_BORDER,
    ROSE,
    SELECT_BORDER,
    SELECTED,
    SEP,
    SPINE,
    SURFACE,
    AMBER,
    TEAL,
    TEXT,
    TEXT_SOFT,
    VIOLET,
    mix,
    elide,
    elide_middle,
    measure,
    round_points,
)


from widgets import Button, Tooltip


def _cfg(widget, **options) -> None:
    """Configure only changed options; every Tk configure costs a round trip."""
    changed = {key: value for key, value in options.items() if widget.cget(key) != value}
    if changed:
        widget.configure(**changed)


_CARD_PAD = 10
_CARD_GAP = 1
_PILL_INSET = 14
_RADIUS = 16
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _group_for(ts: float) -> str:
    days = (date.today() - date.fromtimestamp(ts)).days
    if days <= 0:
        return "今天"
    if days == 1:
        return "昨天"
    if days < 7:
        return "本周"
    return "更早"


def _clock(ts: float, group: str) -> str:
    """Date caption for a card; the group header already names the day."""
    when = time.localtime(ts)
    if group in ("今天", "昨天"):
        return time.strftime("%H:%M", when)
    if group == "本周":
        return f"{_WEEKDAYS[when.tm_wday]} {time.strftime('%H:%M', when)}"
    if when.tm_year == date.today().year:
        return time.strftime("%m-%d", when)
    return time.strftime("%Y-%m-%d", when)


def _round(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
           radius: float, **options) -> int:
    return canvas.create_polygon(
        round_points(x1, y1, x2, y2, radius),
        smooth=True, splinesteps=3, **options,
    )


def _reshape(canvas: tk.Canvas, item: int, x1: float, y1: float, x2: float,
             y2: float, radius: float) -> None:
    canvas.coords(item, *round_points(x1, y1, x2, y2, radius))


def _card_box(app) -> dict:
    """Card metrics from font linespaces so layout follows the desktop DPI."""
    box = getattr(app, "_card_box_cache", None)
    if box is None:
        title_h = app.k_title.metrics("linespace") + 4
        sub_h = app.k_sub.metrics("linespace") + 4
        box = {
            "inner": 2 + _CARD_PAD * 2 + title_h + _CARD_GAP + sub_h,
            "title_y": 1 + _CARD_PAD + title_h / 2,
            "sub_y": 1 + _CARD_PAD + title_h + _CARD_GAP + sub_h / 2,
            "badge_w": max(30, app.k_badge.measure("ππ")),
            "badge_h": app.k_badge.metrics("linespace") + 4,
            "pill_w": app.k_open.measure("打开") + 24,
            "pill_h": app.k_open.metrics("linespace") + 8,
        }
        app._card_box_cache = box
    return box


class _SessionCard:
    """One reusable session card drawn on a single canvas.

    A canvas plus a handful of items replaces the widgets the card used to be:
    creating and laying out Tk labels dominates a fresh workspace click, while
    canvas items cost a fraction of that on both X11 and Windows.
    """

    __slots__ = (
        "app", "frame", "session", "title_text", "meta_text", "meta_parts",
        "badge_color", "badge_text", "last_open", "packed", "painted",
        "hovered", "active", "box", "width", "text_w", "text_x", "drawn",
        "card_item", "badge_box", "badge_item", "title_item", "sub_items",
        "sub_dot", "pill", "pill_item", "tooltip",
    )

    def __init__(self, parent, app) -> None:
        self.app = app
        self.session = None
        self.title_text = ""
        self.meta_text = ""
        self.meta_parts = []
        self.badge_color = ACCENT
        self.badge_text = "π"
        self.last_open = 0.0
        self.packed = False
        self.painted = None
        self.hovered = False
        self.active = False
        self.drawn = None
        self.width = 0
        self.text_w = 0
        self.text_x = 0
        self.box = _card_box(app)

        canvas = tk.Canvas(
            parent, bg=PANEL, bd=0, highlightthickness=0,
            height=self.box["inner"], cursor="hand2",
        )
        self.frame = canvas
        self.card_item = _round(
            canvas, 0.5, 0.5, 100, 100, _RADIUS,
            fill=CARD, outline=BORDER, width=1,
        )
        self.badge_box = _round(canvas, 0, 0, 0, 0, 9, fill=BADGE, outline="")
        self.badge_item = canvas.create_text(
            0, 0, text="π", font=app.k_badge, fill=ACCENT
        )
        self.title_item = canvas.create_text(
            0, 0, text="", font=app.k_title, fill=TEXT, anchor="w"
        )
        # Meta is drawn as colored chips (clock / count / model) on one line;
        # items are created on demand and hidden when unused.
        self.sub_dot = canvas.create_oval(
            0, 0, 0, 0, fill=VIOLET, outline="", state="hidden"
        )
        self.sub_items: list[int] = []
        self.pill = _round(canvas, 0, 0, 0, 0, 19, fill=CARD, outline=PILL_BORDER)
        self.pill_item = canvas.create_text(
            0, 0, text="打开", font=app.k_open, fill=MUTED
        )

        self.tooltip = Tooltip(canvas, self._preview)
        canvas.bind("<Button-1>", lambda _e: self._open())
        # Pop on release: X11 Tk also sends the release to the menu, which
        # would immediately activate the first item under the pointer.
        canvas.bind("<ButtonRelease-3>", lambda e: self._menu(e))
        canvas.bind("<Enter>", lambda _e: self._paint(True))
        canvas.bind("<Leave>", lambda _e: self._paint(False))
        canvas.bind("<Configure>", lambda _e: self._draw())
        self._layout()

    # ------------------------------------------------------------------ state

    def set_session(self, session: core.Session | None) -> None:
        self.session = session
        if session is None:
            title_text = ""
            meta_text = ""
            parts = []
            color = ACCENT
            badge_text = "π"
        else:
            title_text = self.app._session_title(session)
            if self.app._is_favorite(session):
                title_text = f"★ {title_text}"
            parts = self._meta_parts_for(session)
            meta_text = " · ".join(text for text, _color, _dot in parts)
            color = self._badge_for(session)
            badge_text = self._badge_text_for(session)
        changed = False
        if color != self.badge_color:
            self.badge_color = color
            self.frame.itemconfigure(self.badge_box, fill=mix(color, CARD, 0.14))
            self.frame.itemconfigure(self.badge_item, fill=AVATAR_INK)
        if badge_text != self.badge_text:
            self.badge_text = badge_text
            self.frame.itemconfigure(self.badge_item, text=badge_text)
        if title_text != self.title_text:
            self.title_text = title_text
            changed = True
        if meta_text != self.meta_text:
            self.meta_text = meta_text
            self.meta_parts = parts
            changed = True
        if changed:
            self._draw()

    def _meta_parts_for(self, session: core.Session) -> list[tuple[str, str, bool]]:
        """(text, color, dotted) chips for the meta line, web-style."""
        parts: list[tuple[str, str, bool]] = []
        ws = self.app.by_key.get(session.key)
        if ws is not None:
            if ws.key != self.app.selected_key:
                parts.append((ws.name, MUTED, False))
        elif self.app.search_all:
            parts.append((core.base_name(session.cwd), MUTED, False))
        if core.norm_key(session.path) in getattr(self.app, "_active_sessions", ()):
            parts.append(("运行中", TEAL, False))
        parts.append((_clock(session.updated, _group_for(session.updated)), DIM, False))
        parts.append((f"{session.messages} 条", MUTED, False))
        snippet = getattr(self.app, "_content_hits", {}).get(session.path)
        if snippet:
            parts.append((snippet, ACCENT, False))
        else:
            parts.append((session.model or "—", VIOLET, True))
        return parts

    def _preview(self) -> str:
        session = self.session
        if session is None:
            return ""
        cache = getattr(self.app, "_previews", None)
        if cache is None:
            cache = {}
            self.app._previews = cache
        text = cache.get(session.path)
        if text is None:
            intro = core.session_intro(session.path)
            lines = []
            if intro.get("first"):
                lines.append(f"首条提问：{intro['first']}")
            if intro.get("last"):
                lines.append(f"最近：{intro['last']}")
            files = intro.get("files") or []
            if files:
                names = "、".join(Path(item).name for item in files)
                lines.append(f"改动文件：{names}")
            text = "\n".join(lines)
            if len(cache) > 300:
                cache.clear()
            cache[session.path] = text
        return text

    def _badge_for(self, session: core.Session) -> str:
        ws = self.app.by_key.get(session.key)
        if ws is not None:
            return core.workspace_color(ws.name)
        return core.workspace_color(core.base_name(session.cwd))

    def _badge_text_for(self, session: core.Session) -> str:
        if not self.app.search_all:
            return "π"
        ws = self.app.by_key.get(session.key)
        name = ws.name if ws is not None else core.base_name(session.cwd)
        return core.workspace_initial(name)

    def _layout(self) -> None:
        """Place items for the current width; unchanged widths are a no-op."""
        width = self.frame.winfo_width()
        if width < 60 or width == self.width:
            return
        self.width = width
        box = self.box
        canvas = self.frame
        inner_h = box["inner"]
        center_y = inner_h / 2

        _reshape(canvas, self.card_item, 0.5, 0.5, width - 0.5, inner_h - 0.5, _RADIUS)

        badge_w, badge_h = box["badge_w"], box["badge_h"]
        badge_x = 10
        badge_y = (inner_h - badge_h) // 2
        _reshape(
            canvas, self.badge_box, badge_x, badge_y,
            badge_x + badge_w, badge_y + badge_h, 9,
        )
        canvas.coords(self.badge_item, badge_x + badge_w / 2, center_y)

        text_x = badge_x + badge_w + 11
        self.text_x = text_x
        canvas.coords(self.title_item, text_x, box["title_y"])

        pill_w = box["pill_w"]
        pill_h = box["pill_h"]
        pill_x2 = width - _PILL_INSET
        pill_x1 = pill_x2 - pill_w
        _reshape(
            canvas, self.pill, pill_x1, center_y - pill_h / 2,
            pill_x2, center_y + pill_h / 2, pill_h / 2,
        )
        canvas.coords(self.pill_item, (pill_x1 + pill_x2) / 2, center_y)
        self.text_w = max(20, int(pill_x1 - 10 - text_x))
        self.drawn = None

    def _draw(self) -> None:
        """Elide to the current width, skipping unchanged width/text triples."""
        self._layout()
        if self.width < 60:
            return
        key = (self.width, self.title_text, self.meta_text)
        if key == self.drawn:
            return
        self.drawn = key
        self.frame.itemconfigure(
            self.title_item, text=elide(self.app.k_title, self.title_text, self.text_w)
        )
        self._draw_meta()

    def _draw_meta(self) -> None:
        """Lay the meta chips left to right, dropping/eliding the tail to fit."""
        canvas = self.frame
        font = self.app.k_sub
        avail = self.text_w
        sep = " · "
        sep_w = measure(font, sep)
        dot_w = 10
        parts = [
            [text, color, dot]
            for text, color, dot in (self.meta_parts or [("", DIM, False)])
        ]

        def total() -> float:
            width = sum(measure(font, item[0]) + (dot_w if item[2] else 0) for item in parts)
            return width + sep_w * (len(parts) - 1)

        while len(parts) > 1 and total() > avail:
            item = parts[-1]
            extra = dot_w if item[2] else 0
            room = avail - (total() - measure(font, item[0]) - extra)
            if room >= 28:
                item[0] = elide(font, item[0], int(room) - extra)
                break
            parts.pop()
        if total() > avail:
            parts[0][0] = elide(font, parts[0][0], max(8, int(avail) - (dot_w if parts[0][2] else 0)))

        x = self.text_x
        y = self.box["sub_y"]
        slot = 0
        for index, (text, color, dotted) in enumerate(parts):
            if dotted:
                canvas.coords(self.sub_dot, x, y - 2.5, x + 5, y + 2.5)
                canvas.itemconfigure(self.sub_dot, state="normal")
                x += dot_w
            item_id = self._meta_item(slot)
            canvas.coords(item_id, x, y)
            canvas.itemconfigure(item_id, text=text, fill=color, state="normal")
            slot += 1
            x += measure(font, text)
            if index < len(parts) - 1:
                item_id = self._meta_item(slot)
                canvas.coords(item_id, x, y)
                canvas.itemconfigure(item_id, text=sep, fill=SEP, state="normal")
                slot += 1
                x += sep_w
        if not any(item[2] for item in parts):
            canvas.itemconfigure(self.sub_dot, state="hidden")
        for leftover in self.sub_items[slot:]:
            canvas.itemconfigure(leftover, state="hidden")

    def _meta_item(self, index: int) -> int:
        if index < len(self.sub_items):
            return self.sub_items[index]
        item_id = self.frame.create_text(
            self.text_x, self.box["sub_y"], text="", font=self.app.k_sub,
            fill=DIM, anchor="w",
        )
        self.sub_items.append(item_id)
        return item_id

    # ------------------------------------------------------------------- view

    def show(self, before=None) -> None:
        if self.packed:
            return
        options = {"fill": "x", "padx": (3, 4), "pady": (0, 6)}
        if before is None:
            self.frame.pack(**options)
        else:
            self.frame.pack(before=before, **options)
        self.packed = True

    def hide(self) -> None:
        if self.packed:
            self.frame.pack_forget()
            self.packed = False
        self._paint(False)

    def set_active(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self._paint(self.hovered)

    def _paint(self, hover: bool) -> None:
        self.hovered = hover
        state = (hover, self.active)
        if self.painted == state:
            return
        self.painted = state
        canvas = self.frame
        active = self.active and not hover
        canvas.itemconfigure(
            self.card_item, fill=CARD_HOVER if hover else CARD,
            outline=ACCENT if active else (PILL_BORDER if hover else BORDER),
        )
        canvas.itemconfigure(
            self.pill, fill=ACCENT if hover else CHIP,
            outline="" if hover else (ACCENT if active else PILL_BORDER),
        )
        if hover:
            ink = ACCENT_DARK
        elif active:
            ink = ACCENT
        else:
            ink = MUTED
        canvas.itemconfigure(self.pill_item, fill=ink)

    def _open(self) -> None:
        if self.session is None:
            return
        # Tk sends a second Button-1 for a double-click; do not launch twice.
        now = time.perf_counter()
        if now - self.last_open < 0.4:
            return
        self.last_open = now
        self.app._open_session(self.session)

    def _menu(self, event) -> None:
        if self.session is not None:
            self.app._session_menu(event, self.session)


class RowsMixin:
    # ------------------------------------------------------------- workspaces

    def _render_workspaces(self) -> None:
        self.ws_count.set_text(str(len(self.workspaces)))

        keys = [ws.key for ws in self.workspaces]
        known = set(keys)
        for key in [key for key in self._ws_rows if key not in known]:
            self._ws_rows.pop(key)["frame"].destroy()

        for ws in self.workspaces:
            entry = self._ws_rows.get(ws.key)
            if entry is None:
                entry = self._create_ws_row(ws)
                self._ws_rows[ws.key] = entry
            self._update_ws_row(entry, ws)
        self._apply_ws_selection()

        if self.workspaces:
            if self._ws_empty is not None:
                self._ws_empty.pack_forget()
        else:
            if self._ws_empty is None:
                self._ws_empty = tk.Label(
                    self.ws_scroll, text="还没有工作区", bg=PANEL, fg=DIM,
                    font=self.k_body, pady=18,
                )
            self._ws_empty.pack(pady=22)

        if keys != self._ws_order:
            self._order_ws_rows()
            self._ws_order = keys

    def _order_ws_rows(self) -> None:
        next_frame = None
        for ws in reversed(self.workspaces):
            frame = self._ws_rows[ws.key]["frame"]
            options = {"fill": "x", "padx": (3, 4), "pady": (0, 6)}
            if next_frame is None:
                frame.pack(**options)
            else:
                frame.pack(before=next_frame, **options)
            next_frame = frame

    def _ws_box(self) -> dict:
        """Sidebar row metrics from font linespaces; DPI-proof like the cards."""
        box = getattr(self, "_ws_box_cache", None)
        if box is None:
            name_h = self.k_name.metrics("linespace") + 4
            path_h = self.k_path.metrics("linespace") + 4
            avatar_w = max(24, self.k_avatar.measure("ππ"))
            avatar_h = self.k_avatar.metrics("linespace") + 2
            box = {
                "inner": 2 + 8 + name_h + 3 + path_h + 9,
                "avatar_x": 12,
                "avatar_y": 1 + 8 + (name_h + 3 + path_h - avatar_h) // 2,
                "avatar_w": avatar_w,
                "avatar_h": avatar_h,
                "name_x": 12 + avatar_w + 9,
                "name_y": 1 + 8 + name_h / 2,
                "path_y": 1 + 8 + name_h + 3 + path_h / 2,
            }
            self._ws_box_cache = box
        return box

    def _create_ws_row(self, ws: core.Workspace) -> dict:
        box = self._ws_box()
        frame = tk.Canvas(
            self.ws_scroll, bg=PANEL, bd=0, highlightthickness=0,
            height=box["inner"], cursor="hand2",
        )
        card = _round(
            frame, 0.5, 0.5, 100, 100, _RADIUS,
            fill=CARD, outline=BORDER, width=1,
        )
        spine = _round(
            frame, 0, 14, 3, box["inner"] - 14, 1.5, fill=SPINE, outline=""
        )
        avatar = _round(
            frame, box["avatar_x"], box["avatar_y"],
            box["avatar_x"] + box["avatar_w"], box["avatar_y"] + box["avatar_h"],
            9, fill=ACCENT, outline="",
        )
        avatar_text = frame.create_text(
            box["avatar_x"] + box["avatar_w"] / 2,
            box["avatar_y"] + box["avatar_h"] / 2,
            text="", font=self.k_avatar, fill=AVATAR_INK,
        )
        chip = _round(frame, 0, 0, 0, 0, 8, fill=CHIP, outline="")
        chip_text = frame.create_text(0, 0, text="", font=self.k_count, fill=CHIP_TEXT)
        branch = frame.create_text(
            0, box["path_y"], text="", font=self.k_path, fill=DIM, anchor="e",
        )
        name = frame.create_text(
            box["name_x"], box["name_y"], text="", font=self.k_name,
            fill=TEXT_SOFT, anchor="w",
        )
        path = frame.create_text(
            box["name_x"], box["path_y"], text="", font=self.k_path,
            fill=DIM, anchor="w",
        )

        entry = {
            "frame": frame,
            "card": card,
            "spine": spine,
            "avatar": avatar,
            "avatar_text": avatar_text,
            "chip": chip,
            "chip_text": chip_text,
            "branch": branch,
            "branch_text": "",
            "branch_color": None,
            "branch_src": None,
            "name": name,
            "path": path,
            "ws": ws,
            "name_text": "",
            "path_text": "",
            "count_text": "",
            "name_w": 0,
            "path_w": 0,
            "chip_w": 0,
            "chip_src": None,
            "initial": "",
            "avatar_color": None,
            "selected": None,
            "hover": False,
            "painted": None,
            "width": 0,
            "drawn": None,
        }

        frame.bind("<Button-1>", lambda _e, key=ws.key: self._select(key))
        frame.bind("<Double-Button-1>", lambda _e, key=ws.key: self._new_chat(key))
        frame.bind(
            "<ButtonRelease-3>", lambda e, key=ws.key: self._workspace_menu(e, key)
        )
        frame.bind("<Enter>", lambda _e, item=entry: self._ws_hover(item, True))
        frame.bind("<Leave>", lambda _e, item=entry: self._ws_hover(item, False))
        frame.bind("<Configure>", lambda _e, item=entry: self._draw_ws(item))
        return entry

    def _update_ws_row(self, entry: dict, ws: core.Workspace) -> None:
        entry["ws"] = ws
        name_text = ("★ " if ws.pinned else "") + ws.name
        path_text = ("⚠ " if not ws.exists else "") + ws.path
        count_text = f"{len(ws.sessions)} 会话"
        git = getattr(self, "git_info", {}).get(ws.key)
        branch_text = f"⎇ {git.label}" if git is not None and git.is_repo else ""
        branch_color = AMBER if (git is not None and git.dirty) else TEAL

        initial = core.workspace_initial(ws.name)
        if initial != entry["initial"]:
            entry["initial"] = initial
            entry["frame"].itemconfigure(entry["avatar_text"], text=initial)
        color = core.workspace_color(ws.name)
        if color != entry["avatar_color"]:
            entry["avatar_color"] = color
            entry["frame"].itemconfigure(entry["avatar"], fill=color)

        if name_text != entry["name_text"]:
            entry["name_text"] = name_text
        if path_text != entry["path_text"]:
            entry["path_text"] = path_text
        if count_text != entry["count_text"]:
            entry["count_text"] = count_text
            entry["frame"].itemconfigure(entry["chip_text"], text=count_text)
        if branch_text != entry["branch_text"]:
            entry["branch_text"] = branch_text
            entry["drawn"] = None
        if branch_text and branch_color != entry["branch_color"]:
            entry["branch_color"] = branch_color
            entry["frame"].itemconfigure(entry["branch"], fill=branch_color)
        self._draw_ws(entry)

    def _layout_ws(self, entry: dict) -> None:
        """Place the chip and size the text column; width/count changes only."""
        width = entry["frame"].winfo_width()
        if width < 80:
            return
        if (
            width == entry["width"]
            and entry["count_text"] == entry["chip_src"]
            and entry["branch_text"] == entry["branch_src"]
        ):
            return
        chip_w = self.k_count.measure(entry["count_text"]) + 14
        branch_text = entry["branch_text"]
        if branch_text:
            branch_text = elide(self.k_path, branch_text, 92)
        branch_w = (self.k_path.measure(branch_text) + 10) if branch_text else 0
        entry["width"] = width
        entry["chip_w"] = chip_w
        entry["chip_src"] = entry["count_text"]
        entry["branch_src"] = entry["branch_text"]
        frame = entry["frame"]
        box = self._ws_box()
        _reshape(
            frame, entry["card"], 0.5, 0.5, width - 0.5, box["inner"] - 0.5, _RADIUS
        )
        x2 = width - 11
        x1 = x2 - chip_w
        y = box["name_y"]
        half = (self.k_count.metrics("linespace") + 4) / 2
        _reshape(frame, entry["chip"], x1, y - half, x2, y + half, 8)
        frame.coords(entry["chip_text"], (x1 + x2) / 2, y)
        entry["name_w"] = max(20, int(x1 - 8 - box["name_x"]))
        if branch_text:
            frame.itemconfigure(entry["branch"], text=branch_text, state="normal")
            frame.coords(entry["branch"], x2, box["path_y"])
        else:
            frame.itemconfigure(entry["branch"], state="hidden")
        entry["path_w"] = max(20, int(x2 - branch_w - box["name_x"]))
        entry["drawn"] = None

    def _draw_ws(self, entry: dict) -> None:
        """Elide name/path, skipping unchanged width/text triples."""
        self._layout_ws(entry)
        if entry["width"] < 80:
            return
        key = (entry["width"], entry["name_text"], entry["path_text"])
        if key == entry["drawn"]:
            return
        entry["drawn"] = key
        entry["frame"].itemconfigure(
            entry["name"], text=elide(self.k_name, entry["name_text"], entry["name_w"])
        )
        entry["frame"].itemconfigure(
            entry["path"],
            text=elide_middle(self.k_path, entry["path_text"], entry["path_w"]),
        )

    def _ws_hover(self, entry: dict, hover: bool) -> None:
        entry["hover"] = hover
        self._paint_ws(entry)

    def _apply_ws_selection(self) -> None:
        for key, entry in self._ws_rows.items():
            entry["selected"] = key == self.selected_key
            self._paint_ws(entry)

    def _paint_ws(self, entry: dict) -> None:
        selected = bool(entry["selected"])
        hover = bool(entry["hover"]) and not selected
        missing = not entry["ws"].exists
        state = (selected, hover, missing)
        if entry["painted"] == state:
            return
        entry["painted"] = state

        fill = SELECTED if selected else (CARD_HOVER if hover else CARD)
        border = SELECT_BORDER if selected else (PILL_BORDER if hover else BORDER)
        frame = entry["frame"]
        frame.itemconfigure(entry["card"], fill=fill, outline=border)
        frame.itemconfigure(entry["spine"], fill=ACCENT if selected else SPINE)
        frame.itemconfigure(entry["name"], fill=TEXT if (selected or hover) else TEXT_SOFT)
        frame.itemconfigure(entry["path"], fill=ROSE if missing else DIM)
        frame.itemconfigure(entry["chip"], fill=mix(ACCENT, CARD, 0.80) if selected else CHIP)
        frame.itemconfigure(
            entry["chip_text"], fill=ACCENT if selected else CHIP_TEXT
        )

    # ------------------------------------------------------------------- main

    def _render_header(self, ws: core.Workspace, query: str = "") -> None:
        if self.scope_mode == "fav":
            self._set_main_dot(ACCENT)
            _cfg(self.main_title, text="收藏")
            _cfg(self.main_path, text="已收藏的对话 · 按最近排序")
            count = len(self._visible_cards)
            _cfg(self.main_meta, text=f"{count} 个收藏", fg=MUTED)
            self._set_window_title(f"{core.APP_NAME} — 收藏")
            _cfg(self.main_git, text="")
            return
        if self.search_all and query:
            self._set_main_dot(ACCENT)
            _cfg(self.main_title, text="搜索结果")
            _cfg(self.main_path, text="全部工作区 · 按最近排序")
            _cfg(
                self.main_meta,
                text=f"{len(self._visible_cards)} 个匹配",
                fg=MUTED,
            )
            self._set_window_title(f"{core.APP_NAME} — 搜索结果")
            _cfg(self.main_git, text="")
            return
        self._set_main_dot(core.workspace_color(ws.name))
        _cfg(self.main_title, text=ws.name)
        _cfg(self.main_path, text=core.short_path(ws.path, 80))
        meta = f"{len(ws.sessions)} 个对话 · 最近 {core.pretty_time(ws.last_used)}"
        if not ws.exists:
            meta += " · 路径不存在"
        _cfg(self.main_meta, text=meta, fg=ROSE if not ws.exists else MUTED)
        self._update_git_header(ws)
        self._set_window_title(f"{core.APP_NAME} — {ws.name}")

    def _set_window_title(self, title: str) -> None:
        if getattr(self, "_title_text", None) != title:
            self._title_text = title
            self.title(title)

    def _set_main_dot(self, color: str) -> None:
        if color != getattr(self, "_dot_color", None):
            self._dot_color = color
            self.main_dot.itemconfigure(self._main_dot_item, fill=color)

    def _render_main(self) -> None:
        ws = self._selected()
        if self.view_var.get() == "统计":
            self._show_stats_view()
            return
        if self.view_var.get() == "Git" and ws is not None and ws.exists:
            self._show_git_view(ws)
            return
        if self.view_var.get() == "Git":
            self.view_var.set("对话")
            self.view_seg.set("对话")
        if self._stats_panel is not None:
            self._stats_panel.grid_remove()
        ws = self._selected()
        if ws is None:
            self._cancel_card_grow()
            self._card_target = None
            self._visible_cards = []
            if self._git_panel is not None:
                self._git_panel.grid_remove()
            if self._stats_panel is not None:
                self._stats_panel.grid_remove()
            self.main_content.grid_remove()
            self._ensure_empty_state()
            self.main_empty.grid()
            self._set_window_title(core.APP_NAME)
            return
        if self._git_panel is not None:
            self._git_panel.grid_remove()
        self.main_content.grid()
        if self.main_empty is not None:
            self.main_empty.grid_remove()
        _cfg(self.btn_new, state="normal" if ws.exists else "disabled")
        _cfg(self.btn_resume, state="normal" if ws.exists and ws.sessions else "disabled")
        _cfg(self.btn_folder, state="normal" if ws.exists else "disabled")
        _cfg(self.btn_shortcut, state="normal" if ws.exists else "disabled")
        _cfg(self.btn_git, state="normal" if ws.exists else "disabled")
        _cfg(self.search, state="normal")
        self._render_sessions()

    def _on_search_clear(self) -> None:
        self._clear_search()
        self._render_sessions()

    def _clear_search(self) -> None:
        if self._search_after is not None:
            try:
                self.after_cancel(self._search_after)
            except Exception:
                pass
            self._search_after = None
        try:
            self.search.delete(0, "end")
            self.search._activate_placeholder()
        except Exception:
            pass

    def _schedule_filter(self, _event=None) -> None:
        if self._search_after is not None:
            try:
                self.after_cancel(self._search_after)
            except Exception:
                pass
        self._search_after = self.after(120, self._render_sessions)

    def _focus_search(self, _event=None) -> None:
        try:
            self.search.focus_set()
        except Exception:
            pass

    def _escape(self, _event=None) -> None:
        self._on_search_clear()
        self.focus_set()

    # ------------------------------------------------------------------- cards

    def _sync_session_cards(self, sessions: list[core.Session], reset: bool = False) -> None:
        """Point the pool at `sessions`; the first batch builds inline.

        Large workspaces build the remaining cards in small timer batches so a
        click never blocks for the full 120-card layout.
        """
        self._cancel_card_grow()
        self._card_target = sessions
        self._cards_source = sessions
        limit = min(len(sessions), self._card_limit)
        for index in range(min(len(self._card_pool), limit)):
            self._card_pool[index].set_session(sessions[index])
        for card in self._card_pool[limit:]:
            card.hide()
            card.set_session(None)
        self._build_cards(limit)
        if reset:
            self._groups_key = None
            try:
                self.session_scroll._parent_canvas.yview_moveto(0)
            except Exception:
                pass
        if len(self._card_pool) < limit:
            # One event-loop turn lets the first batch paint; rebuilding in
            # idle-sized slices avoids the 16 ms gaps of the old timer.
            self._card_after = self.after(1, self._grow_cards)

    def _build_cards(self, limit: int, budget: float = 0.0) -> None:
        sessions = self._card_target
        if sessions is None:
            return
        start = len(self._card_pool)
        deadline = time.perf_counter() + budget
        while len(self._card_pool) < limit:
            self._card_pool.append(_SessionCard(self.session_scroll, self))
            self._card_pool[-1].set_session(sessions[len(self._card_pool) - 1])
            built = len(self._card_pool) - start
            if built >= CARD_BATCH and (not budget or time.perf_counter() >= deadline):
                break
        self._index_cards(sessions)

    def _index_cards(self, sessions: list[core.Session]) -> None:
        limit = min(len(self._card_pool), len(sessions), self._card_limit)
        self._session_cards = {
            sessions[index].path: self._card_pool[index]
            for index in range(limit)
        }

    def _grow_cards(self) -> None:
        self._card_after = None
        sessions = self._card_target
        if sessions is None or self._cards_source is not sessions:
            return
        limit = min(len(sessions), self._card_limit)
        if len(self._card_pool) >= limit:
            return
        self._build_cards(limit, budget=0.008)
        self._render_sessions()
        if len(self._card_pool) < limit:
            self._card_after = self.after(1, self._grow_cards)

    def _cancel_card_grow(self) -> None:
        if self._card_after is not None:
            try:
                self.after_cancel(self._card_after)
            except Exception:
                pass
            self._card_after = None

    def _view_for(self, ws: core.Workspace, query: str) -> list[core.Session]:
        """Displayed sessions for the scope and query, cached for card growth."""
        key = (
            ws.key, query, self.scope_mode, id(self.sessions), id(ws.sessions),
            len(self.favorites), self._content_version, self.range_days,
        )
        if key == self._view_key:
            return self._view_list
        self._view_key = key
        if self.scope_mode == "all":
            source = self.sessions
        elif self.scope_mode == "fav":
            source = [s for s in self.sessions if self._is_favorite(s)]
        else:
            source = ws.sessions
        if self.range_days:
            cutoff = time.time() - self.range_days * 86400
            source = [s for s in source if s.updated >= cutoff]
        if query:
            hits = self._content_hits
            scores = self._content_scores
            matched = [
                session for session in source
                if query in self._haystack(session) or session.path in hits
            ]
            if scores:
                matched.sort(
                    key=lambda session: (-scores.get(session.path, 0.0), -session.updated)
                )
            self._view_list = matched
        else:
            self._view_list = source
        return self._view_list

    def _render_sessions(self) -> None:
        self._search_after = None
        ws = self._selected()
        if ws is None:
            self._visible_cards = []
            return
        query = self.search.get().strip().lower()
        if query:
            self._request_content_search(query, ws)
        else:
            self._clear_content_hits()
        sessions = self._view_for(ws, query)
        if self._cards_source is not sessions:
            # Only a new workspace/query/scope starts at the top; a background
            # rescan that returns the same sessions must not move the view.
            context = (ws.key, query, self.scope_mode, self.range_days)
            same_view = context == getattr(self, "_cards_context", None)
            if not same_view:
                self._card_limit = MAX_SESSION_CARDS
            self._sync_session_cards(sessions, reset=not same_view)
            self._cards_key = ws.key
            self._cards_context = context

        limit = len(self._session_cards)
        groups = [_group_for(item.updated) for item in sessions[:limit]]
        counts: dict[str, int] = {}
        for group in groups:
            counts[group] = counts.get(group, 0) + 1
        next_frame = None
        for index in range(limit - 1, -1, -1):
            card = self._card_pool[index]
            card.show(next_frame)
            next_frame = card.frame
        groups_key = (tuple(groups), limit)
        if groups_key != self._groups_key:
            self._groups_key = groups_key
            used: set[str] = set()
            for index in range(limit - 1, -1, -1):
                card = self._card_pool[index]
                group = groups[index]
                if index and groups[index - 1] == group:
                    continue
                header = self._group_headers.get(group)
                if header is None:
                    header = tk.Frame(self.session_scroll, bg=PANEL, bd=0)
                    label = tk.Label(
                        header, text="", bg=PANEL, fg=DIM,
                        font=self.k_group, anchor="w",
                    )
                    label.pack(side="left")
                    line = tk.Frame(header, bg=LINE, height=1, bd=0)
                    line.pack(side="left", fill="x", expand=True, padx=(10, 8), pady=(0, 1))
                    self._group_headers[group] = header
                    self._group_labels[group] = label
                label = self._group_labels[group]
                _cfg(
                    label,
                    text=f"{group} · {counts[group]}",
                    fg=ACCENT if group == "今天" else (MUTED if group == "昨天" else DIM),
                )
                header.pack(
                    before=card.frame, fill="x", padx=(6, 9), pady=(10, 6)
                )
                used.add(group)
            for group, header in self._group_headers.items():
                if group not in used:
                    header.pack_forget()
        self._visible_cards = [self._card_pool[index] for index in range(limit)]
        active_card = None
        if query:
            active_card = next(
                (card for card in self._visible_cards if card.session is not None),
                None,
            )
        for card in self._card_pool[:limit]:
            card.set_active(card is active_card)
        _cfg(self.search_count, text=f"{limit} 条" if query else "")
        self._render_header(ws, query)

        if limit == 0:
            if self._empty_label is None:
                self._empty_label = tk.Label(
                    self.session_scroll, text="", bg=PANEL, fg=DIM,
                    font=self.k_body, pady=24, cursor="hand2",
                )
                self._empty_label.bind("<Button-1>", lambda _e: self._escape())
            self._empty_label.configure(
                text="没有匹配的对话 · 点击清除搜索" if query else "还没有对话，点「新建对话」开始。"
            )
            self._empty_label.pack(pady=10)
        elif self._empty_label is not None:
            self._empty_label.pack_forget()

        self._render_more_row(len(sessions), limit)

    def _render_more_row(self, total: int, limit: int) -> None:
        """Footer under the card list when a big workspace is capped."""
        remaining = total - limit
        row = getattr(self, "_more_row", None)
        if remaining <= 0:
            if row is not None:
                row.pack_forget()
            return
        if row is None:
            row = tk.Frame(self.session_scroll, bg=PANEL, bd=0, highlightthickness=0)
            tk.Label(
                row, text="", bg=PANEL, fg=DIM, font=self.k_small, anchor="w",
            ).pack(side="left")
            Button(
                row, "显示更多", self._show_more_sessions, width=96, height=32,
                radius=12, font=self.k_small, fill=SURFACE, hover=CARD_HOVER,
                text_color=MUTED, hover_text_color=TEXT,
            ).pack(side="right")
            self._more_row = row
        row.pack_forget()
        row.pack(fill="x", padx=(6, 9), pady=(2, 16))
        row.winfo_children()[0].configure(text=f"还有 {remaining} 条未显示")

    def _show_more_sessions(self) -> None:
        self._card_limit += MAX_SESSION_CARDS
        self._cards_source = None
        self._render_sessions()
