"""Tk row rendering mixed into the launcher window."""

from __future__ import annotations

import tkinter as tk

import core
from theme import (
    ACCENT,
    BORDER,
    CARD,
    CARD_HOVER,
    DIM,
    FONT,
    FONT_TITLE,
    MAX_SESSION_CARDS,
    MUTED,
    ROSE,
    SELECTED,
    TEXT,
    bind_click,
)


class RowsMixin:
    def _render_workspaces(self) -> None:
        self.ws_count.configure(text=str(len(self.workspaces)))
        for child in self.ws_scroll.winfo_children():
            child.destroy()
        if not self.workspaces:
            tk.Label(
                self.ws_scroll, text="还没有工作区", bg=PANEL, fg=DIM, font=(FONT, 11)
            ).pack(pady=22)
            return
        for ws in self.workspaces:
            self._workspace_row(ws)

    def _workspace_row(self, ws: core.Workspace) -> None:
        selected = ws.key == self.selected_key
        fill = SELECTED if selected else CARD
        row = tk.Frame(
            self.ws_scroll,
            bg=fill,
            bd=0,
            highlightthickness=1,
            highlightbackground=ACCENT if selected else BORDER,
        )
        row.pack(fill="x", padx=3, pady=3)
        if selected:
            tk.Frame(row, bg=ACCENT, width=3).pack(side="left", fill="y")
        inner = tk.Frame(row, bg=fill)
        inner.pack(side="left", fill="both", expand=True, padx=11, pady=8)
        top = tk.Frame(inner, bg=fill)
        top.pack(fill="x")
        top.grid_columnconfigure(0, weight=1)

        display_name = ws.name if len(ws.name) <= 26 else ws.name[:25] + "…"
        label = ("★ " if ws.pinned else "") + display_name
        name = tk.Label(
            top, text=label, bg=fill, fg=TEXT if selected else "#e7dff8",
            font=(FONT, 12, "bold"), anchor="w",
        )
        name.grid(row=0, column=0, sticky="w")
        count = tk.Label(
            top, text=f"{len(ws.sessions)} 会话", bg=fill,
            fg=MUTED if selected else DIM, font=(FONT, 9), anchor="e",
        )
        count.grid(row=0, column=1, sticky="e")

        path_text = core.short_path(ws.path, 46)
        if not ws.exists:
            path_text = "⚠ " + path_text
        path = tk.Label(
            inner, text=path_text, bg=fill, fg=ROSE if not ws.exists else DIM,
            font=(FONT, 9), anchor="w",
        )
        path.pack(fill="x", pady=(2, 0))

        click = lambda: self._select(ws.key)
        double = lambda: self._new_chat(ws.key)
        menu = lambda e: self._workspace_menu(e, ws.key)
        widgets = (row, inner, top, name, count, path)
        for widget in widgets:
            bind_click(widget, click, double, menu)

        def paint(color: str) -> None:
            for widget in widgets:
                try:
                    widget.configure(bg=color)
                except Exception:
                    pass

        for widget in widgets:
            widget.bind("<Enter>", lambda _e: None if selected else paint(CARD_HOVER))
            widget.bind("<Leave>", lambda _e: None if selected else paint(fill))

    def _render_main(self) -> None:
        ws = self._selected()
        if ws is None:
            self.main_content.grid_remove()
            self.main_empty.grid()
            return
        self.main_empty.grid_remove()
        self.main_content.grid()
        self.main_title.configure(text=ws.name)
        self.main_path.configure(text=core.short_path(ws.path, 80))
        meta = f"{len(ws.sessions)} 个对话 · 最近 {core.pretty_time(ws.last_used)}"
        if not ws.exists:
            meta += " · 路径不存在"
        self.main_meta.configure(text=meta, text_color=ROSE if not ws.exists else MUTED)
        self.btn_new.configure(state="normal" if ws.exists else "disabled")
        self.btn_resume.configure(state="normal" if ws.exists and ws.sessions else "disabled")
        self.btn_folder.configure(state="normal" if ws.exists else "disabled")
        self.btn_shortcut.configure(state="normal" if ws.exists else "disabled")
        self.search.configure(state="normal")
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

    def _destroy_session_cards(self) -> None:
        for card in self._session_cards.values():
            try:
                card.destroy()
            except Exception:
                pass
        self._session_cards.clear()
        if self._empty_label is not None:
            try:
                self._empty_label.destroy()
            except Exception:
                pass
            self._empty_label = None
        self._cards_ws = None

    def _render_sessions(self) -> None:
        self._search_after = None
        ws = self._selected()
        if ws is None:
            return
        if self._cards_ws != ws.key:
            self._destroy_session_cards()
            for session in ws.sessions[:MAX_SESSION_CARDS]:
                self._session_row(session)
            self._cards_ws = ws.key
        query = self.search.get().strip().lower()
        visible = 0
        for session in ws.sessions[:MAX_SESSION_CARDS]:
            card = self._session_cards.get(session.path)
            if card is None:
                continue
            match = (
                not query
                or query in session.title.lower()
                or query in (session.name or "").lower()
                or query in (session.model or "").lower()
            )
            if match:
                card.pack(fill="x", padx=3, pady=3)
                visible += 1
            else:
                card.pack_forget()
        if visible == 0:
            if self._empty_label is None:
                self._empty_label = tk.Label(
                    self.session_scroll, text="", bg=PANEL, fg=DIM, font=(FONT, 11), pady=24
                )
            self._empty_label.configure(
                text="没有匹配的对话" if query else "还没有对话，点「新建对话」开始。"
            )
            self._empty_label.pack(pady=10)
        elif self._empty_label is not None:
            self._empty_label.pack_forget()

    def _session_row(self, session: core.Session) -> None:
        card = tk.Frame(
            self.session_scroll, bg=CARD, bd=0, highlightthickness=1, highlightbackground=BORDER
        )
        card.grid_columnconfigure(1, weight=1)

        badge = tk.Label(
            card, text="π", bg="#2d2340", fg=ACCENT, font=(FONT_TITLE, 14, "bold"),
            width=2, height=1,
        )
        badge.grid(row=0, column=0, rowspan=2, padx=(10, 10), pady=10)

        title_text = session.title if len(session.title) <= 72 else session.title[:71] + "…"
        title = tk.Label(
            card, text=title_text, bg=CARD, fg=TEXT, font=(FONT, 12, "bold"),
            anchor="w", justify="left",
        )
        title.grid(row=0, column=1, sticky="ew", pady=(10, 0))
        meta = f"{core.pretty_date(session.updated)} · {session.messages} 条 · {session.model or '—'}"
        sub = tk.Label(card, text=meta, bg=CARD, fg=DIM, font=(FONT, 9), anchor="w")
        sub.grid(row=1, column=1, sticky="ew", pady=(1, 10))

        open_btn = tk.Label(
            card, text="打开", bg=CARD, fg=ACCENT, font=(FONT, 10, "bold"),
            padx=10, pady=2, highlightthickness=1, highlightbackground="#6b4460",
        )
        open_btn.grid(row=0, column=2, rowspan=2, padx=10)

        self._session_cards[session.path] = card
        open_session = lambda: self._open_session(session)
        menu = lambda e: self._session_menu(e, session)
        for widget in (card, badge, title, sub, open_btn):
            bind_click(widget, open_session, open_session, menu)

        def enter(_event) -> None:
            for widget in (card, title, sub, open_btn):
                widget.configure(bg=CARD_HOVER)

        def leave(_event) -> None:
            for widget in (card, title, sub, open_btn):
                widget.configure(bg=CARD)

        for widget in (card, badge, title, sub, open_btn):
            widget.bind("<Enter>", enter)
            widget.bind("<Leave>", leave)

