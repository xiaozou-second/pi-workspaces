"""Pi Workspaces - a small dark launcher for pi sessions."""

from __future__ import annotations

import ctypes
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

from actions import _SCOPES, ActionsMixin
from rows import RowsMixin, _cfg
from scroller import ScrollArea
from widgets import Button, Pill, SearchEntry, Segmented, ask_text, round_corners
from theme import (
    ACCENT,
    ACCENT2,
    ACCENT_DARK,
    AMBER,
    AVATAR_INK,
    BG,
    BORDER,
    CARD_HOVER,
    DARK_TITLEBAR,
    DIM,
    FONT,
    FONT_FALLBACKS,
    FONT_TITLE,
    GRAD_A,
    GRAD_B,
    MAX_SESSION_CARDS,
    MUTED,
    PANEL,
    SPINE,
    SURFACE,
    TEAL,
    TEXT,
    TITLE_FALLBACKS,
)

ICON = Path(__file__).resolve().parent / "assets" / "pi.ico"
ICON_PNG = Path(__file__).resolve().parent / "assets" / "pi.png"
ERROR_LOG = core.STATE_DIR / "error.log"


class PiWorkspaces(ActionsMixin, RowsMixin, tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.configure(bg=BG)
        self.title(core.APP_NAME)
        self.minsize(1000, 660)
        self.ui_state = core.load_state()
        geom = self.ui_state.get("geometry")
        if isinstance(geom, str) and self._valid_geometry(geom):
            self.geometry(geom)
        else:
            self._center_if_needed()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        try:
            if core.IS_WIN and ICON.exists():
                self.iconbitmap(default=str(ICON))
            elif ICON_PNG.exists():
                self._icon_image = tk.PhotoImage(file=str(ICON_PNG))
                self.iconphoto(True, self._icon_image)
        except Exception:
            pass

        self.workspaces: list[core.Workspace] = []
        self.sessions: list[core.Session] = []
        self.by_key: dict[str, core.Workspace] = {}
        self.selected_key: str | None = self.ui_state.get("lastSelected")
        self.queue: queue.Queue = queue.Queue()
        self.scanning = False
        self._flash_id = 0
        self._stats_running = False
        self._session_cards: dict[str, object] = {}
        self._card_pool: list = []
        self._cards_source: list[core.Session] | None = None
        self._cards_key: str | None = None
        self._card_limit = MAX_SESSION_CARDS
        self._more_row = None
        self._preview_overlay = None
        self.range_days = int(self.ui_state.get("searchRange") or 0)
        if self.range_days not in (7, 30):
            self.range_days = 0
        self._card_target: list[core.Session] | None = None
        self._card_after: str | None = None
        self._view_key = None
        self._view_list: list[core.Session] = []
        self._visible_cards: list = []
        self._group_labels: dict[str, tk.Label] = {}
        self._group_headers: dict[str, tk.Frame] = {}
        self._groups_key: tuple | None = None
        self.scope_mode = self.ui_state.get("searchScope") or (
            "all" if self.ui_state.get("searchAll") else "ws"
        )
        self.search_all = self.scope_mode != "ws"
        self.favorites: set[str] = set(self.ui_state.get("favorites") or [])
        self.aliases: dict[str, str] = dict(self.ui_state.get("aliases") or {})
        self._content_hits: dict[str, str] = {}
        self._content_scores: dict[str, float] = {}
        self._content_query = ""
        self._content_token = 0
        self._content_version = 0
        self._active_sessions: set[str] = set()
        self._ws_rows: dict[str, dict] = {}
        self._ws_order: list[str] = []
        self._ws_empty: tk.Label | None = None
        self._empty_label: tk.Label | None = None
        self._search_after: str | None = None
        self._state_dirty = False
        self._save_after: str | None = None
        self._scan_again = False
        self._exists: dict[str, bool] = {}
        self._reveal_pending = False
        self._reveal_after: str | None = None
        self._remote = None
        self._tunnel = None
        self.git_info: dict[str, core.GitInfo] = {}
        self._previews: dict[str, str] = {}
        self._watch_sig: int | None = None
        self._watch_busy = False
        self._scan_silent = False
        self._git_panel = None
        self._stats_panel = None
        self._palette = None
        self._cleanup_dialog = None
        self._archive_dialog = None
        self._auto_checked = False
        self.main_empty = None

        self._fonts()
        self._build()
        # Menus and the empty state are only needed on demand; building them
        # eagerly adds a dozen Tk widgets to a launch the user never sees.
        self._ctx_menu: tk.Menu | None = None
        self._settings_menu: tk.Menu | None = None
        self._auto_var = tk.BooleanVar(value=bool(self.ui_state.get("autoDiscover", True)))
        self._autostart_var = tk.BooleanVar(value=core.autostart_enabled())
        self._render_all()
        self.bind("<Control-f>", self._focus_search)
        self.bind("<Control-r>", lambda _e: self._scan(fresh=True))
        self.bind("<F5>", lambda _e: self._scan(fresh=True))
        self.bind("<Control-n>", lambda _e: self._new_chat_selected())
        self.bind("<Control-p>", self._quick_switch)
        self.bind("<space>", self._preview_selected)
        self.bind("<Control-g>", lambda _e: self._toggle_git())
        for index, name in enumerate(("对话", "Git", "统计"), start=1):
            self.bind(f"<Control-Key-{index}>", lambda _e, view=name: self._goto_view(view))
        self.bind("<Escape>", self._escape)
        self.bind("<Up>", lambda _e: self._move_selection(-1))
        self.bind("<Down>", lambda _e: self._move_selection(1))
        self.bind("<Return>", self._on_return)
        self.after(20, self._prime_cache)
        self.after(50, self._set_dark_titlebar)
        self.after(0, self._scan)
        self.after(40, self._poll_queue)
        self.after(1500, self._stats_loop)
        self.after(4000, self._watch_tick)

    # ------------------------------------------------------------------ setup

    def report_callback_exception(self, exc, val, tb) -> None:
        try:
            core.ensure_dirs()
            ERROR_LOG.write_text("".join(traceback.format_exception(exc, val, tb)), encoding="utf-8")
        except Exception:
            pass

    def _fonts(self) -> None:
        available = set(tkfont.families(self))
        self.font_family = next((name for name in (FONT, *FONT_FALLBACKS) if name in available), "TkDefaultFont")
        self.font_title = next((name for name in (FONT_TITLE, *TITLE_FALLBACKS) if name in available), self.font_family)

        # One family, a handful of sizes: every widget shares these fonts, and
        # the row renderer can measure exact pixel widths for ellipsis.
        self.k_display = tkfont.Font(family=self.font_title, size=24, weight="bold")
        self.k_h1 = tkfont.Font(family=self.font_family, size=20, weight="bold")
        self.k_h2 = tkfont.Font(family=self.font_family, size=14, weight="bold")
        self.k_small = tkfont.Font(family=self.font_family, size=11)
        self.k_tiny = tkfont.Font(family=self.font_family, size=10)
        self.k_name = tkfont.Font(family=self.font_family, size=12, weight="bold")
        self.k_count = tkfont.Font(family=self.font_family, size=9)
        self.k_path = tkfont.Font(family=self.font_family, size=9)
        self.k_title = tkfont.Font(family=self.font_family, size=12, weight="bold")
        self.k_sub = tkfont.Font(family=self.font_family, size=10)
        self.k_badge = tkfont.Font(family=self.font_title, size=14, weight="bold")
        self.k_open = tkfont.Font(family=self.font_family, size=10, weight="bold")
        self.k_body = tkfont.Font(family=self.font_family, size=11)
        self.k_group = tkfont.Font(family=self.font_family, size=9, weight="bold")
        self.k_avatar = tkfont.Font(family=self.font_family, size=11, weight="bold")
        self.k_pi = tkfont.Font(family=self.font_title, size=20, weight="bold")
        self.k_big_pi = tkfont.Font(family=self.font_title, size=64, weight="bold")
        self.k_entry = tkfont.Font(family=self.font_family, size=12)
        self.k_button = tkfont.Font(family=self.font_family, size=12, weight="bold")

    def _valid_geometry(self, geom: str) -> bool:
        match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geom)
        if not match:
            return False
        w, h = int(match.group(1)), int(match.group(2))
        return w >= 900 and h >= 600

    def _center_if_needed(self) -> None:
        try:
            w, h = 1200, 780
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        except Exception:
            pass

    def _set_dark_titlebar(self) -> None:
        if not core.IS_WIN:
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            for attr in (20, 19):
                value = ctypes.c_int(1 if DARK_TITLEBAR else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = tk.Frame(self, bg=BG, bd=0, highlightthickness=0)
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        badge = self._accent_badge(header)
        badge.grid(row=0, column=0, rowspan=2, padx=(0, 13))

        tk.Label(
            header, text=core.APP_NAME, font=self.k_display, fg=TEXT, bg=BG,
            anchor="w",
        ).grid(row=0, column=1, sticky="w")
        tk.Label(
            header,
            text="工作区与对话启动器 · 记录你打开过的项目",
            font=self.k_small,
            fg=DIM,
            bg=BG,
            anchor="w",
        ).grid(row=1, column=1, sticky="w", pady=(1, 0))

        controls = tk.Frame(header, bg=BG, bd=0, highlightthickness=0)
        controls.grid(row=0, column=2, rowspan=2, sticky="e")
        self.mode_var = tk.StringVar(value="标签页" if self.ui_state.get("openMode") != "window" else "新窗口")
        self.mode = Segmented(
            controls, ["标签页", "新窗口"], self.mode_var, self._on_mode,
            width=152, height=34, radius=11, font=self.k_small,
        )
        self.mode.pack(side="left", padx=(0, 8))
        self.refresh_btn = Button(
            controls, "刷新", lambda: self._scan(fresh=True), width=68, height=34, radius=12,
            font=self.k_small, fill=SURFACE, hover=CARD_HOVER,
            text_color=MUTED, hover_text_color=TEXT,
        )
        self.refresh_btn.pack(side="left", padx=(0, 8))
        self.settings_btn = Button(
            controls, "设置", self._open_settings, width=64, height=34, radius=12,
            font=self.k_small, fill=SURFACE, hover=CARD_HOVER,
            text_color=MUTED, hover_text_color=TEXT,
        )
        self.settings_btn.pack(side="left", padx=(0, 8))
        self.add_btn = Button(
            controls, "＋ 添加工作区", self._add_workspace, width=122, height=34,
            radius=12, font=self.k_button, fill=(GRAD_A, GRAD_B),
            text_color=ACCENT_DARK,
        )
        self.add_btn.pack(side="left")

        body = tk.Frame(self, bg=BG, bd=0, highlightthickness=0)
        body.grid(row=1, column=0, sticky="nsew", padx=18, pady=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        sidebar = tk.Frame(body, bg=PANEL, width=330, bd=0, highlightthickness=0)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(1, weight=1)
        sidebar.grid_columnconfigure(0, weight=1)

        side_head = tk.Frame(sidebar, bg=PANEL, bd=0, highlightthickness=0)
        side_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(15, 7))
        side_head.grid_columnconfigure(0, weight=1)
        tk.Label(
            side_head, text="工作区", font=self.k_h2, fg=TEXT, bg=PANEL, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.ws_count = Pill(
            side_head, "0", width=32, height=19, font=self.k_tiny,
        )
        self.ws_count.grid(row=0, column=1, sticky="e")

        self.ws_scroll = ScrollArea(sidebar, bg=PANEL)
        self.ws_scroll.grid(row=1, column=0, sticky="nsew", padx=9, pady=(0, 4))
        self.side_hint = tk.Label(
            sidebar,
            text=self._hint_text(),
            font=self.k_tiny,
            fg=DIM,
            bg=PANEL,
            anchor="w",
        )
        self.side_hint.grid(row=2, column=0, sticky="w", padx=20, pady=(0, 13))

        main = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        # View switch sits above both pages so it stays reachable in Git view.
        viewbar = tk.Frame(main, bg=PANEL, bd=0, highlightthickness=0)
        viewbar.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 0))
        viewbar.grid_columnconfigure(0, weight=1)
        self.view_var = tk.StringVar(value="对话")
        self.view_seg = Segmented(
            viewbar, ["对话", "Git", "统计"], self.view_var, self._on_view,
            width=186, height=30, radius=10, font=self.k_small,
        )
        self.view_seg.grid(row=0, column=1, sticky="e")

        self.main_content = tk.Frame(main, bg=PANEL, bd=0, highlightthickness=0)
        self.main_content.grid(row=1, column=0, sticky="nsew")
        self.main_content.grid_columnconfigure(0, weight=1)
        self.main_content.grid_rowconfigure(3, weight=1)

        head = tk.Frame(self.main_content, bg=PANEL, bd=0, highlightthickness=0)
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(8, 0))
        head.grid_columnconfigure(1, weight=1)
        self.main_dot = tk.Canvas(
            head, width=12, height=12, bg=PANEL, bd=0, highlightthickness=0,
        )
        self.main_dot.grid(row=0, column=0, sticky="w", padx=(0, 9))
        self.main_dot.create_oval(1, 1, 11, 11, fill=ACCENT, outline=SPINE)
        self._main_dot_item = self.main_dot.find_all()[0]
        self.main_title = tk.Label(
            head, text="", font=self.k_h1, fg=TEXT, bg=PANEL, anchor="w"
        )
        self.main_title.grid(row=0, column=1, sticky="w")
        self.main_path = tk.Label(
            head, text="", font=self.k_small, fg=DIM, bg=PANEL, anchor="w"
        )
        self.main_path.grid(row=1, column=1, sticky="w", pady=(2, 0))
        self.main_meta = tk.Label(
            head, text="", font=self.k_small, fg=MUTED, bg=PANEL, anchor="w"
        )
        self.main_meta.grid(row=2, column=1, sticky="w", pady=(5, 0))
        self.main_git = tk.Label(
            head, text="", font=self.k_small, fg=TEAL, bg=PANEL, anchor="w"
        )
        self.main_git.grid(row=3, column=1, sticky="w", pady=(3, 0))

        actions = tk.Frame(self.main_content, bg=PANEL, bd=0, highlightthickness=0)
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=(13, 0))
        self.btn_new = Button(
            actions, "＋ 新建对话", self._new_chat_selected, width=112, height=36,
            radius=12, font=self.k_button, fill=(GRAD_A, GRAD_B),
            text_color=ACCENT_DARK,
        )
        self.btn_new.pack(side="left")
        self.btn_resume = self._outline_button(actions, "继续最近", self._resume_selected)
        self.btn_resume.pack(side="left", padx=(8, 0))
        self.btn_folder = self._outline_button(actions, "打开目录", self._open_folder)
        self.btn_folder.pack(side="left", padx=(8, 0))
        self.btn_shortcut = self._outline_button(actions, "桌面快捷方式", self._shortcut_selected)
        self.btn_shortcut.pack(side="left", padx=(8, 0))
        self.btn_git = self._outline_button(actions, "Git 管理", self._open_git)
        self.btn_git.pack(side="left", padx=(8, 0))

        search_row = tk.Frame(self.main_content, bg=PANEL, bd=0, highlightthickness=0)
        search_row.grid(row=2, column=0, sticky="ew", padx=22, pady=(13, 0))
        search_row.grid_columnconfigure(0, weight=1)
        self.search = SearchEntry(
            search_row, "搜索对话（标题、模型、内容）", height=36, font=self.k_entry,
            on_clear=self._on_search_clear,
        )
        self.search.grid(row=0, column=0, sticky="ew")
        self.scope_var = tk.StringVar(value=self._scope_label(self.scope_mode))
        self.scope = Segmented(
            search_row, [label for label, _mode in _SCOPES], self.scope_var, self._on_scope,
            width=238, height=36, radius=11, font=self.k_small,
        )
        self.range_btn = Button(
            search_row, self._range_label(), self._cycle_range, width=88, height=36,
            radius=12, font=self.k_small, fill=SURFACE, hover=CARD_HOVER,
            text_color=MUTED, hover_text_color=TEXT,
        )
        self.range_btn.grid(row=0, column=1, padx=(8, 0))
        self.scope.grid(row=0, column=2, padx=(8, 0))
        self.search_count = tk.Label(
            search_row, text="", width=6, font=self.k_tiny, fg=DIM, bg=PANEL, anchor="e",
        )
        self.search_count.grid(row=0, column=3, padx=(8, 0))
        self.search.bind("<KeyRelease>", self._schedule_filter)
        self.search.bind("<Escape>", lambda e: (self._escape(e), "break")[1])

        self.session_scroll = ScrollArea(self.main_content, bg=PANEL)
        self.session_scroll.grid(row=3, column=0, sticky="nsew", padx=18, pady=(10, 18))

        status = tk.Frame(self, bg=BG, bd=0, highlightthickness=0)
        status.grid(row=2, column=0, sticky="ew", padx=26, pady=(7, 10))
        status.grid_columnconfigure(1, weight=1)
        self.status_dot = tk.Canvas(
            status, width=7, height=7, bg=BG, bd=0, highlightthickness=0,
        )
        self.status_dot.grid(row=0, column=0, padx=(1, 7))
        self._status_dot = self.status_dot.create_oval(
            1, 1, 6, 6, fill=SPINE, outline=""
        )
        self.status_left = tk.Label(
            status, text="正在准备…", font=self.k_tiny, fg=DIM, bg=BG, anchor="w"
        )
        self.status_left.grid(row=0, column=1, sticky="w")
        self.status_right = tk.Label(
            status, text="", font=self.k_tiny, fg=DIM, bg=BG, anchor="e"
        )
        self.status_right.grid(row=0, column=2, sticky="e")

        round_corners(sidebar, radius=22, fill=PANEL, outer=BG)
        round_corners(main, radius=22, fill=PANEL, outer=BG)

    def _accent_badge(self, parent):
        """A pink→lilac tile with rounded corners, painted once at startup."""
        try:
            scale = max(1.0, min(2.0, self.winfo_fpixels("1i") / 96.0))
        except Exception:
            scale = 1.0
        size = max(40, int(round(46 * scale)))
        radius = size * 0.33
        canvas = tk.Canvas(
            parent, width=size, height=size, bg=BG, bd=0,
            highlightthickness=0, cursor="arrow",
        )
        image = tk.PhotoImage(width=size, height=size)
        top, bottom = (244, 141, 190), (168, 143, 243)
        span = max(1, 2 * (size - 1))
        table = [
            "#%02x%02x%02x" % (
                int(top[0] + (bottom[0] - top[0]) * i / span + 0.5),
                int(top[1] + (bottom[1] - top[1]) * i / span + 0.5),
                int(top[2] + (bottom[2] - top[2]) * i / span + 0.5),
            )
            for i in range(span + 1)
        ]
        # Precompute the rounded-corner mask so the pixel loop is table lookups.
        edge = [min(x, size - 1 - x) for x in range(size)]
        inside = [
            [
                edge[x] >= radius or edge[y] >= radius
                or (radius - edge[x]) ** 2 + (radius - edge[y]) ** 2 <= radius ** 2
                for x in range(size)
            ]
            for y in range(size)
        ]
        rows = []
        for y in range(size):
            mask_y = inside[y]
            row = [table[x + y] if mask_y[x] else BG for x in range(size)]
            rows.append("{" + " ".join(row) + "}")
        image.put(" ".join(rows))
        canvas.create_image(0, 0, image=image, anchor="nw")
        canvas.create_text(
            size / 2, size / 2, text="π", font=self.k_pi,
            fill=AVATAR_INK, anchor="center",
        )
        canvas._gradient = image
        return canvas

    def _ensure_empty_state(self):
        if self.main_empty is not None:
            return
        main = self.main_content.master
        self.main_empty = tk.Frame(main, bg=PANEL, bd=0, highlightthickness=0)
        self.main_empty.grid(row=1, column=0, sticky="nsew")
        self.main_empty.grid_remove()
        tk.Label(
            self.main_empty, text="π", font=self.k_big_pi, fg=ACCENT, bg=PANEL
        ).place(relx=0.5, rely=0.36, anchor="center")
        tk.Label(
            self.main_empty, text="还没有工作区", font=self.k_h1, fg=TEXT, bg=PANEL
        ).place(relx=0.5, rely=0.47, anchor="center")
        tk.Label(
            self.main_empty,
            text="点击右上角「添加工作区」，或直接运行 pi 生成第一个会话。",
            font=self.k_small,
            fg=DIM,
            bg=PANEL,
        ).place(relx=0.5, rely=0.53, anchor="center")
        Button(
            self.main_empty, "＋ 添加工作区", self._add_workspace,
            width=136, height=38, radius=13, font=self.k_button,
            fill=(GRAD_A, GRAD_B), text_color=ACCENT_DARK,
        ).place(relx=0.5, rely=0.61, anchor="center")
        for label in getattr(main, "_corner_labels", ()):
            label.lift()

    def _outline_button(self, parent, text, command):
        width = max(96, self.k_small.measure(text) + 20)
        return Button(
            parent, text, command, width=width, height=36, radius=12,
            font=self.k_small, fill=SURFACE, hover=CARD_HOVER,
            text_color=MUTED, hover_text_color=TEXT,
        )

    # ------------------------------------------------------------------- data

    def _prime_cache(self) -> None:
        if self.workspaces:
            return
        sessions = core.load_cached_sessions()
        if not sessions:
            return
        workspaces, added = core.discover_workspaces(self.ui_state, sessions, self._exists)
        if added:
            self._save_state(now=True)
        self.sessions = sessions
        self.workspaces = workspaces
        self.by_key = {ws.key: ws for ws in workspaces}
        previous = self.selected_key
        if self.selected_key not in self.by_key:
            candidate = self.ui_state.get("lastSelected")
            if candidate not in self.by_key:
                candidate = self.workspaces[0].key if self.workspaces else None
            self.selected_key = candidate
        if self.selected_key and self.selected_key != previous:
            self.ui_state["lastSelected"] = self.selected_key
            self._save_state()
        self._cards_source = None
        self._render_all()
        self._reveal_pending = True
        self.after(0, self._reveal_selected)
        self._set_status(f"缓存 {len(self.workspaces)} 个工作区 · {len(self.sessions)} 个对话，正在刷新…")

    def _save_state(self, now: bool = False) -> None:
        self._state_dirty = True
        if now:
            self._flush_state()
        elif self._save_after is None:
            self._save_after = self.after(400, self._flush_state)

    def _flush_state(self) -> None:
        if self._save_after is not None:
            try:
                self.after_cancel(self._save_after)
            except Exception:
                pass
            self._save_after = None
        if not self._state_dirty:
            return
        self._state_dirty = False
        try:
            core.save_state(self.ui_state)
        except Exception:
            self._state_dirty = True

    def _workspace_signature(self, workspaces=None) -> tuple:
        source = self.workspaces if workspaces is None else workspaces
        return tuple(
            (ws.key, ws.path, ws.name, ws.custom_name, ws.pinned, ws.exists, ws.last_used, len(ws.sessions))
            for ws in source
        )

    def _scan(self, fresh: bool = False, silent: bool = False) -> None:
        """Rescan sessions; `silent` skips button/status flicker for background runs."""
        if self.scanning:
            self._scan_again = True
            return
        self._scan_again = False
        self._flush_state()
        self.scanning = True
        self._scan_silent = silent
        if not silent:
            self.refresh_btn.configure(state="disabled", text="扫描中")
            self.add_btn.configure(state="disabled")
            self._set_status("正在扫描会话…")
        paths = self._state_paths()
        git_paths = list(dict.fromkeys([ws.path for ws in self.workspaces] + paths))
        threading.Thread(
            target=self._scan_worker,
            args=(paths, git_paths, fresh),
            daemon=True,
        ).start()

    def _state_paths(self) -> list[str]:
        return [
            str(item.get("path") or "")
            for item in self.ui_state.get("workspaces", [])
            if isinstance(item, dict)
        ]

    def _maybe_rescan(self) -> None:
        if self._scan_again:
            self._scan_again = False
            self.after(50, self._scan)

    def _scan_worker(self, paths: list[str], git_paths: list[str] | None = None,
                     fresh: bool = False) -> None:
        try:
            sessions = core.scan_sessions()
            exists = core.existing_paths(paths + [s.cwd for s in sessions])
            # Post the list before process stats and git: the first paint must
            # not wait for a process walk or per-repo `git status` subprocesses.
            self.queue.put(
                {"kind": "scan", "sessions": sessions, "exists": exists}
            )
            stats, active = core.pi_runtime()
            self.queue.put({"kind": "stats", "data": stats, "active": active})
            if git_paths:
                # Watch-triggered rescans reuse recent git results (3 s TTL).
                self.queue.put({
                    "kind": "git",
                    "data": core.git_info_many(git_paths, 0.0 if fresh else 3.0),
                })
        except Exception as exc:  # keep the UI alive on bad session files
            self.queue.put({"kind": "error", "error": str(exc)})

    def _poll_queue(self) -> None:
        try:
            while True:
                try:
                    item = self.queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_queue_item(item)
                except Exception:
                    self.report_callback_exception(*sys.exc_info())
        finally:
            # Poll fast while a scan is in flight so its result is not stuck
            # behind the idle cadence; drop back to 250ms otherwise.
            try:
                self.after(40 if self.scanning else 250, self._poll_queue)
            except tk.TclError:
                pass

    def _handle_queue_item(self, item: dict) -> None:
        kind = item.get("kind")
        if kind == "scan":
            self._on_scan_done(item)
        elif kind == "stats":
            self._set_stats(item.get("data"))
            self._stats_running = False
            self._on_active_sessions(item.get("active"))
        elif kind == "content":
            self._on_content_hits(item)
        elif kind == "git":
            self._on_git_info(item.get("data") or {})
        elif kind == "watch":
            self._watch_busy = False
            sig = item.get("sig")
            if sig is not None:
                if self._watch_sig is not None and sig != self._watch_sig and not self.scanning:
                    # pi writes the live session file constantly; keep those
                    # rescans invisible instead of blinking the toolbar.
                    self._scan(silent=True)
                self._watch_sig = sig
        elif kind == "flash":
            self._flash(str(item.get("text") or ""))
        elif kind == "clean":
            result = item.get("result") or {}
            auto = bool(item.get("auto"))
            label = "归档" if result.get("mode") == "archive" else "清理"
            if result.get("done"):
                self._flash(f"已{'自动' if auto else ''}{label} {result['done']} 个旧会话")
            elif not auto:
                self._flash("没有需要清理的旧会话")
            self._scan(fresh=True)
        elif kind == "error_msg":
            messagebox.showerror(item.get("title") or "出错了", str(item.get("error")), parent=self)
        elif kind == "remote_url":
            self._show_remote_urls(item["urls"], item["hint"])
        elif kind == "error":
            self.scanning = False
            self._scan_silent = False
            self.refresh_btn.configure(state="normal", text="刷新")
            self.add_btn.configure(state="normal")
            self._set_status("扫描失败")
            messagebox.showerror("扫描失败", str(item.get("error")), parent=self)
            self._maybe_rescan()

    def _on_scan_done(self, item: dict) -> None:
        self.scanning = False
        silent = self._scan_silent
        self._scan_silent = False
        if not silent:
            self.refresh_btn.configure(state="normal", text="刷新")
            self.add_btn.configure(state="normal")
        sessions = item["sessions"]
        self._exists = item.get("exists") or {}
        workspaces, added = core.discover_workspaces(self.ui_state, sessions, self._exists)
        if added:
            self._save_state(now=True)
        changed = sessions != self.sessions or (
            self._workspace_signature(workspaces) != self._workspace_signature()
        )
        if changed:
            self.sessions = sessions
            self.workspaces = workspaces
            self.by_key = {ws.key: ws for ws in workspaces}
            if self.selected_key not in self.by_key:
                candidate = self.ui_state.get("lastSelected")
                if candidate not in self.by_key:
                    candidate = self.workspaces[0].key if self.workspaces else None
                if candidate != self.selected_key:
                    self._reveal_pending = True
                self.selected_key = candidate
                if self.selected_key:
                    self.ui_state["lastSelected"] = self.selected_key
                    self._save_state()
            self._render_all()
        if self._reveal_pending:
            self._reveal_selected()
        if "stats" in item:
            self._set_stats(item.get("stats"))
        rank.prewarm(self.sessions, self.aliases)
        if not silent:
            self._set_status(
                f"发现 {len(self.workspaces)} 个工作区 · {len(self.sessions)} 个对话"
            )
        self._maybe_auto_clean()
        self._maybe_rescan()

    def _stats_loop(self) -> None:
        if not self._stats_running and self.winfo_viewable():
            self._stats_running = True
            threading.Thread(target=self._stats_worker, daemon=True).start()
        self.after(30000, self._stats_loop)

    def _stats_worker(self) -> None:
        try:
            data, active = core.pi_runtime()
        except Exception:
            data, active = None, None
        self.queue.put({"kind": "stats", "data": data, "active": active})

    def _on_active_sessions(self, paths) -> None:
        active = set(paths or ())
        if active == self._active_sessions:
            return
        self._active_sessions = active
        self._cards_source = None
        self._render_sessions()

    def _set_stats(self, stats) -> None:
        if stats is None:
            self.status_right.configure(text="pi 运行中 —")
            live = False
        else:
            count, mb = stats
            self.status_right.configure(text=f"pi 运行中 {count} 个 · {mb:.0f} MB")
            live = count > 0
        self.status_dot.itemconfigure(
            self._status_dot, fill=TEAL if live else SPINE
        )

    def _set_status(self, text: str, color: str = DIM) -> None:
        self.status_left.configure(text=text, fg=color)

    def _flash(self, text: str) -> None:
        self._flash_id += 1
        token = self._flash_id
        self._set_status(text, ACCENT)
        self.after(
            3500,
            lambda: self._set_status(f"{len(self.workspaces)} 个工作区 · {len(self.sessions)} 个对话")
            if token == self._flash_id
            else None,
        )

    def _selected(self) -> core.Workspace | None:
        if not self.selected_key:
            return None
        return self.by_key.get(self.selected_key)

    def _select(self, key: str, render: bool = True) -> None:
        previous = self.selected_key
        if key == previous:
            if render:
                self._render_main()
            return
        self.selected_key = key
        self.ui_state["lastSelected"] = key
        self._save_state()
        self._clear_search()
        if render:
            self._apply_ws_selection()
            self._render_main()
        self._reveal_ws_row(key)

    def _rediscover(self) -> None:
        workspaces, added = core.discover_workspaces(self.ui_state, self.sessions, self._exists)
        if added:
            self._save_state(now=True)
        self.workspaces = workspaces
        self.by_key = {ws.key: ws for ws in workspaces}
        if self.selected_key not in self.by_key:
            self.selected_key = self.workspaces[0].key if self.workspaces else None
            self.ui_state["lastSelected"] = self.selected_key

    def _state_ws(self, key: str) -> dict | None:
        for ws in self.ui_state.get("workspaces", []):
            if core.norm_key(str(ws.get("path") or "")) == key:
                return ws
        return None

    # ----------------------------------------------------------------- render

    def _render_all(self) -> None:
        self._render_workspaces()
        self._render_main()

    # ------------------------------------------------------------------ menus

def main() -> None:
    if core.IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    try:
        app = PiWorkspaces()
        app.mainloop()
    except Exception:
        try:
            core.ensure_dirs()
            ERROR_LOG.write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
