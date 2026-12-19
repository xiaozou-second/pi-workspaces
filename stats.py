"""Usage overview: totals, a 7-day activity chart, models and workspaces."""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from collections import Counter
from datetime import date, timedelta

import core
from theme import (
    ACCENT,
    ACCENT2,
    AMBER,
    BORDER,
    CARD,
    CARD_HOVER,
    CHIP_TEXT,
    DIM,
    MUTED,
    PANEL,
    ROSE,
    SURFACE,
    TEAL,
    TEXT,
    VIOLET,
)
from widgets import Button

_BAR_COLORS = (ACCENT, ACCENT2, TEAL, AMBER, VIOLET, ROSE)
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def build_stats(sessions, workspaces) -> dict:
    """Aggregate numbers on a worker thread; only cheap in-memory sums."""
    total_messages = sum(s.messages for s in sessions)
    total_size = sum(s.size for s in sessions)
    today = date.today()
    days = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        count = sum(
            1 for s in sessions
            if date.fromtimestamp(s.updated) == day
        )
        days.append((f"{day.month}/{day.day}", _WEEKDAYS[day.weekday()], count))
    models = Counter((s.model or "未知") for s in sessions)
    names = {ws.key: ws.name for ws in workspaces}
    per_ws = Counter(
        names.get(s.key) or core.base_name(s.cwd) for s in sessions
    )
    oldest = min((s.updated for s in sessions), default=0.0)
    newest = max((s.updated for s in sessions), default=0.0)
    return {
        "workspaces": len(workspaces),
        "sessions": len(sessions),
        "messages": total_messages,
        "size": total_size,
        "days": days,
        "models": models.most_common(5),
        "per_ws": per_ws.most_common(8),
        "oldest": oldest,
        "newest": newest,
    }


class StatsPanel(tk.Frame):
    """Third page of the main panel: activity, models and workspace ranking."""

    def __init__(self, app) -> None:
        super().__init__(app.main_content.master, bg=PANEL, bd=0, highlightthickness=0)
        self.app = app
        self.results: queue.Queue = queue.Queue()
        self._pending = 0
        self._after_id = None
        self._build()
        self.refresh()

    # ---------------------------------------------------------------- layout

    def _build(self) -> None:
        fonts = self.app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(14, 0))
        head.grid_columnconfigure(0, weight=1)
        tk.Label(
            head, text="使用统计", font=fonts.k_h2, fg=TEXT, bg=PANEL, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.sub = tk.Label(
            head, text="基于本机会话文件统计", font=fonts.k_small, fg=DIM,
            bg=PANEL, anchor="w",
        )
        self.sub.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.refresh_btn = Button(
            head, "刷新", self.refresh, width=68, height=32, radius=10,
            font=fonts.k_small, fill=SURFACE, hover=CARD_HOVER, text_color=MUTED,
            hover_text_color=TEXT,
        )
        self.refresh_btn.grid(row=0, column=1, rowspan=2, sticky="e")

        self.cards = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        self.cards.grid(row=1, column=0, sticky="ew", padx=22, pady=(14, 0))
        for index in range(4):
            self.cards.grid_columnconfigure(index, weight=1, uniform="card")
        self.card_values = []
        for index, label in enumerate(("工作区", "对话", "消息", "占用")):
            card = tk.Frame(
                self.cards, bg=CARD, highlightthickness=1,
                highlightbackground=BORDER,
            )
            card.grid(
                row=0, column=index, sticky="ew",
                padx=(0 if index == 0 else 8, 0),
            )
            value = tk.Label(
                card, text="—", font=fonts.k_h1, fg=TEXT, bg=CARD, anchor="w",
            )
            value.pack(fill="x", padx=14, pady=(10, 0))
            tk.Label(
                card, text=label, font=fonts.k_tiny, fg=DIM, bg=CARD, anchor="w",
            ).pack(fill="x", padx=14, pady=(0, 10))
            self.card_values.append(value)

        body = tk.Frame(self, bg=PANEL, bd=0, highlightthickness=0)
        body.grid(row=2, column=0, sticky="nsew", padx=22, pady=(16, 0))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        left = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(
            left, text="最近 7 天", font=fonts.k_group, fg=DIM, bg=PANEL, anchor="w",
        ).pack(anchor="w")
        self.week = tk.Canvas(
            left, height=164, bg=PANEL, bd=0, highlightthickness=0,
        )
        self.week.pack(fill="x", pady=(6, 0))
        self._days: list = []
        self.week.bind("<Configure>", lambda _e: self._draw_week(self._days))

        right = tk.Frame(body, bg=PANEL, bd=0, highlightthickness=0)
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        tk.Label(
            right, text="常用模型", font=fonts.k_group, fg=DIM, bg=PANEL, anchor="w",
        ).pack(anchor="w")
        self.models = tk.Frame(right, bg=PANEL, bd=0, highlightthickness=0)
        self.models.pack(fill="x", pady=(6, 14))
        tk.Label(
            right, text="工作区排行", font=fonts.k_group, fg=DIM, bg=PANEL, anchor="w",
        ).pack(anchor="w")
        self.ranking = tk.Frame(right, bg=PANEL, bd=0, highlightthickness=0)
        self.ranking.pack(fill="x", pady=(6, 0))

        self.empty = tk.Label(
            self, text="", font=fonts.k_body, fg=DIM, bg=PANEL,
        )
        self.empty.grid(row=3, column=0, sticky="n", pady=20)

    # ------------------------------------------------------------------ data

    def refresh(self) -> None:
        if self._pending:
            return
        sessions = list(self.app.sessions)
        workspaces = list(self.app.workspaces)

        def worker() -> None:
            try:
                data = build_stats(sessions, workspaces)
            except Exception as exc:
                data = exc
            self.results.put(data)

        self._pending += 1
        threading.Thread(target=worker, daemon=True).start()
        if self._after_id is None:
            self._after_id = self.after(60, self._poll)

    def _poll(self) -> None:
        self._after_id = None
        try:
            while True:
                data = self.results.get_nowait()
                self._pending = max(0, self._pending - 1)
                self._render(data)
        except queue.Empty:
            pass
        if self._pending > 0:
            try:
                self._after_id = self.after(60, self._poll)
            except tk.TclError:
                self._after_id = None

    def _render(self, data) -> None:
        if isinstance(data, Exception):
            self.sub.configure(text=f"统计失败：{data}")
            return
        self.card_values[0].configure(text=str(data["workspaces"]))
        self.card_values[1].configure(text=str(data["sessions"]))
        self.card_values[2].configure(text=f"{data['messages']:,}")
        self.card_values[3].configure(text=_size_label(data["size"]))
        if data["newest"]:
            self.sub.configure(
                text=f"最近活动 {core.pretty_time(data['newest'])} · "
                     f"最早 {core.pretty_date(data['oldest'])}"
            )
        else:
            self.sub.configure(text="还没有会话数据")
        self._draw_week(data["days"])
        self._draw_bars(self.models, data["models"], "条对话")
        self._draw_bars(self.ranking, data["per_ws"], "个对话")

    def _draw_week(self, days) -> None:
        self._days = list(days)
        canvas = self.week
        canvas.delete("all")
        width = max(240, canvas.winfo_width() or 320)
        height = 164
        bottom = height - 26
        peak = max((count for _md, _wd, count in days), default=0) or 1
        slot = width / max(1, len(days))
        bar_w = min(30, slot * 0.5)
        grid = BORDER
        canvas.create_line(0, bottom, width, bottom, fill=grid)
        canvas.create_line(0, bottom / 2, width, bottom / 2, fill=grid, dash=(2, 4))
        for index, (md, weekday, count) in enumerate(days):
            cx = slot * index + slot / 2
            bar_h = 0 if not count else max(4, (bottom - 22) * count / peak)
            color = ACCENT2 if index < len(days) - 1 else ACCENT
            canvas.create_rectangle(
                cx - bar_w / 2, bottom - bar_h, cx + bar_w / 2, bottom,
                fill=color, outline="",
            )
            canvas.create_text(
                cx, bottom - bar_h - 9, text=str(count) if count else "",
                fill=MUTED, font=self.app.k_tiny,
            )
            canvas.create_text(
                cx, bottom + 8, text=weekday, fill=DIM, font=self.app.k_tiny,
            )
            canvas.create_text(
                cx, bottom + 20, text=md, fill=DIM, font=self.app.k_tiny,
            )

    def _draw_bars(self, host: tk.Frame, rows, suffix: str) -> None:
        for child in host.winfo_children():
            child.destroy()
        if not rows:
            tk.Label(
                host, text="暂无数据", font=self.app.k_tiny, fg=DIM, bg=PANEL,
            ).pack(anchor="w")
            return
        peak = max(count for _name, count in rows) or 1
        for index, (name, count) in enumerate(rows):
            row = tk.Frame(host, bg=PANEL, bd=0, highlightthickness=0)
            row.pack(fill="x", pady=(0, 5))
            color = _BAR_COLORS[index % len(_BAR_COLORS)]
            tk.Label(
                row, text=name, font=self.app.k_tiny, fg=MUTED, bg=PANEL,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                row, text=f"{count} {suffix}", font=self.app.k_tiny,
                fg=CHIP_TEXT, bg=PANEL, anchor="e",
            ).pack(side="right")
            bar = tk.Canvas(
                row, height=6, width=120, bg=PANEL, bd=0, highlightthickness=0,
            )
            bar.pack(side="right", padx=(8, 0))
            bar.create_rectangle(0, 1, 120, 5, fill=BORDER, outline="")
            bar.create_rectangle(
                0, 1, max(3, int(120 * count / peak)), 5, fill=color, outline="",
            )


def _size_label(size: int) -> str:
    if size >= 1024 * 1024 * 1024:
        return f"{size / 1024 / 1024 / 1024:.1f} GB"
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.0f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"
