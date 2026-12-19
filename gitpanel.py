"""Git panel: status, changes, recent commits and repository actions."""

from __future__ import annotations

import queue
import threading
import tkinter as tk

import core
from theme import (
    ACCENT,
    ACCENT_DARK,
    AMBER,
    BORDER,
    CARD,
    CARD_HOVER,
    CHIP,
    CHIP_TEXT,
    DIM,
    GRAD_A,
    GRAD_B,
    MUTED,
    PANEL,
    FOCUS,
    ROSE,
    SURFACE,
    TEAL,
    TEXT,
    VIOLET,
)
from tkinter import messagebox

from widgets import Button, ask_text

_STATUS_COLORS = {
    "M": AMBER,
    "A": TEAL,
    "D": ROSE,
    "R": VIOLET,
    "C": VIOLET,
    "?": DIM,
    "!": DIM,
    "U": ROSE,
}


class GitPanel(tk.Frame):
    """Embedded repo view for the selected workspace; git runs on a worker."""

    def __init__(self, app, ws) -> None:
        super().__init__(app.main_content.master, bg=PANEL, bd=0, highlightthickness=0)
        self.app = app
        self.ws = ws
        self.path = ws.path
        self.results: queue.Queue = queue.Queue()
        self.busy = False
        self.info = core.GitInfo()
        self.remote = ""
        self._after_id = None
        self._pending = 0
        self._change_lines: dict[str, str] = {}
        self._commit_lines: dict[str, str] = {}
        self._worktree_lines: dict[str, str] = {}
        self._diff_rel = ""

        self._build()
        self.refresh()

    def set_workspace(self, ws) -> None:
        """Point the panel at another workspace and reload its repository."""
        self.ws = ws
        self.path = ws.path
        self.info = core.GitInfo()
        self.remote = ""
        self.title_label.configure(text=ws_name(ws))
        self.path_label.configure(text=ws.path)
        self.summary.configure(text="读取 Git 状态…", fg=MUTED)
        self.repo_chip.configure(text="")
        self._remove_init_button()
        self.output.configure(text="")
        self.refresh()

    # ---------------------------------------------------------------- layout

    def _build(self) -> None:
        fonts = self.app
        wrap = self
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(2, weight=3)
        wrap.grid_rowconfigure(4, weight=2)

        head = tk.Frame(wrap, bg=PANEL, bd=0, highlightthickness=0)
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(14, 0))
        head.grid_columnconfigure(0, weight=1)
        self.title_label = tk.Label(
            head, text=ws_name(self.ws), font=fonts.k_h2, fg=TEXT, bg=PANEL, anchor="w"
        )
        self.title_label.grid(row=0, column=0, sticky="w")
        self.path_label = tk.Label(
            head, text=self.ws.path, font=fonts.k_small, fg=DIM, bg=PANEL, anchor="w"
        )
        self.path_label.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.summary = tk.Label(
            head, text="读取 Git 状态…", font=fonts.k_small, fg=MUTED, bg=PANEL, anchor="w"
        )
        self.summary.grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.repo_chip = tk.Label(
            head, text="", font=fonts.k_tiny, fg=CHIP_TEXT, bg=CHIP,
            padx=10, pady=4,
        )
        self.repo_chip.grid(row=2, column=1, sticky="e", pady=(8, 0))

        tk.Label(
            wrap, text="改动", font=fonts.k_group, fg=DIM, bg=PANEL, anchor="w"
        ).grid(row=1, column=0, sticky="w", padx=22, pady=(16, 4))
        self.changes = self._text_box(wrap, fonts.k_body, height=10)
        self.changes.grid(row=2, column=0, sticky="nsew", padx=22)
        self.changes.bind("<Button-1>", self._on_change_click)
        self.changes.bind("<Motion>", self._on_changes_motion)

        self.commits_label = tk.Label(
            wrap, text="最近提交", font=fonts.k_group, fg=DIM, bg=PANEL, anchor="w"
        )
        self.commits_label.grid(row=3, column=0, sticky="w", padx=22, pady=(14, 4))
        self.diff_back = tk.Label(
            wrap, text="← 最近提交", font=fonts.k_group, fg=ACCENT, bg=PANEL,
            cursor="hand2",
        )
        self.diff_back.bind("<Button-1>", lambda _e: self._hide_diff())
        self.discard_btn = tk.Label(
            wrap, text="丢弃改动…", font=fonts.k_group, fg=ROSE, bg=PANEL,
            cursor="hand2",
        )
        self.discard_btn.bind("<Button-1>", lambda _e: self._discard_change())
        self.commits = self._text_box(wrap, fonts.k_body, height=7, wrap="word")
        self.commits.grid(row=4, column=0, sticky="nsew", padx=22)
        self.commits.bind("<Button-1>", self._on_commits_click)
        self.commits.bind("<Motion>", self._on_commits_motion)
        self.diff_box = self._text_box(wrap, fonts.k_tiny, height=7, wrap="none")
        self.diff_box.tag_configure("add", foreground=TEAL)
        self.diff_box.tag_configure("del", foreground=ROSE)
        self.diff_box.tag_configure("hunk", foreground=VIOLET)
        self.diff_box.tag_configure("meta", foreground=DIM)

        bar = tk.Frame(wrap, bg=PANEL, bd=0, highlightthickness=0)
        bar.grid(row=5, column=0, sticky="ew", padx=22, pady=(14, 0))
        self.master_bar = bar
        self.btn_refresh = self._btn(bar, "刷新", self.refresh)
        self.btn_fetch = self._btn(bar, "获取", lambda: self._run("fetch"))
        self.btn_pull = self._btn(bar, "拉取", lambda: self._run("pull"))
        self.btn_push = self._btn(bar, "推送", lambda: self._run("push"))
        self.btn_commit = Button(
            bar, "提交…", self._commit, width=82, height=34, radius=12,
            font=fonts.k_small, fill=(GRAD_A, GRAD_B), text_color=ACCENT_DARK,
        )
        self.btn_commit.pack(side="left", padx=(0, 8))
        self.btn_web = self._btn(bar, "打开仓库", self._open_web)
        self.btn_editor = self._btn(bar, "编辑器", self._open_editor)
        self.btn_worktree = self._btn(bar, "新建工作树…", self._worktree)
        self.btn_branch = self._btn(bar, "切换分支…", self._switch_branch)

        self.output = tk.Label(
            wrap, text="", font=fonts.k_tiny, fg=DIM, bg=PANEL, anchor="w",
            justify="left", wraplength=740,
        )
        self.output.grid(row=6, column=0, sticky="w", padx=22, pady=(10, 18))

    def _text_box(self, parent, font, height: int, wrap: str = "none") -> tk.Text:
        box = tk.Text(
            parent, height=height, bg=SURFACE, fg=TEXT, font=font, bd=0,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=FOCUS,
            insertwidth=0, padx=12, pady=10, wrap=wrap, cursor="arrow",
        )
        box.tag_configure("dim", foreground=DIM)
        box.tag_configure("muted", foreground=MUTED)
        box.tag_configure("accent", foreground=ACCENT)
        box.tag_configure("teal", foreground=TEAL)
        box.tag_configure("amber", foreground=AMBER)
        box.tag_configure("rose", foreground=ROSE)
        box.tag_configure("violet", foreground=VIOLET)
        box.bind("<Key>", lambda _e: "break")
        return box

    def _on_change_click(self, event) -> None:
        line = self.changes.index(f"@{event.x},{event.y}").split(".")[0]
        path = self._change_lines.get(line)
        if path:
            self._show_diff(path)

    def _on_changes_motion(self, event) -> None:
        line = self.changes.index(f"@{event.x},{event.y}").split(".")[0]
        over = self._change_lines.get(line) is not None
        self.changes.configure(cursor="hand2" if over else "arrow")

    def _show_diff(self, rel: str) -> None:
        path = self.path
        self._show_output(f"读取差异 {rel}…", MUTED)
        self._work(lambda: core.git_diff(path, rel), lambda res: self._render_diff(rel, res))

    def _render_diff(self, rel: str, result) -> None:
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
            return
        box = self.diff_box
        box.configure(state="normal")
        box.delete("1.0", "end")
        diff = result.get("diff") or "（没有差异）"
        for line in diff.splitlines()[:2000]:
            if line.startswith("@@"):
                tag = "hunk"
            elif line.startswith("+") and not line.startswith("+++"):
                tag = "add"
            elif line.startswith("-") and not line.startswith("---"):
                tag = "del"
            elif line.startswith(("diff ", "index ", "--- ", "+++ ")):
                tag = "meta"
            else:
                tag = ""
            box.insert("end", line + "\n", tag)
        box.mark_set("insert", "1.0")
        box.yview_moveto(0)
        box.configure(state="disabled")
        self.commits.grid_remove()
        self.diff_box.grid(row=4, column=0, sticky="nsew", padx=22)
        self.commits_label.configure(text=f"差异 · {rel}")
        self.diff_back.grid(row=3, column=0, sticky="e", padx=22, pady=(14, 4))
        self._diff_rel = rel
        if not result.get("untracked"):
            self.discard_btn.grid(row=3, column=0, sticky="e", padx=(22, 110), pady=(14, 4))
        else:
            self.discard_btn.grid_remove()

    def _hide_diff(self) -> None:
        self._diff_rel = ""
        self.discard_btn.grid_remove()
        self.diff_box.grid_remove()
        self.commits.grid(row=4, column=0, sticky="nsew", padx=22)
        self.commits_label.configure(text="最近提交")
        self.diff_back.grid_remove()

    def _discard_change(self) -> None:
        rel = self._diff_rel
        if not rel or self.busy:
            return
        if not messagebox.askyesno(
            "丢弃改动", f"丢弃「{rel}」的未提交改动？该操作无法撤销。", parent=self,
        ):
            return
        path = self.path
        self._show_output(f"正在丢弃 {rel}…", MUTED)
        self._work(lambda: core.git_discard(path, rel), self._after_discard)

    def _after_discard(self, result) -> None:
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            self._show_output(out or ("已丢弃改动" if ok else "丢弃失败"), TEAL if ok else ROSE)
            if ok:
                core.invalidate_git(self.path)
                self.app._flash("已丢弃文件改动")
                self.app._scan()
        self.refresh()

    def _on_commits_motion(self, event) -> None:
        line = self.commits.index(f"@{event.x},{event.y}").split(".")[0]
        over = line in self._commit_lines or line in self._worktree_lines
        self.commits.configure(cursor="hand2" if over else "arrow")

    def _on_commits_click(self, event) -> None:
        line = self.commits.index(f"@{event.x},{event.y}").split(".")[0]
        sha = self._commit_lines.get(line)
        if sha:
            try:
                self.clipboard_clear()
                self.clipboard_append(sha)
                self.app._flash(f"已复制 {sha}")
            except tk.TclError:
                pass
            return
        wt = self._worktree_lines.get(line)
        if wt:
            self._remove_worktree(wt)

    def _remove_worktree(self, wt: str) -> None:
        if self.busy:
            return
        if not messagebox.askyesno(
            "移除工作树", f"移除工作树：\n{wt}\n有未提交改动时会被 git 拒绝。", parent=self,
        ):
            return
        path = self.path
        self._show_output("正在移除工作树…", MUTED)
        self._work(lambda: core.git_worktree_remove(path, wt), self._after_remove_worktree)

    def _after_remove_worktree(self, result) -> None:
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            self._show_output(out or ("已移除工作树" if ok else "移除失败"), TEAL if ok else ROSE)
            if ok:
                core.invalidate_git(self.path)
                self.app._flash("已移除工作树")
                self.app._rediscover()
                self.app._render_all()
                self.app._scan()
        self.refresh()

    def _switch_branch(self) -> None:
        if self.busy or not self.info.is_repo:
            return
        path = self.path
        self._work(lambda: core.git_branches(path), self._pick_branch)

    def _pick_branch(self, result) -> None:
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
            return
        branches = result or []
        if not branches:
            self._show_output("没有可切换的分支", ROSE)
            return
        current = self.info.branch
        prompt = "输入要切换的分支名：\n" + "、".join(branches[:12])
        name = ask_text(self, "切换分支", prompt, self.app.k_body, initial=current or branches[0])
        if not name or not name.strip():
            return
        target = name.strip()
        if target not in branches:
            self._show_output(f"分支不存在：{target}", ROSE)
            return
        if target == current:
            return
        self._show_output(f"正在切换到 {target}…", MUTED)
        path = self.path
        self._work(lambda: core.git_checkout(path, target), self._after_checkout)

    def _after_checkout(self, result) -> None:
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            self._show_output(out or ("已切换分支" if ok else "切换失败"), TEAL if ok else ROSE)
            if ok:
                core.invalidate_git(self.path)
                self.app._flash("已切换分支")
                self.app._scan()
        self.refresh()

    def _btn(self, parent, text, command) -> Button:
        btn = Button(
            parent, text, command, width=max(64, self.app.k_small.measure(text) + 22),
            height=34, radius=12, font=self.app.k_small, fill=SURFACE,
            hover=CARD_HOVER, text_color=MUTED, hover_text_color=TEXT,
        )
        btn.pack(side="left", padx=(0, 8))
        return btn

    # ------------------------------------------------------------ data flow

    def _work(self, fn, on_done) -> None:
        self._pending += 1

        def runner() -> None:
            try:
                result = fn()
            except Exception as exc:  # keep the panel alive on bad repos
                result = exc
            self.results.put((on_done, result))

        threading.Thread(target=runner, daemon=True).start()
        if self._after_id is None:
            self._after_id = self.after(60, self._poll)

    def _poll(self) -> None:
        """Only run while a worker is in flight; idle costs nothing."""
        self._after_id = None
        try:
            while True:
                on_done, result = self.results.get_nowait()
                self._pending = max(0, self._pending - 1)
                on_done(result)
        except queue.Empty:
            pass
        if self._pending > 0:
            try:
                self._after_id = self.after(60, self._poll)
            except tk.TclError:
                self._after_id = None

    def refresh(self) -> None:
        if self.busy:
            return
        self._hide_diff()
        self._set_busy(True)
        path = self.path
        self._work(lambda: self._collect(path), self._render)

    def _collect(self, path: str):
        info = core.git_info(path)
        if not info.is_repo:
            return info, [], [], "", []
        return (
            info,
            core.git_changes(path),
            core.git_log(path, 12),
            core.git_remote_url(path),
            core.git_worktrees(path),
        )

    def _render(self, payload) -> None:
        self._set_busy(False)
        if isinstance(payload, Exception):
            self._show_output(f"读取失败：{payload}", ROSE)
            return
        info, changes, commits, remote, worktrees = payload
        self.info, self.remote = info, remote
        if not info.is_repo:
            self.summary.configure(text="这个目录还不是 Git 仓库。", fg=MUTED)
            self.repo_chip.configure(text="未初始化")
            for box in (self.changes, self.commits):
                box.configure(state="normal")
                box.delete("1.0", "end")
                box.insert("end", "  —\n", "dim")
                box.configure(state="disabled")
            self._init_button()
            self._apply_enabled()
            return
        self._remove_init_button()
        self._apply_enabled()
        drift = []
        if info.ahead:
            drift.append(f"↑{info.ahead}")
        if info.behind:
            drift.append(f"↓{info.behind}")
        bits = [f"⎇ {info.branch or ('detached HEAD' if info.detached else 'git')}"]
        bits.append(f"{info.dirty} 处改动" if info.dirty else "工作区干净")
        bits.extend(drift)
        if remote:
            bits.append(remote)
        self.summary.configure(
            text="  ·  ".join(bits), fg=AMBER if info.dirty else TEAL
        )
        self.repo_chip.configure(text="Git")

        self.changes.configure(state="normal")
        self.changes.delete("1.0", "end")
        self._change_lines = {}
        if changes:
            line = 1
            for status, name in changes[:400]:
                color = _STATUS_COLORS.get(status[0], MUTED)
                self.changes.insert("end", f"{status:<2} ", _tag(self.changes, color))
                self.changes.insert("end", f"{name}\n")
                self._change_lines[str(line)] = name
                line += 1
            if len(changes) > 400:
                self.changes.insert("end", f"… 其余 {len(changes) - 400} 项\n", "dim")
        else:
            self.changes.insert("end", "工作区干净，没有改动。\n", "dim")
        self.changes.mark_set("insert", "1.0")
        self.changes.yview_moveto(0)
        self.changes.configure(state="disabled")

        self.commits.configure(state="normal")
        self.commits.delete("1.0", "end")
        self._commit_lines = {}
        self._worktree_lines = {}
        line = 1
        if commits:
            for sha, when, subject, author in commits:
                self.commits.insert("end", f"{sha}  ", "accent")
                self.commits.insert("end", f"{when}  ", "dim")
                self.commits.insert("end", f"{subject}", "muted")
                self.commits.insert("end", f"  — {author}\n", "dim")
                self._commit_lines[str(line)] = sha
                line += 1
        else:
            self.commits.insert("end", "还没有提交。\n", "dim")
            line += 1
        if len(worktrees) > 1:
            self.commits.insert("end", "\n工作树（点击可移除）\n", "dim")
            line += 2
            for wt, branch in worktrees:
                self.commits.insert("end", f"  {branch or '(detached)':<16}", "violet")
                self.commits.insert("end", f"{wt}\n", "dim")
                if core.norm_key(wt) != core.norm_key(self.path):
                    self._worktree_lines[str(line)] = wt
                line += 1
        self.commits.mark_set("insert", "1.0")
        self.commits.yview_moveto(0)
        self.commits.configure(state="disabled")

    # ------------------------------------------------------------- actions

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._apply_enabled()

    def _apply_enabled(self) -> None:
        idle = not self.busy
        repo = self.info.is_repo
        for btn in (self.btn_fetch, self.btn_pull, self.btn_push, self.btn_worktree,
                    self.btn_branch):
            btn.set_enabled(idle and repo)
        self.btn_refresh.set_enabled(idle)
        self.btn_commit.set_enabled(idle and repo and bool(self.info.dirty))
        self.btn_web.set_enabled(idle and bool(core.remote_web_url(self.remote)))
        init_btn = getattr(self, "btn_init", None)
        if init_btn is not None:
            init_btn.set_enabled(idle)

    def _show_output(self, text: str, color: str = DIM) -> None:
        flat = " ".join((text or "").split())
        if len(flat) > 240:
            flat = flat[:239] + "…"
        self.output.configure(text=flat, fg=color)

    def _run(self, action: str) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self._show_output(f"正在{_ACTION_LABEL.get(action, action)}…", MUTED)
        path = self.path
        self._work(lambda: core.git_action(path, action), lambda res: self._after_action(action, res))

    def _after_action(self, action: str, result) -> None:
        self._set_busy(False)
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            label = _ACTION_LABEL.get(action, action)
            self._show_output(out or f"{label}完成", TEAL if ok else ROSE)
            if ok:
                self.app._flash(f"Git：{label}完成")
                core.invalidate_git(self.path)
                self.app._scan()
        self.refresh()

    def _commit(self) -> None:
        if self.busy or not self.info.is_repo:
            return
        message = ask_text(
            self, "提交改动", f"提交 {self.info.dirty} 处改动，输入提交说明：",
            self.app.k_body,
        )
        if not message or not message.strip():
            return
        self._set_busy(True)
        self._show_output("正在提交…", MUTED)
        path = self.path
        self._work(lambda: core.git_commit(path, message), self._after_commit)

    def _after_commit(self, result) -> None:
        self._set_busy(False)
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            self._show_output(out or ("提交完成" if ok else "提交失败"), TEAL if ok else ROSE)
            if ok:
                self.app._flash("已提交改动")
                core.invalidate_git(self.path)
                self.app._scan()
        self.refresh()

    def _init_button(self) -> None:
        if getattr(self, "btn_init", None) is not None:
            return
        self.btn_init = Button(
            self.master_bar, "初始化仓库", lambda: self._run("init"),
            width=104, height=34, radius=12, font=self.app.k_small,
            fill=SURFACE, hover=CARD_HOVER, text_color=MUTED,
            hover_text_color=TEXT,
        )
        self.btn_init.pack(side="left", padx=(0, 8))

    def _remove_init_button(self) -> None:
        button = getattr(self, "btn_init", None)
        if button is not None:
            button.destroy()
            self.btn_init = None

    def _open_web(self) -> None:
        url = core.remote_web_url(self.remote)
        if not url:
            return
        try:
            core.open_url(url)
        except Exception as exc:
            self._show_output(str(exc), ROSE)

    def _open_editor(self) -> None:
        try:
            core.open_in_editor(self.path)
            self._show_output("已在编辑器中打开", TEAL)
        except Exception as exc:
            self._show_output(str(exc), ROSE)

    def _worktree(self) -> None:
        if self.busy or not self.info.is_repo:
            return
        branch = ask_text(
            self, "新建工作树", "新分支名（会创建同级目录并检出）：", self.app.k_body
        )
        if not branch or not branch.strip():
            return
        self._set_busy(True)
        self._show_output("正在创建工作树…", MUTED)
        path = self.path
        self._work(
            lambda: core.git_worktree_add(path, branch),
            lambda res: self._after_worktree(branch.strip(), res),
        )

    def _after_worktree(self, branch: str, result) -> None:
        self._set_busy(False)
        if isinstance(result, Exception):
            self._show_output(str(result), ROSE)
        else:
            ok, out = result
            if ok:
                self._show_output(f"已创建 {out}", TEAL)
                core.invalidate_git(self.path)
                self.app._adopt_path(out)
            else:
                self._show_output(out or "创建失败", ROSE)
        self.refresh()


_ACTION_LABEL = {
    "fetch": "获取",
    "pull": "拉取",
    "push": "推送",
    "init": "初始化仓库",
}


def ws_name(ws) -> str:
    return getattr(ws, "name", "") or ws.key


def _tag(box: tk.Text, color: str) -> str:
    """One Text tag per color, created on first use."""
    name = f"c{color.lstrip('#')}"
    if name not in box.tag_names():
        box.tag_configure(name, foreground=color)
    return name
