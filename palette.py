"""Ctrl+P command palette: jump to workspaces/chats or run an action."""

from __future__ import annotations

import tkinter as tk

import core
from theme import BG, BORDER, CARD, DIM, PANEL, PILL_BORDER, SELECTED, TEXT
from widgets import SearchEntry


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
            ("Git 管理", app._open_git),
            ("使用统计", lambda: app._goto_view("统计")),
            ("刷新会话", app._scan),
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
