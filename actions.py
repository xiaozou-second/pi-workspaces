"""Actions, menus, views and dialogs mixed into the launcher window."""

from __future__ import annotations

import os
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import core
import rank
from rows import _cfg
from theme import (
    ACCENT,
    ACCENT2,
    ACCENT_DARK,
    AMBER,
    BG,
    BORDER,
    CARD_HOVER,
    DIM,
    GRAD_A,
    GRAD_B,
    MUTED,
    PANEL,
    ROSE,
    SURFACE,
    TEAL,
    TEXT,
)
from widgets import ask_text

_SCOPES = (("本工作区", "ws"), ("全部工作区", "all"), ("收藏", "fav"))
ICON = Path(__file__).resolve().parent / "assets" / "pi.ico"
ERROR_LOG = core.STATE_DIR / "error.log"


class ActionsMixin:
    def _context_menu(self) -> tk.Menu:
        if self._ctx_menu is None:
            self._ctx_menu = tk.Menu(
                self, tearoff=0, bg=PANEL, fg=TEXT,
                activebackground=ACCENT, activeforeground=ACCENT_DARK,
                bd=0, font=(self.font_family, 10),
            )
        return self._ctx_menu

    def _workspace_menu(self, event, key: str) -> None:
        self._select(key)
        ws = self.by_key.get(key)
        if not ws:
            return
        menu = self._context_menu()
        menu.delete(0, "end")
        menu.add_command(
            label="Git 管理…", command=self._open_git,
            state="normal" if ws.exists else "disabled",
        )
        menu.add_command(
            label="在编辑器中打开", command=self._open_editor,
            state="normal" if ws.exists and core.editor_path() else "disabled",
        )
        menu.add_command(
            label="在终端中打开", command=self._open_terminal,
            state="normal" if ws.exists else "disabled",
        )
        menu.add_separator()
        menu.add_command(label="新建对话", command=lambda: self._new_chat(key))
        menu.add_command(label="新建命名对话…", command=lambda: self._new_named_chat(key))
        menu.add_command(
            label="继续最近",
            command=lambda: self._open_session(ws.sessions[0]) if ws.sessions else None,
            state="normal" if ws.sessions else "disabled",
        )
        menu.add_separator()
        menu.add_command(label="打开目录", command=self._open_folder, state="normal" if ws.exists else "disabled")
        menu.add_command(label="复制工作区路径", command=self._copy_workspace_path)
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
        menu = self._context_menu()
        menu.delete(0, "end")
        menu.add_command(label="打开", command=lambda: self._open_session(session))
        menu.add_command(label="在资源管理器中显示", command=lambda: self._reveal_session(session))
        menu.add_command(label="复制会话路径", command=lambda: self._copy_session_path(session))
        menu.add_command(label="复制会话 ID", command=lambda: self._copy_session_id(session))
        menu.add_command(label="导出为 Markdown…", command=lambda: self._export_session(session))
        menu.add_command(
            label="复制为 Markdown", command=lambda: self._copy_session_markdown(session)
        )
        menu.add_separator()
        menu.add_command(
            label="取消收藏" if self._is_favorite(session) else "收藏对话",
            command=lambda: self._toggle_favorite(session),
        )
        menu.add_command(label="重命名…", command=lambda: self._rename_session(session))
        menu.add_command(label="删除会话（回收站）", command=lambda: self._delete_session(session))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # ---------------------------------------------------------------- actions

    def _on_mode(self, value: str) -> None:
        if self.mode_var.get() != value:
            self.mode.set(value)
        self.ui_state["openMode"] = "tab" if value == "标签页" else "window"
        self._save_state()

    def _hint_text(self) -> str:
        if self.ui_state.get("autoDiscover", True):
            return "F5 刷新 · Ctrl+F 搜索 · Ctrl+P 命令 · Space 预览"
        return "自动发现已关闭 · 可在「设置」中开启"

    # --------------------------------------------------------------- scopes

    def _scope_label(self, mode: str) -> str:
        return next((label for label, value in _SCOPES if value == mode), _SCOPES[0][0])

    def _scope_mode_of(self, label: str) -> str:
        return next((mode for text, mode in _SCOPES if text == label), "ws")

    def _range_label(self) -> str:
        return {0: "全部时间", 7: "近 7 天", 30: "近 30 天"}.get(self.range_days, "全部时间")

    def _cycle_range(self) -> None:
        order = (0, 7, 30)
        self.range_days = order[(order.index(self.range_days) + 1) % len(order)]
        self.ui_state["searchRange"] = self.range_days
        self._save_state()
        self.range_btn.configure(text=self._range_label())
        self._clear_content_hits()
        self._cards_source = None
        self._render_sessions()

    def _on_scope(self, value: str) -> None:
        if self.scope_var.get() != value:
            self.scope.set(value)
        self.scope_mode = self._scope_mode_of(value)
        self.search_all = self.scope_mode != "ws"
        self.ui_state["searchScope"] = self.scope_mode
        self.ui_state["searchAll"] = self.scope_mode == "all"
        self._save_state()
        self._clear_content_hits()
        self._cards_source = None
        self._render_sessions()

    # ------------------------------------------------------ content search

    def _clear_content_hits(self) -> None:
        if self._content_query or self._content_hits or self._content_scores:
            self._content_query = ""
            self._content_hits = {}
            self._content_scores = {}
            self._content_token += 1
            self._content_version += 1

    def _request_content_search(self, query: str, ws) -> None:
        if query == self._content_query:
            return
        self._content_query = query
        self._content_token += 1
        self._content_hits = {}
        self._content_scores = {}
        self._content_version += 1
        if len(query) < 2:
            return
        if self.scope_mode == "all":
            source = self.sessions
        elif self.scope_mode == "fav":
            source = [s for s in self.sessions if self._is_favorite(s)]
        else:
            source = ws.sessions if ws is not None else []
        if not source:
            return
        token = self._content_token
        extras = self.aliases
        ranked_source = list(source)

        def worker() -> None:
            try:
                rows = rank.search(query, ranked_source, limit=120, extras=extras)
            except Exception:
                rows = []
            hits = {path: snippet for path, _score, snippet in rows}
            scores = {path: score for path, score, _snippet in rows}
            self.queue.put({"kind": "content", "token": token, "hits": hits, "scores": scores})

        threading.Thread(target=worker, daemon=True).start()

    def _on_content_hits(self, item: dict) -> None:
        if item.get("token") != self._content_token:
            return
        self._content_hits = item.get("hits") or {}
        self._content_scores = item.get("scores") or {}
        self._content_version += 1
        if not self._content_hits:
            return
        self._cards_source = None
        self._render_sessions()

    # -------------------------------------------------- session metadata

    def _is_favorite(self, session: core.Session) -> bool:
        return session.path in self.favorites

    def _session_title(self, session: core.Session) -> str:
        return self.aliases.get(session.path) or session.title

    def _haystack(self, session: core.Session) -> str:
        alias = self.aliases.get(session.path)
        return session.blob if not alias else f"{session.blob}\n{alias.lower()}"

    def _toggle_favorite(self, session: core.Session) -> None:
        if session.path in self.favorites:
            self.favorites.discard(session.path)
            message = "已取消收藏"
        else:
            self.favorites.add(session.path)
            message = "已收藏对话"
        self.ui_state["favorites"] = sorted(self.favorites)
        self._save_state()
        self._cards_source = None
        self._render_sessions()
        self._flash(message)

    def _rename_session(self, session: core.Session) -> None:
        name = ask_text(
            self, "重命名对话", "显示名称（留空恢复默认标题）：", self.k_body,
            initial=self.aliases.get(session.path, ""),
        )
        if name is None:
            return
        if name.strip():
            self.aliases[session.path] = name.strip()
        else:
            self.aliases.pop(session.path, None)
        self.ui_state["aliases"] = dict(self.aliases)
        self._save_state()
        self._cards_source = None
        self._render_sessions()
        self._flash("已重命名对话")

    def _open_terminal(self) -> None:
        ws = self._selected()
        if ws is None:
            return
        if not ws.exists:
            messagebox.showerror("路径不存在", ws.path, parent=self)
            return
        try:
            core.open_shell(ws.path)
        except Exception as exc:
            messagebox.showerror("无法打开终端", str(exc), parent=self)
            return
        self._flash("已打开终端")

    def _move_selection(self, delta: int) -> None:
        if not self.workspaces:
            return
        keys = [ws.key for ws in self.workspaces]
        try:
            index = keys.index(self.selected_key)
        except ValueError:
            index = -1 if delta > 0 else len(keys)
        index = max(0, min(index + delta, len(keys) - 1))
        self._select(keys[index])
        self._reveal_ws_row(keys[index])

    def _reveal_ws_row(self, key: str) -> None:
        """Scroll a row into view without flushing the whole idle queue.

        `update_idletasks()` made every click wait for pending text eliding and
        layout (~16 ms with a full card list). The sidebar geometry is already
        settled by the time a selection happens, so the scroll can run on idle.
        """
        if self._ws_rows.get(key) is None:
            return
        if self._reveal_after is not None:
            try:
                self.after_cancel(self._reveal_after)
            except Exception:
                pass
        self._reveal_after = self.after_idle(lambda: self._scroll_ws_into_view(key))

    def _scroll_ws_into_view(self, key: str) -> None:
        self._reveal_after = None
        entry = self._ws_rows.get(key)
        if entry is None:
            return
        try:
            frame = entry["frame"]
            if frame.winfo_width() <= 1:
                # Packing happened a moment ago; try once geometry has settled.
                self._reveal_after = self.after(8, lambda: self._scroll_ws_into_view(key))
                return
            canvas = self.ws_scroll._parent_canvas
            content = max(1, self.ws_scroll.winfo_height())
            view = canvas.winfo_height()
            if view <= 40 or content <= view:
                return
            top = canvas.canvasy(0)
            row_y = frame.winfo_y()
            row_bottom = row_y + frame.winfo_height()
            margin = 8
            if row_y < top:
                canvas.yview_moveto(max(0.0, (row_y - margin) / content))
            elif row_bottom > top + view:
                canvas.yview_moveto(max(0.0, (row_bottom - view + margin) / content))
        except Exception:
            pass

    def _reveal_selected(self) -> None:
        self._reveal_pending = False
        if self.selected_key:
            self._reveal_ws_row(self.selected_key)

    def _first_result(self) -> core.Session | None:
        for card in self._visible_cards:
            if card.session is not None:
                return card.session
        return None

    def _on_return(self, _event=None) -> None:
        if self.search.get().strip():
            session = self._first_result()
            if session is not None:
                self._open_session(session)
            return
        self._new_chat_selected()

    def _fill_settings_menu(self) -> tk.Menu:
        if self._settings_menu is None:
            self._settings_menu = tk.Menu(
                self, tearoff=0, bg=PANEL, fg=TEXT,
                activebackground=ACCENT, activeforeground=ACCENT_DARK,
                bd=0, font=(self.font_family, 10), selectcolor=ACCENT,
            )
        menu = self._settings_menu
        menu.delete(0, "end")
        self._auto_var.set(bool(self.ui_state.get("autoDiscover", True)))
        menu.add_checkbutton(
            label="自动发现工作区", variable=self._auto_var, command=self._on_autodiscover
        )
        menu.add_separator()
        clean = self.ui_state.get("autoClean") or {}
        days = int(clean.get("days") or 30)
        mode_label = "归档" if clean.get("mode") != "trash" else "回收站"
        menu.add_command(
            label=f"清理老会话…（{days} 天 · {mode_label}）", command=self._open_cleanup
        )
        menu.add_command(label="已归档会话…", command=self._open_archives)
        menu.add_separator()
        menu.add_checkbutton(
            label="开机自启动", variable=self._autostart_var,
            command=self._on_autostart,
        )
        menu.add_separator()
        menu.add_command(label="打开状态目录", command=self._open_state_dir)
        menu.add_command(label="查看错误日志", command=self._show_error_log)
        menu.add_separator()
        if self._remote is None:
            menu.add_command(label="开启手机远控（局域网）", command=self._toggle_remote)
            menu.add_command(label="开启手机远控（公网隧道）", command=lambda: self._toggle_remote(True))
        else:
            menu.add_command(label="关闭手机远控", command=self._toggle_remote)
        menu.add_separator()
        menu.add_command(
            label=f"关于 {core.APP_NAME} {core.APP_VERSION}", command=self._about
        )
        return menu

    def _open_settings(self) -> None:
        menu = self._fill_settings_menu()
        try:
            x = self.settings_btn.winfo_rootx()
            y = self.settings_btn.winfo_rooty() + self.settings_btn.winfo_height() + 2
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _on_autodiscover(self) -> None:
        enabled = bool(self._auto_var.get())
        self.ui_state["autoDiscover"] = enabled
        self._save_state(now=True)
        self.side_hint.configure(text=self._hint_text())
        if enabled:
            self._scan()
        else:
            self._rediscover()
            self._render_all()
        self._flash("已开启自动发现" if enabled else "已关闭自动发现")

    def _toggle_remote(self, tunnel: bool = False) -> None:
        if self._remote is not None:
            srv, tun = self._remote, self._tunnel
            self._remote = None
            self._tunnel = None
            threading.Thread(target=lambda: (tun and tun.stop(), srv.stop()), daemon=True).start()
            self._flash("已关闭手机远控")
            return
        try:
            import remote as remote_mod

            cfg = remote_mod.load_config()
            port = int(cfg.get("port") or remote_mod.DEFAULT_PORT)
            srv = remote_mod.RemoteServer("0.0.0.0", port)
            srv.start()
        except Exception as exc:
            messagebox.showerror("无法启动手机远控", str(exc), parent=self)
            return
        self._remote = srv
        if not tunnel:
            self._show_remote_urls(srv.urls(), "同一 Wi-Fi 或 Tailscale 下用手机浏览器打开：")
            return
        try:
            import remote as remote_mod

            tun = remote_mod.Tunnel(
                srv.port,
                on_url=lambda url: self.queue.put(
                    {"kind": "remote_url", "urls": [f"{url}/?token={srv.token}"], "hint": "公网隧道已就绪，手机浏览器打开："}
                ),
            )
        except Exception as exc:
            self._show_remote_urls(srv.urls(), f"隧道启动失败：{exc}\n局域网地址：")
            return
        if not tun.start():
            self._show_remote_urls(
                srv.urls(),
                "未找到 cloudflared，无法建立公网隧道。\n安装后再试，或使用局域网地址：",
            )
            return
        self._tunnel = tun
        self._flash("正在建立公网隧道…")

    def _show_remote_urls(self, urls: list[str], hint: str) -> None:
        if not urls:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(urls[0])
        except tk.TclError:
            pass
        messagebox.showinfo(
            "手机远控",
            f"{hint}\n\n" + "\n".join(urls) + "\n\n链接已复制到剪贴板。",
            parent=self,
        )

    def _watch_tick(self) -> None:
        if not self._watch_busy and not self.scanning:
            self._watch_busy = True

            def worker() -> None:
                try:
                    sig = core.sessions_signature()
                except Exception:
                    sig = None
                self.queue.put({"kind": "watch", "sig": sig})

            threading.Thread(target=worker, daemon=True).start()
        self.after(4000, self._watch_tick)

    def _on_git_info(self, data: dict) -> None:
        if data == self.git_info:
            return
        self.git_info = data
        self._render_workspaces()
        ws = self._selected()
        if ws is not None:
            self._update_git_header(ws)

    def _update_git_header(self, ws: core.Workspace) -> None:
        info = self.git_info.get(ws.key)
        if info is None or not info.is_repo:
            _cfg(self.main_git, text="")
            return
        bits = [f"⎇ {info.branch or ('detached HEAD' if info.detached else 'git')}"]
        bits.append(f"{info.dirty} 处改动" if info.dirty else "工作区干净")
        if info.ahead:
            bits.append(f"↑{info.ahead}")
        if info.behind:
            bits.append(f"↓{info.behind}")
        _cfg(self.main_git, text="  ·  ".join(bits), fg=AMBER if info.dirty else TEAL)

    def _goto_view(self, name: str) -> None:
        if self.view_var.get() != name:
            self.view_var.set(name)
            self.view_seg.set(name)
        self._on_view(name)

    def _on_view(self, value: str) -> None:
        if self.view_var.get() != value:
            self.view_seg.set(value)
        if value == "统计":
            self._show_stats_view()
            return
        if value != "Git":
            self._render_main()
            return
        ws = self._selected()
        if ws is None or not ws.exists:
            self.view_var.set("对话")
            self.view_seg.set("对话")
            self._flash("先选择一个存在的工作区")
            self._render_main()
            return
        self._show_git_view(ws)

    def _show_stats_view(self) -> None:
        """Swap the main panel to the usage overview page."""
        if self._stats_panel is None:
            from stats import StatsPanel

            self._stats_panel = StatsPanel(self)
            self._stats_panel.grid(row=1, column=0, sticky="nsew")
        else:
            self._stats_panel.refresh()
            self._stats_panel.grid()
        if self._git_panel is not None:
            self._git_panel.grid_remove()
        self.main_content.grid_remove()
        if self.main_empty is not None:
            self.main_empty.grid_remove()

    def _show_git_view(self, ws: core.Workspace) -> None:
        """Swap the main panel to the embedded Git page for `ws`."""
        if self._git_panel is None:
            from gitpanel import GitPanel

            self._git_panel = GitPanel(self, ws)
            self._git_panel.grid(row=1, column=0, sticky="nsew")
        else:
            if self._git_panel.ws.key != ws.key:
                self._git_panel.set_workspace(ws)
            self._git_panel.grid()
        if self._stats_panel is not None:
            self._stats_panel.grid_remove()
        self.main_content.grid_remove()
        if self.main_empty is not None:
            self.main_empty.grid_remove()

    def _open_git(self) -> None:
        """Switch the main panel to the Git view for the selected workspace."""
        if self.view_var.get() != "Git":
            self.view_var.set("Git")
            self.view_seg.set("Git")
        self._on_view("Git")

    def _toggle_git(self) -> None:
        if self.view_var.get() == "Git":
            self.view_var.set("对话")
            self.view_seg.set("对话")
            self._render_main()
        else:
            self._open_git()

    def _open_editor(self) -> None:
        ws = self._selected()
        if ws is None:
            return
        if not ws.exists:
            messagebox.showerror("路径不存在", ws.path, parent=self)
            return
        try:
            core.open_in_editor(ws.path)
        except Exception as exc:
            messagebox.showerror("无法打开编辑器", str(exc), parent=self)
            return
        self._flash("已在编辑器中打开")

    def _export_session(self, session: core.Session) -> None:
        default = core.safe_filename(session.title or "session") + ".md"
        target = filedialog.asksaveasfilename(
            parent=self, title="导出对话为 Markdown", defaultextension=".md",
            initialfile=default, filetypes=[("Markdown", "*.md"), ("所有文件", "*.*")],
        )
        if not target:
            return

        def worker() -> None:
            try:
                text = core.session_markdown(session.path, session.title)
                Path(target).write_text(text, encoding="utf-8")
                self.queue.put({"kind": "flash", "text": f"已导出 {Path(target).name}"})
            except Exception as exc:
                self.queue.put({"kind": "error_msg", "title": "导出失败", "error": str(exc)})

        self._flash("正在导出对话…")
        threading.Thread(target=worker, daemon=True).start()

    def _quick_switch(self, _event=None) -> None:
        from palette import QuickSwitch

        if self._palette is not None:
            try:
                if self._palette.winfo_exists():
                    self._palette.destroy()
                    self._palette = None
                    return
            except Exception:
                pass
        self._palette = QuickSwitch(self)

    def _adopt_path(self, path: str) -> None:
        """Register a directory (e.g. a fresh worktree) as a workspace."""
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
            item for item in self.ui_state.get("hidden", [])
            if core.norm_key(item) != key
        ]
        self.ui_state["lastSelected"] = key
        self._save_state(now=True)
        self.selected_key = key
        self._reveal_pending = True
        self._scan(fresh=True)

    def _preview_selected(self, _event=None):
        """Space opens a preview overlay for the first visible conversation."""
        focus = self.focus_get()
        if focus is not None and focus.winfo_class() in ("Entry", "Text", "TEntry"):
            return None
        if self._preview_overlay is not None:
            try:
                if self._preview_overlay.winfo_exists():
                    self._preview_overlay._close()
                    return "break"
            except Exception:
                pass
        session = self._first_result()
        if session is None:
            self._flash("没有可预览的对话")
            return "break"
        from palette import PreviewOverlay

        self._preview_overlay = PreviewOverlay(self, session)
        return "break"

    def _on_autostart(self) -> None:
        wanted = bool(self._autostart_var.get())
        try:
            core.set_autostart(wanted, Path(__file__).resolve(), str(ICON) if ICON.exists() else None)
        except Exception as exc:
            self._autostart_var.set(core.autostart_enabled())
            messagebox.showerror("无法修改开机自启动", str(exc), parent=self)
            return
        self._flash("已开启开机自启动" if wanted else "已关闭开机自启动")

    # ------------------------------------------------------ cleanup / archive

    def _maybe_auto_clean(self) -> None:
        """Run the configured cleanup at most once per day, on the first scan."""
        if self._auto_checked:
            return
        self._auto_checked = True
        cfg = self.ui_state.get("autoClean") or {}
        if not cfg.get("enabled"):
            return
        last = float(cfg.get("lastRun") or 0)
        if time.time() - last < 86400:
            return
        self._run_cleanup(int(cfg.get("days") or 30), cfg.get("mode") or "archive", auto=True)

    def _run_cleanup(self, days: int, mode: str, auto: bool = False) -> None:
        cfg = self.ui_state.setdefault("autoClean", {})
        cfg["lastRun"] = time.time()
        self._save_state(now=True)
        self._flash("正在清理旧会话…")
        sessions = list(self.sessions)

        def worker() -> None:
            try:
                result = core.auto_clean(days, mode, sessions)
            except Exception as exc:
                self.queue.put({"kind": "error_msg", "title": "清理失败", "error": str(exc)})
                return
            self.queue.put({"kind": "clean", "result": result, "auto": auto})

        threading.Thread(target=worker, daemon=True).start()

    def _open_cleanup(self) -> None:
        from cleanup import CleanupDialog

        if self._cleanup_dialog is not None:
            try:
                self._cleanup_dialog.destroy()
            except Exception:
                pass
        self._cleanup_dialog = CleanupDialog(self)

    def _open_archives(self) -> None:
        from cleanup import ArchiveDialog

        if self._archive_dialog is not None:
            try:
                self._archive_dialog.destroy()
            except Exception:
                pass
        self._archive_dialog = ArchiveDialog(self)

    def _open_state_dir(self) -> None:
        try:
            core.ensure_dirs()
            core.open_path(core.STATE_DIR)
        except Exception as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=self)

    def _show_error_log(self) -> None:
        if not ERROR_LOG.exists():
            self._flash("暂无错误日志")
            return
        try:
            core.open_path(ERROR_LOG)
        except Exception as exc:
            messagebox.showerror("无法打开日志", str(exc), parent=self)

    def _about(self) -> None:
        messagebox.showinfo(
            f"关于 {core.APP_NAME}",
            f"{core.APP_NAME} {core.APP_VERSION}\n\n"
            "pi 会话工作区启动器（非官方）。\n"
            "https://github.com/xiaozou-second/pi-workspaces",
            parent=self,
        )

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
        self._adopt_path(path)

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
        name = ask_text(
            self, "重命名工作区", "输入工作区显示名称：", self.k_body,
            initial=ws.custom_name or ws.name,
        )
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
        if ws is None:
            self._launch_unlisted(session)
            return
        self._launch(ws, session)

    def _launch_unlisted(self, session: core.Session) -> None:
        """Open a global-search hit whose workspace is not in the sidebar."""
        try:
            core.launch(
                session.cwd, session.path, self.ui_state.get("openMode", "tab")
            )
        except Exception as exc:
            messagebox.showerror("无法打开对话", str(exc), parent=self)
            return
        self._flash(f"已打开「{core.base_name(session.cwd)}」")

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
        name = ask_text(self, "新建命名对话", "会话名称：", self.k_body)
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

    def _copy_session_markdown(self, session: core.Session) -> None:
        try:
            text = core.session_markdown(session.path, session.title)
            self.clipboard_clear()
            self.clipboard_append(text)
            self._flash("已复制 Markdown 摘要")
        except Exception as exc:
            messagebox.showerror("复制失败", str(exc), parent=self)

    def _copy_workspace_path(self) -> None:
        ws = self._selected()
        if ws is None:
            return
        self.clipboard_clear()
        self.clipboard_append(ws.path)
        self._flash("已复制工作区路径")

    def _on_close(self) -> None:
        if self._remote is not None:
            srv, tun = self._remote, self._tunnel
            self._remote = None
            self._tunnel = None
            try:
                if tun is not None:
                    tun.stop()
                srv.stop()
            except Exception:
                pass
        try:
            self.ui_state["geometry"] = self.geometry()
            if self.selected_key:
                self.ui_state["lastSelected"] = self.selected_key
            self._state_dirty = True
            self._flush_state()
        except Exception:
            pass
        self.destroy()
