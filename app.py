"""Pi Workspaces - a small dark launcher for pi sessions."""

from __future__ import annotations

import sys

# PIL pulls in numpy, whose OpenBLAS arenas commit ~750 MB. The launcher never uses
# numpy, and child pi processes inherit no changes because this only patches sys.modules.
sys.modules["numpy"] = None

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

import customtkinter as ctk

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

from rows import RowsMixin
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
    FONT,
    FONT_FALLBACKS,
    FONT_TITLE,
    TITLE_FALLBACKS,
    MUTED,
    PANEL,
    TEXT,
)

ICON = Path(__file__).resolve().parent / "assets" / "pi.ico"
ICON_PNG = Path(__file__).resolve().parent / "assets" / "pi.png"
ERROR_LOG = core.STATE_DIR / "error.log"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")


class PiWorkspaces(RowsMixin, ctk.CTk):
    def __init__(self) -> None:
        super().__init__(fg_color=BG)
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
        self._ws_rows: dict[str, dict] = {}
        self._ws_order: list[str] = []
        self._ws_empty: tk.Label | None = None
        self._empty_label: tk.Label | None = None
        self._search_after: str | None = None
        self._state_dirty = False
        self._save_after: str | None = None
        self._scan_again = False

        self._fonts()
        self._build()
        self._ctx_menu = tk.Menu(
            self, tearoff=0, bg=PANEL, fg=TEXT,
            activebackground=ACCENT, activeforeground=ACCENT_DARK,
            bd=0, font=(self.font_family, 10),
        )
        self._render_all()
        self.bind("<Control-f>", self._focus_search)
        self.bind("<Control-r>", lambda _e: self._scan())
        self.bind("<F5>", lambda _e: self._scan())
        self.bind("<Control-n>", lambda _e: self._new_chat_selected())
        self.bind("<Escape>", self._escape)
        self.after(20, self._prime_cache)
        self.after(50, self._set_dark_titlebar)
        self.after(80, self._scan)
        self.after(120, self._poll_queue)
        self.after(1500, self._stats_loop)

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

        self.f_title = ctk.CTkFont(self.font_title, 24, "bold")
        self.f_h1 = ctk.CTkFont(self.font_family, 20, "bold")
        self.f_h2 = ctk.CTkFont(self.font_family, 14, "bold")
        self.f_body = ctk.CTkFont(self.font_family, 12)
        self.f_small = ctk.CTkFont(self.font_family, 11)
        self.f_tiny = ctk.CTkFont(self.font_family, 10)
        self.f_button = ctk.CTkFont(self.font_family, 12, "bold")
        self.f_pi = ctk.CTkFont(self.font_title, 22, "bold")
        self.f_big_pi = ctk.CTkFont(self.font_title, 64, "bold")

        # Plain Tk fonts: shared by every row, and measurable for pixel ellipsis.
        self.k_name = tkfont.Font(family=self.font_family, size=12, weight="bold")
        self.k_count = tkfont.Font(family=self.font_family, size=9)
        self.k_path = tkfont.Font(family=self.font_family, size=9)
        self.k_title = tkfont.Font(family=self.font_family, size=12, weight="bold")
        self.k_sub = tkfont.Font(family=self.font_family, size=9)
        self.k_badge = tkfont.Font(family=self.font_title, size=14, weight="bold")
        self.k_open = tkfont.Font(family=self.font_family, size=10, weight="bold")
        self.k_body = tkfont.Font(family=self.font_family, size=11)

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
                value = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        badge = ctk.CTkFrame(header, width=46, height=46, fg_color=ACCENT, corner_radius=15)
        badge.grid(row=0, column=0, rowspan=2, padx=(0, 13))
        badge.grid_propagate(False)
        ctk.CTkLabel(badge, text="π", font=self.f_pi, text_color=ACCENT_DARK).place(
            relx=0.5, rely=0.5, anchor="center"
        )

        ctk.CTkLabel(header, text=core.APP_NAME, font=self.f_title, text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="w"
        )
        ctk.CTkLabel(
            header,
            text="工作区与对话启动器 · 记录你打开过的项目",
            font=self.f_small,
            text_color=DIM,
            anchor="w",
        ).grid(row=1, column=1, sticky="w", pady=(1, 0))

        controls = ctk.CTkFrame(header, fg_color="transparent")
        controls.grid(row=0, column=2, rowspan=2, sticky="e")
        self.mode_var = tk.StringVar(value="标签页" if self.ui_state.get("openMode") != "window" else "新窗口")
        self.mode = ctk.CTkSegmentedButton(
            controls,
            values=["标签页", "新窗口"],
            variable=self.mode_var,
            command=self._on_mode,
            font=self.f_small,
            height=32,
            width=148,
            corner_radius=9,
            fg_color=PANEL,
            selected_color=CARD_HOVER,
            selected_hover_color=CARD_HOVER,
            unselected_color=PANEL,
            unselected_hover_color=CARD,
            text_color=TEXT,
        )
        self.mode.pack(side="left", padx=(0, 8))
        self.refresh_btn = ctk.CTkButton(
            controls,
            text="刷新",
            width=66,
            height=32,
            corner_radius=9,
            font=self.f_small,
            fg_color=PANEL,
            hover_color=CARD_HOVER,
            text_color=MUTED,
            border_width=1,
            border_color=BORDER,
            command=self._scan,
        )
        self.refresh_btn.pack(side="left", padx=(0, 8))
        self.add_btn = ctk.CTkButton(
            controls,
            text="＋ 添加工作区",
            width=122,
            height=32,
            corner_radius=9,
            font=self.f_button,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color=ACCENT_DARK,
            command=self._add_workspace,
        )
        self.add_btn.pack(side="left")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=18, pady=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        sidebar = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=18, width=330)
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(1, weight=1)
        sidebar.grid_columnconfigure(0, weight=1)

        side_head = ctk.CTkFrame(sidebar, fg_color="transparent")
        side_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(15, 7))
        side_head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(side_head, text="工作区", font=self.f_h2, text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        self.ws_count = ctk.CTkLabel(
            side_head, text="0", font=self.f_tiny, text_color=CHIP_TEXT, anchor="center",
            fg_color=CHIP, corner_radius=8, width=30, height=19,
        )
        self.ws_count.grid(row=0, column=1, sticky="e")

        self.ws_scroll = ctk.CTkScrollableFrame(
            sidebar,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=CARD,
            scrollbar_button_hover_color=BORDER,
        )
        self.ws_scroll.grid(row=1, column=0, sticky="nsew", padx=9, pady=(0, 4))
        ctk.CTkLabel(
            sidebar,
            text="自动记录 pi 会话所在的工作区",
            font=self.f_tiny,
            text_color=DIM,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", padx=20, pady=(0, 13))

        main = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=18)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)

        self.main_content = ctk.CTkFrame(main, fg_color="transparent")
        self.main_content.grid(row=0, column=0, sticky="nsew")
        self.main_content.grid_columnconfigure(0, weight=1)
        self.main_content.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self.main_content, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 0))
        head.grid_columnconfigure(0, weight=1)
        self.main_title = ctk.CTkLabel(head, text="", font=self.f_h1, text_color=TEXT, anchor="w")
        self.main_title.grid(row=0, column=0, sticky="w")
        self.main_path = ctk.CTkLabel(head, text="", font=self.f_small, text_color=DIM, anchor="w")
        self.main_path.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.main_meta = ctk.CTkLabel(head, text="", font=self.f_small, text_color=MUTED, anchor="w")
        self.main_meta.grid(row=2, column=0, sticky="w", pady=(5, 0))

        actions = ctk.CTkFrame(self.main_content, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=(13, 0))
        self.btn_new = ctk.CTkButton(
            actions,
            text="＋ 新建对话",
            width=108,
            height=34,
            corner_radius=9,
            font=self.f_button,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color=ACCENT_DARK,
            command=self._new_chat_selected,
        )
        self.btn_new.pack(side="left")
        self.btn_resume = self._outline_button(actions, "继续最近", self._resume_selected)
        self.btn_resume.pack(side="left", padx=(8, 0))
        self.btn_folder = self._outline_button(actions, "打开目录", self._open_folder)
        self.btn_folder.pack(side="left", padx=(8, 0))
        self.btn_shortcut = self._outline_button(actions, "桌面快捷方式", self._shortcut_selected)
        self.btn_shortcut.pack(side="left", padx=(8, 0))

        self.search = ctk.CTkEntry(
            self.main_content,
            placeholder_text="搜索对话（标题、模型）",
            height=34,
            corner_radius=9,
            fg_color=CARD,
            border_color=BORDER,
            border_width=1,
            text_color=TEXT,
            placeholder_text_color=DIM,
            font=self.f_body,
        )
        self.search.grid(row=2, column=0, sticky="ew", padx=22, pady=(13, 0))
        self.search.bind("<KeyRelease>", self._schedule_filter)
        self.search.bind("<Escape>", self._escape)

        self.session_scroll = ctk.CTkScrollableFrame(
            self.main_content,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=CARD,
            scrollbar_button_hover_color=BORDER,
        )
        self.session_scroll.grid(row=3, column=0, sticky="nsew", padx=14, pady=(10, 14))

        self.main_empty = ctk.CTkFrame(main, fg_color="transparent")
        self.main_empty.grid(row=0, column=0, sticky="nsew")
        self.main_empty.grid_remove()
        ctk.CTkLabel(self.main_empty, text="π", font=self.f_big_pi, text_color=ACCENT).place(
            relx=0.5, rely=0.36, anchor="center"
        )
        ctk.CTkLabel(
            self.main_empty, text="还没有工作区", font=self.f_h1, text_color=TEXT
        ).place(relx=0.5, rely=0.47, anchor="center")
        ctk.CTkLabel(
            self.main_empty,
            text="点击右上角「添加工作区」，或直接运行 pi 生成第一个会话。",
            font=self.f_body,
            text_color=DIM,
        ).place(relx=0.5, rely=0.53, anchor="center")
        ctk.CTkButton(
            self.main_empty,
            text="＋ 添加工作区",
            width=130,
            height=36,
            corner_radius=10,
            font=self.f_button,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color=ACCENT_DARK,
            command=self._add_workspace,
        ).place(relx=0.5, rely=0.61, anchor="center")

        status = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        status.grid(row=2, column=0, sticky="ew", padx=26, pady=(7, 10))
        status.grid_columnconfigure(0, weight=1)
        self.status_left = ctk.CTkLabel(
            status, text="正在准备…", font=self.f_tiny, text_color=DIM, anchor="w"
        )
        self.status_left.grid(row=0, column=0, sticky="w")
        self.status_right = ctk.CTkLabel(
            status, text="", font=self.f_tiny, text_color=DIM, anchor="e"
        )
        self.status_right.grid(row=0, column=1, sticky="e")

    def _outline_button(self, parent, text, command):
        return ctk.CTkButton(
            parent,
            text=text,
            width=94,
            height=34,
            corner_radius=9,
            font=self.f_small,
            fg_color="transparent",
            hover_color=CARD_HOVER,
            text_color=MUTED,
            border_width=1,
            border_color=BORDER,
            command=command,
        )

    # ------------------------------------------------------------------- data

    def _prime_cache(self) -> None:
        if self.workspaces:
            return
        sessions = core.load_cached_sessions()
        if not sessions:
            return
        workspaces, added = core.discover_workspaces(self.ui_state, sessions)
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

    def _scan(self) -> None:
        if self.scanning:
            self._scan_again = True
            return
        self._scan_again = False
        self._flush_state()
        self.scanning = True
        self.refresh_btn.configure(state="disabled", text="扫描中")
        self.add_btn.configure(state="disabled")
        self._set_status("正在扫描会话…")
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _maybe_rescan(self) -> None:
        if self._scan_again:
            self._scan_again = False
            self.after(50, self._scan)

    def _scan_worker(self) -> None:
        try:
            sessions = core.scan_sessions()
            stats = core.pi_process_stats()
            self.queue.put({"kind": "scan", "sessions": sessions, "stats": stats})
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
            try:
                self.after(250, self._poll_queue)
            except tk.TclError:
                pass

    def _handle_queue_item(self, item: dict) -> None:
        kind = item.get("kind")
        if kind == "scan":
            self._on_scan_done(item)
        elif kind == "stats":
            self._set_stats(item.get("data"))
            self._stats_running = False
        elif kind == "error":
            self.scanning = False
            self.refresh_btn.configure(state="normal", text="刷新")
            self.add_btn.configure(state="normal")
            self._set_status("扫描失败")
            messagebox.showerror("扫描失败", str(item.get("error")), parent=self)
            self._maybe_rescan()
        self.after(250, self._poll_queue)

    def _on_scan_done(self, item: dict) -> None:
        self.scanning = False
        self.refresh_btn.configure(state="normal", text="刷新")
        self.add_btn.configure(state="normal")
        sessions = item["sessions"]
        workspaces, added = core.discover_workspaces(self.ui_state, sessions)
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
                self.selected_key = candidate
                if self.selected_key:
                    self.ui_state["lastSelected"] = self.selected_key
                    self._save_state()
            self._render_all()
        self._set_stats(item.get("stats"))
        self._set_status(f"发现 {len(self.workspaces)} 个工作区 · {len(self.sessions)} 个对话")
        self._maybe_rescan()

    def _stats_loop(self) -> None:
        if not self._stats_running and self.winfo_viewable():
            self._stats_running = True
            threading.Thread(target=self._stats_worker, daemon=True).start()
        self.after(30000, self._stats_loop)

    def _stats_worker(self) -> None:
        try:
            data = core.pi_process_stats()
        except Exception:
            data = None
        self.queue.put({"kind": "stats", "data": data})

    def _set_stats(self, stats) -> None:
        if stats is None:
            self.status_right.configure(text="pi 运行中 —")
        else:
            count, mb = stats
            self.status_right.configure(text=f"pi 运行中 {count} 个 · {mb:.0f} MB")

    def _set_status(self, text: str, color: str = DIM) -> None:
        self.status_left.configure(text=text, text_color=color)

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

    def _rediscover(self) -> None:
        workspaces, added = core.discover_workspaces(self.ui_state, self.sessions)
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

    def _workspace_menu(self, event, key: str) -> None:
        self._select(key)
        ws = self.by_key.get(key)
        if not ws:
            return
        menu = self._ctx_menu
        menu.delete(0, "end")
        menu.add_command(label="新建对话", command=lambda: self._new_chat(key))
        menu.add_command(label="新建命名对话…", command=lambda: self._new_named_chat(key))
        menu.add_command(
            label="继续最近",
            command=lambda: self._open_session(ws.sessions[0]) if ws.sessions else None,
            state="normal" if ws.sessions else "disabled",
        )
        menu.add_separator()
        menu.add_command(label="打开目录", command=self._open_folder, state="normal" if ws.exists else "disabled")
        menu.add_command(label="重命名", command=self._rename_selected)
        menu.add_command(
            label="取消置顶" if ws.pinned else "置顶",
            command=self._toggle_pin,
        )
        menu.add_command(
            label="创建桌面快捷方式",
            command=self._shortcut_selected,
            state="normal" if ws.exists else "disabled",
        )
        menu.add_separator()
        menu.add_command(label="移除工作区", command=self._remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _session_menu(self, event, session: core.Session) -> None:
        menu = self._ctx_menu
        menu.delete(0, "end")
        menu.add_command(label="打开", command=lambda: self._open_session(session))
        menu.add_command(label="在资源管理器中显示", command=lambda: self._reveal_session(session))
        menu.add_command(label="复制会话路径", command=lambda: self._copy_session_path(session))
        menu.add_command(label="复制会话 ID", command=lambda: self._copy_session_id(session))
        menu.add_separator()
        menu.add_command(label="删除会话（回收站）", command=lambda: self._delete_session(session))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # ---------------------------------------------------------------- actions

    def _on_mode(self, value: str) -> None:
        self.ui_state["openMode"] = "tab" if value == "标签页" else "window"
        self._save_state()

    def _choose_directory(self, initial: str) -> str | None:
        handled, path = core.pick_directory(initial, "选择工作区文件夹")
        if handled:
            return path
        return filedialog.askdirectory(
            parent=self, title="选择工作区文件夹", initialdir=initial
        ) or None

    def _add_workspace(self) -> None:
        ws = self._selected()
        initial = ws.path if ws else str(Path.home())
        path = self._choose_directory(initial)
        if not path:
            return
        path = os.path.abspath(path)
        key = core.norm_key(path)
        if key in self.by_key:
            self._select(key)
            return
        self.ui_state["workspaces"].append(
            {
                "path": path,
                "name": "",
                "pinned": False,
                "lastOpened": time.time(),
                "added": time.time(),
            }
        )
        self.ui_state["hidden"] = [
            p for p in self.ui_state.get("hidden", []) if core.norm_key(p) != key
        ]
        self.ui_state["lastSelected"] = key
        self._save_state(now=True)
        self.selected_key = key
        self._scan()

    def _remove_selected(self) -> None:
        ws = self._selected()
        if not ws:
            return
        if not messagebox.askyesno(
            "移除工作区",
            f"从列表移除「{ws.name}」？\n会话文件不会删除。",
            parent=self,
        ):
            return
        self.ui_state["workspaces"] = [
            item
            for item in self.ui_state.get("workspaces", [])
            if core.norm_key(str(item.get("path") or "")) != ws.key
        ]
        hidden = {core.norm_key(p) for p in self.ui_state.get("hidden", [])}
        hidden.add(ws.key)
        self.ui_state["hidden"] = sorted(hidden)
        if self.selected_key == ws.key:
            self.selected_key = None
            self.ui_state["lastSelected"] = None
        self._save_state(now=True)
        self._scan()

    def _rename_selected(self) -> None:
        ws = self._selected()
        if not ws:
            return
        dialog = ctk.CTkInputDialog(
            text="输入工作区显示名称：", title="重命名工作区", font=self.f_body
        )
        name = dialog.get_input()
        if name is None:
            return
        item = self._state_ws(ws.key)
        if item is None:
            return
        item["name"] = name.strip()
        self._save_state(now=True)
        self._rediscover()
        self._render_all()

    def _toggle_pin(self) -> None:
        ws = self._selected()
        if not ws:
            return
        item = self._state_ws(ws.key)
        if item is None:
            return
        item["pinned"] = not bool(item.get("pinned"))
        self._save_state(now=True)
        self._rediscover()
        self._render_all()

    def _open_folder(self) -> None:
        ws = self._selected()
        if not ws:
            return
        if not ws.exists:
            messagebox.showerror("路径不存在", ws.path, parent=self)
            return
        try:
            core.open_path(ws.path)
        except Exception as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=self)

    def _shortcut_selected(self) -> None:
        ws = self._selected()
        if not ws:
            return
        try:
            path = core.create_workspace_shortcut(ws, str(ICON) if ICON.exists() else None)
            self._flash(f"已创建快捷方式：{path.name}")
        except Exception as exc:
            messagebox.showerror("创建快捷方式失败", str(exc), parent=self)

    def _new_chat_selected(self) -> None:
        ws = self._selected()
        if ws:
            self._new_chat(ws.key)

    def _new_chat(self, key: str, name: str | None = None) -> None:
        ws = self.by_key.get(key)
        if not ws:
            return
        self._launch(ws, None, name)

    def _resume_selected(self) -> None:
        ws = self._selected()
        if ws and ws.sessions:
            self._open_session(ws.sessions[0])

    def _open_session(self, session: core.Session) -> None:
        ws = self.by_key.get(session.key)
        if not ws:
            self._select(session.key)
            ws = self.by_key.get(session.key)
        if ws:
            self._launch(ws, session)

    def _launch(self, ws: core.Workspace, session: core.Session | None, name: str | None = None) -> None:
        if not ws.exists:
            messagebox.showerror("路径不存在", ws.path, parent=self)
            return
        try:
            core.launch(
                ws.path,
                session.path if session else None,
                self.ui_state.get("openMode", "tab"),
                name,
            )
        except Exception as exc:
            messagebox.showerror("无法打开对话", str(exc), parent=self)
            return
        now = time.time()
        item = self._state_ws(ws.key)
        if item is not None:
            item["lastOpened"] = now
        ws.last_opened = now
        self._save_state()
        self._render_main()
        self._flash(f"已打开「{ws.name}」")

    def _new_named_chat(self, key: str) -> None:
        ws = self.by_key.get(key)
        if not ws:
            return
        dialog = ctk.CTkInputDialog(text="会话名称：", title="新建命名对话", font=self.f_body)
        name = dialog.get_input()
        if name and name.strip():
            self._new_chat(key, name.strip())

    def _delete_session(self, session: core.Session) -> None:
        title = session.title if len(session.title) <= 40 else session.title[:39] + "…"
        if not messagebox.askyesno(
            "删除会话",
            f"将「{title}」移到回收站？\n如果它正在另一个 pi 窗口运行，请先关闭。",
            parent=self,
        ):
            return
        try:
            core.recycle_file(Path(session.path))
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        self.sessions = [s for s in self.sessions if s.path != session.path]
        ws = self.by_key.get(session.key)
        if ws:
            ws.sessions = [s for s in ws.sessions if s.path != session.path]
        self._render_main()
        self._render_workspaces()
        self._flash("会话已移到回收站")

    def _copy_session_id(self, session: core.Session) -> None:
        self.clipboard_clear()
        self.clipboard_append(session.id or session.path)
        self._flash("已复制会话 ID")

    def _reveal_session(self, session: core.Session) -> None:
        try:
            core.reveal_file(session.path)
        except Exception as exc:
            messagebox.showerror("无法打开文件管理器", str(exc), parent=self)

    def _copy_session_path(self, session: core.Session) -> None:
        self.clipboard_clear()
        self.clipboard_append(session.path)
        self._flash("已复制会话路径")

    def _on_close(self) -> None:
        try:
            self.ui_state["geometry"] = self.geometry()
            if self.selected_key:
                self.ui_state["lastSelected"] = self.selected_key
            self._state_dirty = True
            self._flush_state()
        except Exception:
            pass
        self.destroy()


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
