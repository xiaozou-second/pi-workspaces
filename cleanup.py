"""Auto-clean settings dialog and the archive browser."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

import core
from theme import (
    ACCENT,
    ACCENT_DARK,
    BORDER,
    CARD,
    DIM,
    FOCUS,
    GRAD_A,
    GRAD_B,
    MUTED,
    PANEL,
    ROSE,
    SELECTED,
    SURFACE,
    TEXT,
    TEXT_SOFT,
)
from widgets import Button, Segmented

_MODES = (("归档", "archive"), ("回收站", "trash"))


def _entry(parent, font, value: str, width: int = 8) -> tk.Entry:
    box = tk.Entry(
        parent, font=font, bg=SURFACE, fg=TEXT, insertbackground=TEXT,
        relief="flat", bd=0, highlightthickness=1,
        highlightbackground=BORDER, highlightcolor=FOCUS, width=width,
    )
    box.insert(0, value)
    return box


class CleanupDialog(tk.Toplevel):
    """Configure the auto-clean policy and run it once on demand."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        cfg = app.ui_state.get("autoClean") or {}
        self.results: queue.Queue = queue.Queue()
        self.after_id = None
        self.auto_on = bool(cfg.get("enabled"))
        self.mode = cfg.get("mode") if cfg.get("mode") in ("archive", "trash") else "archive"
        self._preview_token = 0

        self.title("清理老会话")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        self.transient(app)

        body = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        body.pack(fill="both", expand=True, padx=24, pady=20)
        tk.Label(
            body, text="清理老会话", font=app.k_h2, fg=TEXT, bg=PANEL, anchor="w",
        ).pack(anchor="w")
        tk.Label(
            body,
            text="超过设定天数未活动的会话可以移到归档目录（可恢复），或直接送入回收站。\n"
                 "正在运行的 pi 会话会被自动跳过。",
            font=app.k_small, fg=DIM, bg=PANEL, anchor="w", justify="left",
        ).pack(anchor="w", pady=(4, 14))

        row = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        row.pack(fill="x")
        tk.Label(
            row, text="超过", font=app.k_body, fg=MUTED, bg=PANEL,
        ).pack(side="left")
        self.days_entry = _entry(row, app.k_body, str(cfg.get("days") or 30))
        self.days_entry.pack(side="left", padx=6)
        tk.Label(
            row, text="天未活动的会话", font=app.k_body, fg=MUTED, bg=PANEL,
        ).pack(side="left")

        row2 = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        row2.pack(fill="x", pady=(12, 0))
        tk.Label(
            row2, text="处理方式", font=app.k_body, fg=MUTED, bg=PANEL,
        ).pack(side="left", padx=(0, 10))
        self.mode_var = tk.StringVar(value=self._mode_label(self.mode))
        self.mode_seg = Segmented(
            row2, [label for label, _mode in _MODES], self.mode_var,
            self._on_mode, width=176, height=34, radius=12, font=app.k_small,
        )
        self.mode_seg.pack(side="left")

        row3 = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        row3.pack(fill="x", pady=(14, 0))
        self.auto_btn = Button(
            row3, self._auto_label(), self._toggle_auto, width=156, height=34,
            radius=12, font=app.k_small, fill=SURFACE, hover=CARD,
            text_color=MUTED, hover_text_color=TEXT,
        )
        self.auto_btn.pack(side="left")
        tk.Label(
            row3, text="每天启动时检查一次", font=app.k_tiny, fg=DIM, bg=PANEL,
        ).pack(side="left", padx=(10, 0))

        self.preview = tk.Label(
            body, text="点击「预览」查看会清理哪些会话。", font=app.k_small,
            fg=MUTED, bg=PANEL, anchor="w", justify="left", wraplength=470,
        )
        self.preview.pack(anchor="w", pady=(16, 0))
        self.archive_info = tk.Label(
            body, text="", font=app.k_tiny, fg=DIM, bg=PANEL, anchor="w",
        )
        self.archive_info.pack(anchor="w", pady=(8, 0))

        bar = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        bar.pack(fill="x", pady=(16, 0))
        Button(
            bar, "预览", self.run_preview, width=76, height=34, radius=12,
            font=app.k_small, fill=SURFACE, hover=CARD, text_color=MUTED,
            hover_text_color=TEXT,
        ).pack(side="left")
        Button(
            bar, "立即执行", self._run_now, width=96, height=34, radius=12,
            font=app.k_small, fill=(GRAD_A, GRAD_B), text_color=ACCENT_DARK,
        ).pack(side="left", padx=(8, 0))
        Button(
            bar, "保存设置", self._save, width=96, height=34, radius=12,
            font=app.k_small, fill=SURFACE, hover=CARD, text_color=MUTED,
            hover_text_color=TEXT,
        ).pack(side="right")
        Button(
            bar, "关闭", self.destroy, width=72, height=34, radius=12,
            font=app.k_small, fill=SURFACE, hover=CARD, text_color=MUTED,
            hover_text_color=TEXT,
        ).pack(side="right", padx=(0, 8))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.update_idletasks()
        px, py = app.winfo_rootx(), app.winfo_rooty()
        pw, ph = app.winfo_width(), app.winfo_height()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{max(0, px + (pw - w) // 2)}+{max(0, py + (ph - h) // 3)}")
        self._refresh_archive_info()
        self.run_preview()

    def _refresh_archive_info(self) -> None:
        stats = core.archived_stats()
        self.archive_info.configure(
            text=f"归档目录：{stats['count']} 个会话 · {stats['size'] / 1024 / 1024:.1f} MB"
        )

    # ---------------------------------------------------------------- ui bits

    @staticmethod
    def _mode_label(mode: str) -> str:
        return next((label for label, value in _MODES if value == mode), _MODES[0][0])

    def _on_mode(self, label: str) -> None:
        if self.mode_var.get() != label:
            self.mode_seg.set(label)
        self.mode = next((mode for text, mode in _MODES if text == label), "archive")

    def _auto_label(self) -> str:
        return f"每天自动执行：{'开' if self.auto_on else '关'}"

    def _toggle_auto(self) -> None:
        self.auto_on = not self.auto_on
        self.auto_btn.configure(text=self._auto_label())

    def _days(self) -> int | None:
        raw = self.days_entry.get().strip()
        if not raw.isdigit() or int(raw) < 1:
            messagebox.showerror("天数无效", "请输入大于 0 的整数天数。", parent=self)
            return None
        return int(raw)

    # ------------------------------------------------------------------ data

    def run_preview(self) -> None:
        days = self._days()
        if days is None:
            return
        self._preview_token += 1
        token = self._preview_token
        sessions = list(self.app.sessions)

        def worker() -> None:
            try:
                old = core.find_old_sessions(days, sessions)
            except Exception:
                old = []
            self.results.put((token, days, old))

        threading.Thread(target=worker, daemon=True).start()
        if self.after_id is None:
            self.after_id = self.after(60, self._poll)

    def _poll(self) -> None:
        self.after_id = None
        try:
            while True:
                token, days, old = self.results.get_nowait()
                if token == self._preview_token:
                    self._render_preview(days, old)
        except queue.Empty:
            pass
        if not self.results.empty():
            self.after_id = self.after(60, self._poll)

    def _render_preview(self, days: int, old) -> None:
        if not old:
            self.preview.configure(
                text=f"没有超过 {days} 天未活动的会话。", fg=MUTED
            )
            return
        size = sum(item.size for item in old) / (1024 * 1024)
        names = "、".join(item.title[:18] for item in old[:3])
        tail = f" 等 {len(old)} 个" if len(old) > 3 else ""
        action = "移到归档目录" if self.mode == "archive" else "送入回收站"
        self.preview.configure(
            text=f"将{action} {len(old)} 个会话（约 {size:.1f} MB）：{names}{tail}",
            fg=TEXT_SOFT,
        )

    # --------------------------------------------------------------- actions

    def _save(self) -> None:
        days = self._days()
        if days is None:
            return
        cfg = self.app.ui_state.setdefault("autoClean", {})
        cfg.update({"enabled": self.auto_on, "days": days, "mode": self.mode})
        self.app._save_state(now=True)
        self.app._flash(f"清理设置：{days} 天 · {'归档' if self.mode == 'archive' else '回收站'}")
        self.destroy()

    def _run_now(self) -> None:
        days = self._days()
        if days is None:
            return
        if self.mode == "trash":
            if not messagebox.askyesno(
                "清理老会话",
                f"把超过 {days} 天未活动的会话移到回收站？\n归档目录中的旧会话不受影响。",
                parent=self,
            ):
                return
        self.app._run_cleanup(days, self.mode, auto=False)
        self.destroy()


class ArchiveDialog(tk.Toplevel):
    """Browse archived sessions; restore or trash them one by one."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        self.items: list[core.Session] = []
        self.results: queue.Queue = queue.Queue()
        self.after_id = None

        self.title("已归档会话")
        self.configure(bg=PANEL)
        self.minsize(520, 380)
        self.geometry("600x460")
        self.transient(app)

        body = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        body.pack(fill="both", expand=True, padx=20, pady=16)
        tk.Label(
            body, text="已归档会话", font=app.k_h2, fg=TEXT, bg=PANEL, anchor="w",
        ).pack(anchor="w")
        tk.Label(
            body, text=core.archive_dir().as_posix(), font=app.k_tiny, fg=DIM,
            bg=PANEL, anchor="w",
        ).pack(anchor="w", pady=(2, 10))
        self.listbox = tk.Listbox(
            body, bg=CARD, fg=TEXT, font=app.k_body, bd=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=BORDER, activestyle="none",
            selectbackground=SELECTED, selectforeground=TEXT, exportselection=False,
            height=12, cursor="hand2", relief="flat",
        )
        self.listbox.pack(fill="both", expand=True)
        self.hint = tk.Label(
            body, text="读取中…", font=app.k_tiny, fg=DIM, bg=PANEL, anchor="w",
        )
        self.hint.pack(anchor="w", pady=(8, 0))
        bar = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        bar.pack(fill="x", pady=(10, 0))
        Button(
            bar, "恢复所选", self._restore_selected, width=104, height=34,
            radius=12, font=app.k_small, fill=(GRAD_A, GRAD_B),
            text_color=ACCENT_DARK,
        ).pack(side="left")
        Button(
            bar, "全部恢复", self._restore_all, width=96, height=34,
            radius=12, font=app.k_small, fill=SURFACE, hover=CARD,
            text_color=MUTED, hover_text_color=TEXT,
        ).pack(side="left", padx=(8, 0))
        Button(
            bar, "删除所选（回收站）", self._delete_selected, width=164, height=34,
            radius=12, font=app.k_small, fill=SURFACE, hover=CARD,
            text_color=ROSE, hover_text_color=ROSE,
        ).pack(side="left", padx=(8, 0))
        Button(
            bar, "刷新", self.reload, width=72, height=34, radius=12,
            font=app.k_small, fill=SURFACE, hover=CARD, text_color=MUTED,
            hover_text_color=TEXT,
        ).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.reload()

    def reload(self) -> None:
        def worker() -> None:
            try:
                items = core.list_archived_sessions()
            except Exception:
                items = []
            self.results.put(items)

        threading.Thread(target=worker, daemon=True).start()
        if self.after_id is None:
            self.after_id = self.after(60, self._poll)

    def _poll(self) -> None:
        self.after_id = None
        got = False
        try:
            while True:
                items = self.results.get_nowait()
                got = True
                self._render(list(items))
        except queue.Empty:
            pass
        if not got and self.after_id is None and not self.results.empty():
            self.after_id = self.after(60, self._poll)

    def _render(self, items) -> None:
        self.items = items
        self.listbox.delete(0, "end")
        if not items:
            self.hint.configure(text="归档目录为空")
            return
        for item in items:
            size = item.size / 1024
            when = core.pretty_date(item.updated)
            self.listbox.insert("end", f"  {when}   {item.title}   ({size:.0f} KB)")
        total = sum(item.size for item in items) / 1024 / 1024
        self.hint.configure(text=f"共 {len(items)} 个归档会话 · {total:.1f} MB")

    def _selected(self, confirm: bool = False):
        picked = self.listbox.curselection()
        if not picked:
            messagebox.showinfo("未选择", "请先在列表中选择一个会话。", parent=self)
            return None
        item = self.items[picked[0]]
        if confirm and not messagebox.askyesno(
            "删除归档会话", f"把「{item.title[:30]}」移到回收站？", parent=self
        ):
            return None
        return item

    def _restore_selected(self) -> None:
        item = self._selected()
        if item is None:
            return
        try:
            core.restore_archived(item.path)
        except Exception as exc:
            messagebox.showerror("恢复失败", str(exc), parent=self)
            return
        self.app._flash("已恢复会话")
        self.app._scan(fresh=True)
        self.reload()

    def _restore_all(self) -> None:
        if not self.items:
            return
        if len(self.items) > 3 and not messagebox.askyesno(
            "全部恢复", f"把 {len(self.items)} 个归档会话全部恢复？", parent=self
        ):
            return
        report = core.restore_all_archived()
        self.app._flash(f"已恢复 {report['restored']} 个会话")
        self.app._scan(fresh=True)
        self.reload()

    def _delete_selected(self) -> None:
        item = self._selected(confirm=True)
        if item is None:
            return
        try:
            core.delete_archived(item.path)
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        self.app._flash("已删除归档会话")
        self.reload()
