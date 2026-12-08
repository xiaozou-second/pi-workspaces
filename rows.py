"""Incremental Tk row rendering mixed into the launcher window."""

from __future__ import annotations

import tkinter as tk

import core
from theme import (
    ACCENT,
    ACCENT_DARK,
    BADGE,
    BORDER,
    CARD,
    CARD_BATCH,
    CARD_HOVER,
    CHIP,
    CHIP_TEXT,
    DIM,
    MAX_SESSION_CARDS,
    MUTED,
    PANEL,
    PILL_BORDER,
    ROSE,
    SELECTED,
    SPINE,
    TEXT,
    elide,
    elide_middle,
)


def _cfg(widget, **options) -> None:
    """Configure only changed options; every CTk configure triggers a redraw."""
    changed = {key: value for key, value in options.items() if widget.cget(key) != value}
    if changed:
        widget.configure(**changed)


class _SessionCard:
    """One reusable session card; text and callbacks are updated in place."""

    __slots__ = (
        "app", "frame", "badge", "title", "sub", "open_btn", "session",
        "title_text", "meta_text", "title_key", "meta_key", "badge_color",
        "packed", "hover",
    )

    def __init__(self, parent, app) -> None:
        self.app = app
        self.session = None
        self.title_text = ""
        self.meta_text = ""
        self.title_key = None
        self.meta_key = None
        self.badge_color = ACCENT
        self.packed = False
        self.hover = False

        self.frame = tk.Frame(
            parent, bg=CARD, bd=0, highlightthickness=1, highlightbackground=BORDER
        )
        self.frame.grid_columnconfigure(1, weight=1)

        self.badge = tk.Label(
            self.frame, text="π", bg=BADGE, fg=ACCENT, font=app.k_badge,
            width=2, height=1,
        )
        self.badge.grid(row=0, column=0, rowspan=2, padx=(11, 11), pady=10)

        self.title = tk.Label(
            self.frame, bg=CARD, fg=TEXT, font=app.k_title, anchor="w",
            width=1,
        )
        self.title.grid(row=0, column=1, sticky="ew", pady=(10, 0))

        self.sub = tk.Label(
            self.frame, bg=CARD, fg=DIM, font=app.k_sub, anchor="w", width=1,
        )
        self.sub.grid(row=1, column=1, sticky="ew", pady=(1, 10))

        self.open_btn = tk.Label(
            self.frame, text="打开", bg=CARD, fg=MUTED, font=app.k_open,
            padx=11, pady=3, highlightthickness=1,
            highlightbackground=PILL_BORDER,
        )
        self.open_btn.grid(row=0, column=2, rowspan=2, padx=(10, 12))

        for widget in (self.frame, self.badge, self.title, self.sub, self.open_btn):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e: self._open())
            widget.bind("<Button-3>", lambda e: self._menu(e))
            widget.bind("<Enter>", lambda _e: self._paint(True))
            widget.bind("<Leave>", lambda e: self._leave(e))
        self.title.bind("<Configure>", lambda _e: self._fit())
        self.sub.bind("<Configure>", lambda _e: self._fit())

    # ------------------------------------------------------------------ state

    def set_session(self, session: core.Session | None) -> None:
        self.session = session
        if session is None:
            title_text = ""
            meta_text = ""
            color = ACCENT
        else:
            title_text = session.title
            meta_text = self._meta_for(session)
            color = self._badge_for(session)
        if color != self.badge_color:
            self.badge_color = color
            self.badge.configure(fg=color)
        if title_text != self.title_text:
            self.title_text = title_text
            self.title_key = None
        if meta_text != self.meta_text:
            self.meta_text = meta_text
            self.meta_key = None
        self._fit()

    def _meta_for(self, session: core.Session) -> str:
        where = ""
        ws = self.app.by_key.get(session.key)
        if ws is not None:
            if ws.key != self.app.selected_key:
                where = f"{ws.name} · "
        elif self.app.search_all:
            where = f"{core.base_name(session.cwd)} · "
        return (
            f"{where}{core.pretty_when(session.updated)} · {session.messages} 条 · "
            f"{session.model or '—'}"
        )

    def _badge_for(self, session: core.Session) -> str:
        ws = self.app.by_key.get(session.key)
        if ws is not None:
            return core.workspace_color(ws.name)
        return core.workspace_color(core.base_name(session.cwd))

    def _fit(self) -> None:
        """Elide to the current width, skipping unchanged width/text pairs."""
        width = self.title.winfo_width()
        key = (width, self.title_text)
        if key != self.title_key:
            self.title_key = key
            shown = (
                self.title_text if width <= 30
                else elide(self.app.k_title, self.title_text, max(20, width - 2))
            )
            if self.title.cget("text") != shown:
                self.title.configure(text=shown)

        width = self.sub.winfo_width()
        key = (width, self.meta_text)
        if key != self.meta_key:
            self.meta_key = key
            shown = (
                self.meta_text if width <= 30
                else elide(self.app.k_sub, self.meta_text, max(20, width - 2))
            )
            if self.sub.cget("text") != shown:
                self.sub.configure(text=shown)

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

    def _paint(self, hover: bool) -> None:
        if self.hover == hover:
            return
        self.hover = hover
        fill = CARD_HOVER if hover else CARD
        for widget in (self.frame, self.title, self.sub, self.open_btn):
            widget.configure(bg=fill)
        self.frame.configure(highlightbackground=PILL_BORDER if hover else BORDER)
        self.open_btn.configure(
            fg=ACCENT if hover else MUTED,
            highlightbackground=ACCENT if hover else PILL_BORDER,
        )

    def _leave(self, event) -> None:
        if not self.hover:
            return
        if self._inside(event):
            return
        self._paint(False)

    def _inside(self, event) -> bool:
        try:
            widget = self.app.winfo_containing(event.x_root, event.y_root)
        except Exception:
            return False
        while widget is not None:
            if widget is self.frame:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _open(self) -> None:
        if self.session is not None:
            self.app._open_session(self.session)

    def _menu(self, event) -> None:
        if self.session is not None:
            self.app._session_menu(event, self.session)


class RowsMixin:
    # ------------------------------------------------------------- workspaces

    def _render_workspaces(self) -> None:
        _cfg(self.ws_count, text=str(len(self.workspaces)))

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

    def _create_ws_row(self, ws: core.Workspace) -> dict:
        frame = tk.Frame(
            self.ws_scroll, bg=CARD, bd=0,
            highlightthickness=1, highlightbackground=BORDER,
        )
        bar = tk.Frame(frame, width=3, bg=SPINE)
        bar.pack(side="left", fill="y")
        bar.pack_propagate(False)

        inner = tk.Frame(frame, bg=CARD)
        inner.pack(side="left", fill="both", expand=True, padx=(10, 9), pady=(8, 9))
        inner.grid_columnconfigure(1, weight=1)

        avatar = tk.Label(
            inner, text="", font=self.k_avatar, width=2, height=1, bd=0,
            bg=ACCENT, fg=ACCENT_DARK,
        )
        avatar.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 9))

        top = tk.Frame(inner, bg=CARD)
        top.grid(row=0, column=1, sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        name = tk.Label(
            top, bg=CARD, fg=TEXT, font=self.k_name, anchor="w", width=1,
        )
        name.grid(row=0, column=0, sticky="ew")
        count = tk.Label(
            top, bg=CHIP, fg=CHIP_TEXT, font=self.k_count, anchor="e",
            padx=6, pady=1,
        )
        count.grid(row=0, column=1, sticky="e", padx=(8, 0))

        path = tk.Label(
            inner, bg=CARD, fg=DIM, font=self.k_path, anchor="w", width=1,
        )
        path.grid(row=1, column=1, sticky="ew", pady=(3, 0))

        entry = {
            "frame": frame,
            "bar": bar,
            "inner": inner,
            "avatar": avatar,
            "top": top,
            "name": name,
            "count": count,
            "path": path,
            "ws": ws,
            "name_text": "",
            "path_text": "",
            "count_text": "",
            "name_key": None,
            "path_key": None,
            "initial": "",
            "avatar_color": None,
            "selected": None,
            "hover": False,
            "painted": None,
        }

        for widget in (frame, bar, inner, avatar, top, name, count, path):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e, key=ws.key: self._select(key))
            widget.bind("<Double-Button-1>", lambda _e, key=ws.key: self._new_chat(key))
            widget.bind("<Button-3>", lambda e, key=ws.key: self._workspace_menu(e, key))
            widget.bind("<Enter>", lambda _e, item=entry: self._ws_hover(item, True))
            widget.bind("<Leave>", lambda e, item=entry: self._ws_leave(item, e))
        name.bind("<Configure>", lambda _e, item=entry: self._fit_ws_text(item))
        path.bind("<Configure>", lambda _e, item=entry: self._fit_ws_text(item))
        return entry

    def _update_ws_row(self, entry: dict, ws: core.Workspace) -> None:
        entry["ws"] = ws
        name_text = ("★ " if ws.pinned else "") + ws.name
        path_text = ("⚠ " if not ws.exists else "") + ws.path
        count_text = f"{len(ws.sessions)} 会话"

        initial = core.workspace_initial(ws.name)
        if initial != entry["initial"]:
            entry["initial"] = initial
            entry["avatar"].configure(text=initial)
        color = core.workspace_color(ws.name)
        if color != entry["avatar_color"]:
            entry["avatar_color"] = color
            entry["avatar"].configure(bg=color)

        if name_text != entry["name_text"]:
            entry["name_text"] = name_text
            entry["name_key"] = None
        if path_text != entry["path_text"]:
            entry["path_text"] = path_text
            entry["path_key"] = None
        if count_text != entry["count_text"]:
            entry["count_text"] = count_text
            entry["count"].configure(text=count_text)
        self._fit_ws_text(entry)

    def _fit_ws_text(self, entry: dict) -> None:
        """Elide workspace name/path, skipping unchanged width/text pairs."""
        width = entry["name"].winfo_width()
        key = (width, entry["name_text"])
        if key != entry["name_key"]:
            entry["name_key"] = key
            shown = (
                entry["name_text"] if width <= 20
                else elide(self.k_name, entry["name_text"], max(16, width - 2))
            )
            if entry["name"].cget("text") != shown:
                entry["name"].configure(text=shown)

        width = entry["path"].winfo_width()
        key = (width, entry["path_text"])
        if key != entry["path_key"]:
            entry["path_key"] = key
            shown = (
                entry["path_text"] if width <= 20
                else elide_middle(self.k_path, entry["path_text"], max(16, width - 2))
            )
            if entry["path"].cget("text") != shown:
                entry["path"].configure(text=shown)

    def _ws_hover(self, entry: dict, hover: bool) -> None:
        entry["hover"] = hover
        self._paint_ws(entry)

    def _ws_leave(self, entry: dict, event) -> None:
        if not entry["hover"]:
            return
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except Exception:
            widget = None
        while widget is not None:
            if widget is entry["frame"]:
                return
            widget = getattr(widget, "master", None)
        entry["hover"] = False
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
        border = ACCENT if selected else (PILL_BORDER if hover else BORDER)
        spine = ACCENT if selected else SPINE
        for widget in (entry["frame"], entry["inner"], entry["top"], entry["name"], entry["path"]):
            widget.configure(bg=fill)
        entry["frame"].configure(highlightbackground=border)
        entry["bar"].configure(bg=spine)
        entry["name"].configure(fg=TEXT if selected else "#e7dff8")
        entry["path"].configure(fg=ROSE if missing else DIM)
        entry["count"].configure(
            bg=ACCENT if selected else CHIP,
            fg=ACCENT_DARK if selected else CHIP_TEXT,
        )

    # ------------------------------------------------------------------- main

    def _render_header(self, ws: core.Workspace, query: str = "") -> None:
        if self.search_all and query:
            _cfg(self.main_dot, bg=ACCENT)
            _cfg(self.main_title, text="搜索结果")
            _cfg(self.main_path, text="全部工作区 · 按最近排序")
            _cfg(
                self.main_meta,
                text=f"{len(self._visible_cards)} 个匹配",
                text_color=MUTED,
            )
            return
        _cfg(self.main_dot, bg=core.workspace_color(ws.name))
        _cfg(self.main_title, text=ws.name)
        _cfg(self.main_path, text=core.short_path(ws.path, 80))
        meta = f"{len(ws.sessions)} 个对话 · 最近 {core.pretty_time(ws.last_used)}"
        if not ws.exists:
            meta += " · 路径不存在"
        _cfg(self.main_meta, text=meta, text_color=ROSE if not ws.exists else MUTED)

    def _render_main(self) -> None:
        ws = self._selected()
        if ws is None:
            self._cancel_card_grow()
            self._card_target = None
            self._visible_cards = []
            self.main_content.grid_remove()
            self.main_empty.grid()
            return
        self.main_empty.grid_remove()
        self.main_content.grid()
        self._render_header(ws)
        _cfg(self.btn_new, state="normal" if ws.exists else "disabled")
        _cfg(self.btn_resume, state="normal" if ws.exists and ws.sessions else "disabled")
        _cfg(self.btn_folder, state="normal" if ws.exists else "disabled")
        _cfg(self.btn_shortcut, state="normal" if ws.exists else "disabled")
        _cfg(self.search, state="normal")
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
        self._clear_search()
        self.focus_set()
        self._render_sessions()

    # ------------------------------------------------------------------- cards

    def _sync_session_cards(self, sessions: list[core.Session], reset: bool = False) -> None:
        """Point the pool at `sessions`; the first batch builds inline.

        Large workspaces build the remaining cards in small timer batches so a
        click never blocks for the full 120-card layout.
        """
        self._cancel_card_grow()
        self._card_target = sessions
        self._cards_source = sessions
        limit = min(len(sessions), MAX_SESSION_CARDS)
        for index in range(min(len(self._card_pool), limit)):
            self._card_pool[index].set_session(sessions[index])
        for card in self._card_pool[limit:]:
            card.hide()
            card.set_session(None)
        self._build_cards(limit)
        if reset:
            try:
                self.session_scroll._parent_canvas.yview_moveto(0)
            except Exception:
                pass
        if len(self._card_pool) < limit:
            self._card_after = self.after(16, self._grow_cards)

    def _build_cards(self, limit: int) -> None:
        sessions = self._card_target
        start = len(self._card_pool)
        for index in range(start, min(limit, start + CARD_BATCH)):
            card = _SessionCard(self.session_scroll, self)
            card.set_session(sessions[index])
            self._card_pool.append(card)
        self._index_cards(sessions)

    def _index_cards(self, sessions: list[core.Session]) -> None:
        limit = min(len(self._card_pool), len(sessions), MAX_SESSION_CARDS)
        self._session_cards = {
            sessions[index].path: self._card_pool[index]
            for index in range(limit)
        }

    def _grow_cards(self) -> None:
        self._card_after = None
        sessions = self._card_target
        if sessions is None or self._cards_source is not sessions:
            return
        limit = min(len(sessions), MAX_SESSION_CARDS)
        if len(self._card_pool) >= limit:
            return
        self._build_cards(limit)
        self._render_sessions()
        if len(self._card_pool) < limit:
            self._card_after = self.after(16, self._grow_cards)

    def _cancel_card_grow(self) -> None:
        if self._card_after is not None:
            try:
                self.after_cancel(self._card_after)
            except Exception:
                pass
            self._card_after = None

    def _view_for(self, ws: core.Workspace, query: str) -> list[core.Session]:
        """Displayed sessions for the scope and query, cached for card growth."""
        key = (ws.key, query, self.search_all, id(self.sessions), id(ws.sessions))
        if key != self._view_key:
            self._view_key = key
            if query:
                source = self.sessions if self.search_all else ws.sessions
                self._view_list = [session for session in source if query in session.blob]
            else:
                self._view_list = ws.sessions
        return self._view_list

    def _render_sessions(self) -> None:
        self._search_after = None
        ws = self._selected()
        if ws is None:
            self._visible_cards = []
            return
        query = self.search.get().strip().lower()
        sessions = self._view_for(ws, query)
        if self._cards_source is not sessions:
            self._sync_session_cards(sessions, reset=ws.key != self._cards_key)
            self._cards_key = ws.key

        limit = len(self._session_cards)
        next_frame = None
        for index in range(limit - 1, -1, -1):
            card = self._card_pool[index]
            card.show(next_frame)
            next_frame = card.frame
        self._visible_cards = [self._card_pool[index] for index in range(limit)]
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
