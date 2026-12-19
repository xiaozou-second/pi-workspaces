"""Git helpers shared by the desktop app, the Git panel and the remote server."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0


def _norm_key(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.expanduser(path)))
    except Exception:
        return str(path).lower()


# ------------------------------------------------------------------ git

_GIT_PATH: str | None = None


def git_path() -> str | None:
    global _GIT_PATH
    if _GIT_PATH is None:
        _GIT_PATH = shutil.which("git") or shutil.which("git.exe") or ""
    return _GIT_PATH or None


def _git_run(cwd: str, args: list[str], timeout: float = 8.0) -> tuple[int, str]:
    git = git_path()
    if not git:
        return 127, "未找到 git"
    try:
        proc = subprocess.run(
            [git, "-C", cwd, *args],
            capture_output=True, timeout=timeout, text=True,
            encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "git 超时"
    except OSError as exc:
        return 126, str(exc)


@dataclass
class GitInfo:
    is_repo: bool = False
    branch: str = ""
    dirty: int = 0
    ahead: int = 0
    behind: int = 0
    detached: bool = False

    @property
    def label(self) -> str:
        if not self.is_repo:
            return ""
        name = self.branch or ("detached" if self.detached else "git")
        extra = f" ±{self.dirty}" if self.dirty else ""
        return f"{name}{extra}"


def git_info(path: str) -> GitInfo:
    """Branch, dirty count and tracking drift from one `git status -b` call."""
    code, out = _git_run(path, ["status", "--porcelain=v1", "-b", "--untracked-files=normal"], 4.0)
    if code != 0 or not out:
        return GitInfo()
    info = GitInfo(is_repo=True)
    lines = out.splitlines()
    if lines and lines[0].startswith("## "):
        branch, ahead, behind, detached = parse_git_branch_line(lines[0][3:].strip())
        info.branch, info.ahead, info.behind, info.detached = branch, ahead, behind, detached
        lines = lines[1:]
    info.dirty = sum(1 for line in lines if line.strip())
    return info


_GIT_CACHE: dict[str, tuple[float, GitInfo]] = {}


def git_info_many(paths, max_age: float = 0.0) -> dict[str, GitInfo]:
    """Git status for several paths; `max_age` reuses recent results.

    Watch-triggered rescans fire every few seconds while pi writes a session,
    and spawning `git status` per workspace each time is pure overhead.
    """
    now = time.time()
    result: dict[str, GitInfo] = {}
    for path in paths:
        if not path:
            continue
        key = _norm_key(path)
        cached = _GIT_CACHE.get(key)
        if cached is not None and max_age > 0 and now - cached[0] <= max_age:
            result[key] = cached[1]
            continue
        info = git_info(path)
        _GIT_CACHE[key] = (now, info)
        result[key] = info
    return result


def invalidate_git(path: str | None = None) -> None:
    if path is None:
        _GIT_CACHE.clear()
    else:
        _GIT_CACHE.pop(_norm_key(path), None)


def parse_git_branch_line(head: str) -> tuple[str, int, int, bool]:
    """Split `main...origin/main [ahead 1, behind 2]` into parts."""
    detached = head.startswith("HEAD")
    name = "" if detached else head.split("...")[0].strip()
    if name.startswith("No commits yet on "):
        name = name[len("No commits yet on "):]
    ahead = behind = 0
    match = re.search(r"ahead (\d+)", head)
    if match:
        ahead = int(match.group(1))
    match = re.search(r"behind (\d+)", head)
    if match:
        behind = int(match.group(1))
    return name, ahead, behind, detached


def git_changes(path: str) -> list[tuple[str, str]]:
    code, out = _git_run(path, ["status", "--porcelain=v1", "--untracked-files=normal"], 6.0)
    if code != 0:
        return []
    rows: list[tuple[str, str]] = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        status = line[:2].strip() or "?"
        name = line[3:].strip()
        if " -> " in name:
            name = name.split(" -> ", 1)[1]
        rows.append((status, name))
    return rows


def git_diff(path: str, rel: str, limit: int = 200_000) -> dict:
    """Unified diff for one file (staged or unstaged); untracked files show content."""
    target = Path(path) / rel
    flags = [git_path() or "git", "-C", path]
    best = ""
    for extra in ([], ["--cached"]):
        code, out = _git_run(path, ["diff", "--no-color", *extra, "--", rel], 15.0)
        if code == 0 and out.strip():
            best = out
            break
    if not best:
        if target.is_file():
            try:
                text = target.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            return {"diff": ("（新文件 / 无差异）\n" + text)[:limit], "untracked": True}
        return {"diff": "", "untracked": False}
    return {"diff": best[:limit], "untracked": False}


def git_log(path: str, limit: int = 12) -> list[tuple[str, str, str, str]]:
    """Recent commits as (short sha, date, subject, author)."""
    code, out = _git_run(
        path,
        ["log", f"-n{int(limit)}", "--date=short", "--pretty=format:%h%x1f%ad%x1f%s%x1f%an"],
        6.0,
    )
    if code != 0:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            rows.append((parts[0], parts[1], parts[2], parts[3]))
    return rows


def git_remote_url(path: str) -> str:
    code, out = _git_run(path, ["remote", "get-url", "origin"], 4.0)
    return out.strip().splitlines()[0].strip() if code == 0 and out.strip() else ""


def remote_web_url(remote: str) -> str:
    """Turn a git remote (ssh or https) into a browsable https URL."""
    remote = (remote or "").strip()
    if not remote:
        return ""
    had_scheme = "://" in remote
    if had_scheme:
        rest = remote.split("://", 1)[1]
        host_part, _, path = rest.split("@")[-1].partition("/")
        host = host_part.split(":")[0]
    else:
        host_part, _, path = remote.partition(":")
        host = host_part.split("@")[-1]
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if not host or "." not in host or not path:
        return ""
    return f"https://{host}/{path}"


def git_action(path: str, action: str) -> tuple[bool, str]:
    commands = {
        "fetch": ["fetch", "--all", "--prune"],
        "pull": ["pull", "--ff-only"],
        "push": ["push"],
        "init": ["init"],
    }
    args = commands.get(action)
    if args is None:
        return False, f"未知操作：{action}"
    code, out = _git_run(path, args, 60.0)
    return code == 0, out.strip()


def git_commit(path: str, message: str) -> tuple[bool, str]:
    if not message.strip():
        return False, "提交说明不能为空"
    code, out = _git_run(path, ["add", "-A"], 20.0)
    if code != 0:
        return False, out.strip()
    code, out = _git_run(path, ["commit", "-m", message.strip()], 60.0)
    return code == 0, out.strip()


def git_worktrees(path: str) -> list[tuple[str, str]]:
    """(worktree path, branch) pairs from `git worktree list --porcelain`."""
    code, out = _git_run(path, ["worktree", "list", "--porcelain"], 6.0)
    if code != 0:
        return []
    result: list[tuple[str, str]] = []
    current, branch = "", ""
    for line in out.splitlines():
        if line.startswith("worktree "):
            if current:
                result.append((current, branch))
            current, branch = line[9:].strip(), ""
        elif line.startswith("branch "):
            branch = line[7:].strip().replace("refs/heads/", "")
        elif not line.strip():
            if current:
                result.append((current, branch))
            current, branch = "", ""
    if current:
        result.append((current, branch))
    return result


def git_branches(path: str) -> list[str]:
    """Local branch names, current branch first."""
    code, out = _git_run(path, ["branch", "--format=%(refname:short)"], 6.0)
    if code != 0:
        return []
    names = [line.strip() for line in out.splitlines() if line.strip()]
    current = ""
    code, cur = _git_run(path, ["rev-parse", "--abbrev-ref", "HEAD"], 4.0)
    if code == 0:
        current = cur.strip().splitlines()[0].strip() if cur.strip() else ""
    if current in names:
        names.remove(current)
        names.insert(0, current)
    return names


def git_checkout(path: str, branch: str) -> tuple[bool, str]:
    branch = branch.strip()
    if not branch or branch.startswith("-"):
        return False, "分支名不合法"
    code, out = _git_run(path, ["checkout", branch], 30.0)
    return code == 0, out.strip()


def git_discard(path: str, rel: str) -> tuple[bool, str]:
    """Drop working-tree changes for one tracked file."""
    code, out = _git_run(path, ["status", "--porcelain=v1", "--", rel], 6.0)
    if code != 0:
        return False, out.strip()
    line = out.strip().splitlines()[0] if out.strip() else ""
    if line.startswith("??"):
        return False, "未跟踪文件不能丢弃，请手动删除"
    if not line:
        return False, "没有可丢弃的改动"
    code, out = _git_run(path, ["restore", "--staged", "--worktree", "--", rel], 15.0)
    if code != 0:
        code, out = _git_run(path, ["checkout", "--", rel], 15.0)
    return code == 0, out.strip()


def git_worktree_remove(path: str, worktree: str) -> tuple[bool, str]:
    """Remove a linked worktree (refuses when it still has uncommitted work)."""
    target = Path(worktree)
    if not target.is_absolute():
        return False, "工作树路径无效"
    code, out = _git_run(path, ["worktree", "list", "--porcelain"], 6.0)
    known = set()
    if code == 0:
        for line in out.splitlines():
            if not line.startswith("worktree "):
                continue
            try:
                known.add(str(Path(line[9:].strip()).resolve()))
            except OSError:
                continue
    resolved = str(target.resolve())
    if resolved not in known:
        return False, "不是该仓库的工作树"
    root = str(Path(path).resolve())
    if resolved == root:
        return False, "不能移除主仓库"
    code, out = _git_run(path, ["worktree", "remove", resolved], 30.0)
    return code == 0, out.strip()


def git_worktree_add(path: str, branch: str, base: str = "HEAD") -> tuple[bool, str]:
    """Create `<repo>@<branch>` next to the repo and check out a new branch."""
    branch = branch.strip()
    if not branch or any(ch in branch for ch in " \t~^:?*[\\/.."):
        return False, "分支名不合法"
    target = Path(path).parent / f"{Path(path).name}@{branch}"
    if target.exists():
        return False, f"目录已存在：{target}"
    code, out = _git_run(path, ["worktree", "add", "-b", branch, str(target), base], 60.0)
    if code != 0:
        return False, out.strip()
    return True, str(target)


