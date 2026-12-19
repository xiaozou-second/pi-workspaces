"""Ctrl+P command palette: jump to workspaces/chats or run an action."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import core
import rank
from theme import (
    ACCENT,
    ACCENT_DARK,
    BG,
    BORDER,
    CARD,
    CHIP,
    DIM,
    GRAD_A,
    GRAD_B,
    MUTED,
    PANEL,
    PILL_BORDER,
    SELECTED,
    SURFACE,
    TEXT,
)
from widgets import Button, SearchEntry


class QuickSwitch(tk.Frame):
    """Type to filter workspaces, sessions and commands; Enter activates the top hit."""

    def __init__(self, app) -> None:
        super().__init__(app, bg=BG, bd=0, highlightthickness=0)
        self.app = app
        self.entries: list[tuple[str, object, str]] = []
        self.shown: list[tuple[str, object, str]] = []

        for ws in app.workspaces:
            hay = f"{ws.name}\n{ws.path}".lower()
            self.entries.append(("ws", ws, hay))
        for session in app.sessions[:200]:
            if app.selected_key and session.key == app.selected_key:
                continue
            ws = app.by_key.get(session.key)
            where = ws.name if ws else core.base_name(session.cwd)
            title = app._session_title(session)
            hay = f"{title}\n{app._haystack(session)}\n{where}".lower()
            self.entries.append(("session", session, hay))
        for label, action in self._commands():
            self.entries.append(("cmd", (label, action), label.lower()))

        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        self.bind("<Button-1>", lambda _e: self._close())

        shell = tk.Frame(self, bg=PILL_BORDER, bd=0, highlightthickness=0)
        shell.place(relx=0.5, y=70, anchor="n", width=560)
        card = tk.Frame(shell, bg=PANEL, bd=0, highlightthickness=0)
        card.pack(fill="both", expand=True, padx=1, pady=1)
        card.bind("<Button-1>", lambda _e: "break")

        self.search = SearchEntry(
            card, "跳转到工作区、对话，或输入命令…", width=520, height=40,
            font=app.k_entry, radius=12,
        )
        self.search.pack(fill="x", padx=12, pady=(12, 8))
        self.listbox = tk.Listbox(
            card, bg=CARD, fg=TEXT, font=app.k_body, bd=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=BORDER, activestyle="none",
            selectbackground=SELECTED, selectforeground=TEXT, exportselection=False,
            height=11, cursor="hand2", relief="flat",
        )
        self.listbox.pack(fill="both", expand=True, padx=12)
        tk.Label(
            card, text="↑↓ 选择 · Enter 打开 · Esc 关闭",
            font=app.k_tiny, fg=DIM, bg=PANEL,
        ).pack(anchor="w", padx=14, pady=(8, 10))

        self.search.bind("<KeyRelease>", lambda _e: (self._filter(), "break")[1])
        self.search.bind("<Down>", lambda _e: self._move(1))
        self.search.bind("<Up>", lambda _e: self._move(-1))
        self.search.bind("<Return>", lambda _e: (self._activate(), "break")[1])
        self.search.bind("<Escape>", lambda _e: (self._close(), "break")[1])
        self.listbox.bind("<ButtonRelease-1>", lambda _e: self._activate())
        self.listbox.configure(cursor="hand2")

        self._filter()
        self.search.focus_set()

    # ------------------------------------------------------------ commands

    def _commands(self):
        app = self.app

        def fav_scope() -> None:
            app._on_scope(app._scope_label("fav"))

        def chat_scope() -> None:
            app._on_scope(app._scope_label("ws"))

        return [
            ("新建对话", app._new_chat_selected),
            ("预览当前对话", app._preview_selected),
            ("Git 管理", app._open_git),
            ("使用统计", lambda: app._goto_view("统计")),
            ("切换时间范围", app._cycle_range),
            ("刷新会话", lambda: app._scan(fresh=True)),
            ("添加工作区", app._add_workspace),
            ("在编辑器中打开", app._open_editor),
            ("在终端中打开", app._open_terminal),
            ("打开工作区目录", app._open_folder),
            ("只看收藏", fav_scope),
            ("只看本工作区", chat_scope),
            ("清理老会话", app._open_cleanup),
            ("已归档会话", app._open_archives),
            ("桌面快捷方式", app._shortcut_selected),
            ("设置", app._open_settings),
        ]

    # -------------------------------------------------------------- filter

    def _related(self, app, session) -> list:
        """Up to three sessions sharing the most vocabulary with this one."""
        try:
            sessions = app.sessions
            by_path = {item.path: item for item in sessions}
            rows = rank.related(session, sessions, limit=3, extras=app.aliases)
            return [by_path[path] for path, _score in rows if path in by_path]
        except Exception:
            return []

    def _reopen(self, session) -> None:
        app = self.app
        self._close()
        app._preview_overlay = PreviewOverlay(app, session)

    def _close(self, _event=None) -> str:
        self.destroy()
        self.app._palette = None
        self.app.focus_set()
        return "break"

    def _filter(self) -> None:
        query = self.search.get().strip().lower()
        hits = [item for item in self.entries if not query or query in item[2]]
        self.shown = hits[:80]
        self.listbox.delete(0, "end")
        for kind, obj, _hay in self.shown:
            if kind == "ws":
                self.listbox.insert("end", f"  ▸ {obj.name}    {core.short_path(obj.path, 40)}")
            elif kind == "cmd":
                self.listbox.insert("end", f"  ⌘ {obj[0]}")
            else:
                fav = "★ " if self.app._is_favorite(obj) else ""
                self.listbox.insert("end", f"  π {fav}{self.app._session_title(obj)}")
        if self.shown:
            self.listbox.selection_set(0)
            self.listbox.see(0)
        else:
            self.listbox.insert("end", "  没有匹配项")

    def _move(self, delta: int) -> str:
        count = len(self.shown)
        if not count:
            return "break"
        current = self.listbox.curselection()
        index = (current[0] if current else 0) + delta
        index = max(0, min(count - 1, index))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.see(index)
        return "break"

    def _activate(self) -> str:
        current = self.listbox.curselection()
        if not current or current[0] >= len(self.shown):
            return "break"
        kind, obj, _hay = self.shown[current[0]]
        self._close()
        if kind == "ws":
            self.app._select(obj.key)
            self.app._reveal_ws_row(obj.key)
        elif kind == "cmd":
            obj[1]()
        else:
            self.app._open_session(obj)
        return "break"


class PreviewOverlay(tk.Frame):
    """Space-key preview card: first prompt, last line, touched files."""

    def __init__(self, app, session) -> None:
        super().__init__(app, bg=BG, bd=0, highlightthickness=0)
        self.app = app
        self.session = session
        self.takefocus = 1
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        self.bind("<Button-1>", lambda _e: self._close())
        for key in ("<Escape>", "<space>", "<Return>"):
            self.bind(key, lambda _e: (self._close(), "break")[1])

        shell = tk.Frame(self, bg=PILL_BORDER, bd=0, highlightthickness=0)
        shell.place(relx=0.5, y=70, anchor="n", width=620)
        card = tk.Frame(shell, bg=PANEL, bd=0, highlightthickness=0)
        card.pack(fill="both", expand=True, padx=1, pady=1)
        card.bind("<Button-1>", lambda _e: "break")

        inner = tk.Frame(card, bg=PANEL, bd=0, highlightthickness=0)
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        title = app._session_title(session)
        tk.Label(
            inner, text=title, font=app.k_h2, fg=TEXT, bg=PANEL, anchor="w",
            justify="left", wraplength=560,
        ).pack(anchor="w")
        where = app.by_key.get(session.key)
        ws_name = where.name if where else core.base_name(session.cwd)
        meta = " · ".join(part for part in (
            ws_name,
            core.pretty_time(session.updated),
            f"{session.messages} 条",
            session.model or "",
        ) if part)
        tk.Label(
            inner, text=meta, font=app.k_tiny, fg=DIM, bg=PANEL, anchor="w",
        ).pack(anchor="w", pady=(3, 10))

        intro = {}
        try:
            intro = core.session_intro(session.path)
        except Exception:
            intro = {}
        sections = (
            ("首条提问", intro.get("first") or "—"),
            ("最近", intro.get("last") or "—"),
        )
        for label, body in sections:
            tk.Label(
                inner, text=label, font=app.k_group, fg=DIM, bg=PANEL, anchor="w",
            ).pack(anchor="w", pady=(8, 3))
            box = tk.Label(
                inner, text=body, font=app.k_body, fg=TEXT, bg=SURFACE,
                anchor="w", justify="left", wraplength=560, padx=12, pady=8,
            )
            box.pack(fill="x")
        files = intro.get("files") or []
        if files:
            tk.Label(
                inner, text="改动文件", font=app.k_group, fg=DIM, bg=PANEL, anchor="w",
            ).pack(anchor="w", pady=(8, 3))
            names = "\n".join(Path(item).name for item in files)
            tk.Label(
                inner, text=names, font=app.k_body, fg=TEXT, bg=SURFACE,
                anchor="w", justify="left", wraplength=560, padx=12, pady=8,
            ).pack(fill="x")

        others = self._related(app, session)
        if others:
            tk.Label(
                inner, text="相关对话", font=app.k_group, fg=DIM, bg=PANEL, anchor="w",
            ).pack(anchor="w", pady=(8, 3))
            box = tk.Frame(inner, bg=SURFACE, bd=0, highlightthickness=0)
            box.pack(fill="x")
            for other in others:
                row = tk.Label(
                    box, text=f"{app._session_title(other)}  ·  {core.pretty_time(other.updated)}",
                    font=app.k_body, fg=MUTED, bg=SURFACE, anchor="w",
                    padx=12, pady=6, cursor="hand2",
                )
                row.pack(fill="x")
                row.bind("<Enter>", lambda _e, w=row: w.configure(bg=CARD, fg=TEXT))
                row.bind("<Leave>", lambda _e, w=row: w.configure(bg=SURFACE, fg=MUTED))
                row.bind("<Button-1>", lambda _e, target=other: self._reopen(target))

        bar = tk.Frame(inner, bg=PANEL, bd=0, highlightthickness=0)
        bar.pack(fill="x", pady=(14, 0))
        Button(
            bar, "打开对话", lambda: (self._close(), app._open_session(session)),
            width=104, height=34, radius=12, font=app.k_small,
            fill=(GRAD_A, GRAD_B), text_color=ACCENT_DARK,
        ).pack(side="left")
        Button(
            bar, "复制 Markdown", lambda: app._copy_session_markdown(session),
            width=124, height=34, radius=12, font=app.k_small, fill=SURFACE,
            hover=CARD, text_color=MUTED, hover_text_color=TEXT,
        ).pack(side="left", padx=(8, 0))
        Button(
            bar, "关闭", self._close, width=72, height=34, radius=12,
            font=app.k_small, fill=SURFACE, hover=CARD, text_color=MUTED,
            hover_text_color=TEXT,
        ).pack(side="right")
        self.focus_set()

    def _related(self, app, session) -> list:
        """Up to three sessions sharing the most vocabulary with this one."""
        try:
            sessions = app.sessions
            by_path = {item.path: item for item in sessions}
            rows = rank.related(session, sessions, limit=3, extras=app.aliases)
            return [by_path[path] for path, _score in rows if path in by_path]
        except Exception:
            return []

    def _reopen(self, session) -> None:
        app = self.app
        self._close()
        app._preview_overlay = PreviewOverlay(app, session)

    def _close(self, _event=None) -> str:
        self.destroy()
        if getattr(self.app, "_preview_overlay", None) is self:
            self.app._preview_overlay = None
        self.app.focus_set()
        return "break"
