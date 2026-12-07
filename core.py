"""Data and launch helpers for the Pi Workspaces launcher."""

from __future__ import annotations

import csv
import ctypes
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

APP_NAME = "Pi Workspaces"
CREATE_NO_WINDOW = 0x08000000
AGENT_DIR = Path(os.environ.get("PI_CODING_AGENT_DIR") or (Path.home() / ".pi" / "agent"))
LOCAL = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
STATE_DIR = LOCAL / "pi-workspaces"
STATE_PATH = STATE_DIR / "state.json"
CACHE_PATH = STATE_DIR / "sessions-cache.json"
TAB_COLORS = ["#ff8fc7", "#7ee2b8", "#ffd479", "#7fd4ff", "#c9a7ff", "#ff9f7a"]

DEFAULT_STATE = {
    "workspaces": [],
    "hidden": [],
    "lastSelected": None,
    "openMode": "tab",
    "autoDiscover": True,
    "geometry": None,
}


def ensure_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data, pretty: bool = True) -> None:
    ensure_dirs()
    tmp = path.with_suffix(path.suffix + ".tmp")
    if pretty:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    else:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_state() -> dict:
    raw = load_json(STATE_PATH, {})
    state = dict(DEFAULT_STATE)
    if isinstance(raw, dict):
        state.update(raw)
    if not isinstance(state.get("workspaces"), list):
        state["workspaces"] = []
    if not isinstance(state.get("hidden"), list):
        state["hidden"] = []
    for ws in state["workspaces"]:
        if not isinstance(ws, dict) or not ws.get("path"):
            continue
        ws.setdefault("name", "")
        ws.setdefault("pinned", False)
        ws.setdefault("lastOpened", 0)
        ws.setdefault("added", 0)
    if state.get("openMode") not in ("tab", "window"):
        state["openMode"] = "tab"
    return state


def save_state(state: dict) -> None:
    save_json(STATE_PATH, state)


def norm_key(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.path.expanduser(path)))
    except Exception:
        return path.lower()


def parse_iso(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def pretty_time(ts: float) -> str:
    if not ts:
        return "未打开"
    delta = max(0, time.time() - ts)
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{int(delta // 60)} 分钟前"
    if delta < 86400:
        return f"{int(delta // 3600)} 小时前"
    if delta < 86400 * 7:
        return f"{int(delta // 86400)} 天前"
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def pretty_date(ts: float) -> str:
    if not ts:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def base_name(path: str) -> str:
    p = Path(path)
    if p.name:
        return p.name
    anchor = p.anchor.strip("\\/")
    if anchor:
        drive = anchor.rstrip(":")
        return f"{drive} 盘" if len(drive) == 1 else anchor
    return path


def short_path(path: str, limit: int = 46) -> str:
    if len(path) <= limit:
        return path
    keep = max(8, (limit - 1) // 2)
    return f"{path[:keep]}…{path[-keep:]}"


def extract_user_text(message: dict) -> str | None:
    content = message.get("content")
    text = ""
    has_image = False
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif block.get("type") == "image":
                has_image = True
        text = "\n".join(parts)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "[图片]" if has_image else None
    if text.startswith("[PLAN MODE ACTIVE]") or text.startswith("[EXECUTING PLAN"):
        return None
    return text


def parse_session(path: Path, st: os.stat_result) -> dict | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            header_line = fh.readline()
            if not header_line:
                return None
            header = json.loads(header_line)
            if header.get("type") != "session":
                return None
            cwd = header.get("cwd") or ""
            if not cwd:
                return None
            name = ""
            model = ""
            first_text = None
            messages = 0
            for line in fh:
                if '"type":"message"' not in line and '"type": "message"' not in line:
                    if '"session_info"' in line:
                        try:
                            item = json.loads(line)
                            if item.get("type") == "session_info" and item.get("name"):
                                name = str(item["name"]).strip()
                        except Exception:
                            pass
                    if '"model_change"' in line:
                        try:
                            item = json.loads(line)
                            if item.get("type") == "model_change" and item.get("modelId"):
                                model = str(item["modelId"])
                        except Exception:
                            pass
                    continue
                messages += 1
                if first_text is None and '"role":"user"' in line:
                    try:
                        item = json.loads(line)
                        msg = item.get("message") or {}
                        if msg.get("role") == "user" and not msg.get("fromHook") and not msg.get("customType"):
                            first_text = extract_user_text(msg)
                    except Exception:
                        pass
                if not model and '"role":"assistant"' in line:
                    try:
                        msg = (json.loads(line).get("message") or {})
                        if msg.get("role") == "assistant" and msg.get("model"):
                            model = str(msg["model"])
                    except Exception:
                        pass
            title = name or first_text or "未命名对话"
            title = re.sub(r"\s+", " ", title).strip()
            if len(title) > 96:
                title = title[:95] + "…"
            created = parse_iso(str(header.get("timestamp") or ""))
            return {
                "path": str(path),
                "id": str(header.get("id") or ""),
                "cwd": str(cwd),
                "title": title,
                "name": name,
                "model": model,
                "created": created,
                "updated": max(st.st_mtime, created),
                "messages": messages,
                "size": st.st_size,
            }
    except Exception:
        return None


@dataclass
class Session:
    path: str
    id: str
    cwd: str
    title: str
    name: str
    model: str
    created: float
    updated: float
    messages: int
    size: int

    @property
    def key(self) -> str:
        return norm_key(self.cwd)


def scan_sessions(agent_dir: Path = AGENT_DIR, use_cache: bool = True) -> list[Session]:
    sessions_dir = agent_dir / "sessions"
    if not sessions_dir.exists():
        return []
    cache = load_json(CACHE_PATH, {}) if use_cache else {}
    if not isinstance(cache, dict):
        cache = {}
    fresh: dict[str, dict] = {}
    result: list[Session] = []
    for path in sessions_dir.glob("*/*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        key = str(path)
        hit = cache.get(key)
        if (
            use_cache
            and isinstance(hit, dict)
            and hit.get("mtime_ns") == st.st_mtime_ns
            and hit.get("size") == st.st_size
            and isinstance(hit.get("data"), dict)
        ):
            data = hit["data"]
        else:
            data = parse_session(path, st)
        if not data:
            continue
        fresh[key] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size, "data": data}
        try:
            result.append(Session(**data))
        except TypeError:
            continue
    if use_cache:
        save_json(CACHE_PATH, fresh, pretty=False)
    result.sort(key=lambda s: s.updated, reverse=True)
    return result


def load_cached_sessions() -> list[Session]:
    """Fast startup view from the last scan; a background scan replaces it."""
    cache = load_json(CACHE_PATH, {})
    if not isinstance(cache, dict):
        return []
    result: list[Session] = []
    for record in cache.values():
        data = record.get("data") if isinstance(record, dict) else None
        if not isinstance(data, dict):
            continue
        try:
            result.append(Session(**data))
        except TypeError:
            continue
    result.sort(key=lambda s: s.updated, reverse=True)
    return result


@dataclass
class Workspace:
    key: str
    path: str
    name: str
    custom_name: str
    pinned: bool
    last_opened: float
    added: float
    exists: bool
    sessions: list[Session] = field(default_factory=list)

    @property
    def last_used(self) -> float:
        latest = max((s.updated for s in self.sessions), default=0.0)
        return max(self.last_opened, latest)


def discover_workspaces(state: dict, sessions: list[Session]) -> tuple[list[Workspace], int]:
    by_key: dict[str, dict] = {}
    hidden = {norm_key(p) for p in state.get("hidden", []) if isinstance(p, str)}
    for ws in state.get("workspaces", []):
        path = str(ws.get("path") or "")
        if not path:
            continue
        key = norm_key(path)
        by_key[key] = {
            "path": path,
            "name": str(ws.get("name") or ""),
            "pinned": bool(ws.get("pinned")),
            "lastOpened": float(ws.get("lastOpened") or 0),
            "added": float(ws.get("added") or 0),
        }

    discovered: dict[str, dict] = {}
    for session in sessions:
        key = session.key
        current = discovered.get(key)
        if current is None or session.updated > current["updated"]:
            discovered[key] = {"path": session.cwd, "updated": session.updated}

    added = 0
    if state.get("autoDiscover", True):
        for key, item in discovered.items():
            if key in by_key or key in hidden:
                continue
            entry = {
                "path": item["path"],
                "name": "",
                "pinned": False,
                "lastOpened": item["updated"],
                "added": time.time(),
            }
            by_key[key] = entry
            state.setdefault("workspaces", []).append(entry)
            added += 1

    grouped: dict[str, list[Session]] = {}
    for session in sessions:
        grouped.setdefault(session.key, []).append(session)

    workspaces: list[Workspace] = []
    for key, data in by_key.items():
        ws_sessions = sorted(grouped.get(key, []), key=lambda s: s.updated, reverse=True)
        workspaces.append(
            Workspace(
                key=key,
                path=data["path"],
                name="",
                custom_name=data["name"],
                pinned=data["pinned"],
                last_opened=data["lastOpened"],
                added=data["added"],
                exists=Path(data["path"]).exists(),
                sessions=ws_sessions,
            )
        )

    name_counts: dict[str, int] = {}
    for ws in workspaces:
        if ws.custom_name:
            continue
        base = base_name(ws.path)
        name_counts[base.lower()] = name_counts.get(base.lower(), 0) + 1
    for ws in workspaces:
        if ws.custom_name:
            ws.name = ws.custom_name
            continue
        base = base_name(ws.path)
        if name_counts.get(base.lower(), 0) > 1:
            parent = Path(ws.path).parent.name
            if parent:
                base = f"{parent}/{base}"
        ws.name = base

    workspaces.sort(key=lambda w: (not w.pinned, -w.last_used, w.name.lower()))
    return workspaces, added


def desktop_dir() -> Path:
    candidates = []
    for env in ("OneDrive", "OneDriveConsumer", "USERPROFILE"):
        root = os.environ.get(env)
        if root:
            candidates.append(Path(root) / "Desktop")
    candidates.append(Path.home() / "Desktop")
    for path in candidates:
        if path.is_dir():
            return path
    return Path.home()


def ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def wt_path() -> str | None:
    found = shutil.which("wt") or shutil.which("wt.exe")
    if found:
        return found
    alias = LOCAL / "Microsoft" / "WindowsApps" / "wt.exe"
    return str(alias) if alias.exists() else None


def workspace_color(name: str) -> str:
    total = sum(ord(ch) for ch in name)
    return TAB_COLORS[total % len(TAB_COLORS)]


def build_pi_command(session_path: str | None = None, name: str | None = None) -> str:
    parts = ["pi"]
    if name:
        parts += ["--name", ps_quote(name)]
    if session_path:
        parts += ["--session", ps_quote(session_path)]
    return " ".join(parts)


def build_wt_args(workdir: str, session_path: str | None, mode: str = "tab", name: str | None = None) -> list[str]:
    wt = wt_path()
    if not wt:
        raise RuntimeError("找不到 Windows Terminal（wt.exe）")
    target = "-w", "0" if mode == "tab" else "-1"
    args = [
        wt,
        target[0],
        target[1],
        "nt",
        "-d",
        workdir,
        "--tabColor",
        workspace_color(Path(workdir).name or workdir),
        "pwsh.exe",
        "-NoLogo",
        "-NoExit",
        "-Command",
        build_pi_command(session_path, name),
    ]
    return args


def launch(workdir: str, session_path: str | None = None, mode: str = "tab", name: str | None = None) -> int:
    path = Path(workdir)
    if not path.exists():
        raise FileNotFoundError(f"工作区不存在：{workdir}")
    args = build_wt_args(str(path), session_path, mode, name)
    proc = subprocess.Popen(
        args,
        cwd=str(path),
        creationflags=CREATE_NO_WINDOW,
        close_fds=True,
    )
    return proc.pid


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" .")
    return cleaned or "workspace"


def create_shortcut(target: str, args: str, workdir: str, name: str, icon: str | None, folder: Path | None = None) -> Path:
    dest = (folder or desktop_dir()) / f"{safe_filename(name)}.lnk"
    icon_line = f"$s.IconLocation={ps_quote(icon)}; " if icon else ""
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(" + ps_quote(str(dest)) + "); "
        f"$s.TargetPath={ps_quote(target)}; "
        f"$s.Arguments={ps_quote(args)}; "
        f"$s.WorkingDirectory={ps_quote(workdir)}; "
        f"{icon_line}"
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=CREATE_NO_WINDOW,
    )
    if proc.returncode != 0 or not dest.exists():
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"创建快捷方式失败：{detail or '未知错误'}")
    return dest


def create_workspace_shortcut(workspace: Workspace, icon: str | None) -> Path:
    wt = wt_path()
    if not wt:
        raise RuntimeError("找不到 Windows Terminal")
    args = (
        f'-w -1 nt -d "{workspace.path}" '
        f'--tabColor "{workspace_color(workspace.name)}" '
        "pwsh.exe -NoLogo -NoExit -Command pi"
    )
    return create_shortcut(wt, args, workspace.path, f"Pi - {workspace.name}", icon)


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def recycle_file(path: Path) -> None:
    """Move a file to the Recycle Bin instead of deleting it permanently."""
    source = str(Path(path).resolve()) + "\0\0"
    flags = 0x40 | 0x10 | 0x04 | 0x400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = _SHFILEOPSTRUCTW(None, 3, source, None, flags, False, None, None)
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0:
        raise OSError(f"SHFileOperation 失败：{result}")
    if Path(path).exists():
        raise OSError("文件仍在原位置，删除未完成")


def create_launcher_shortcut(app_path: Path, icon: str | None) -> Path:
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    target = str(pythonw if pythonw.exists() else python)
    args = f'"{app_path}"'
    return create_shortcut(target, args, str(app_path.parent), "Pi Workspaces", icon)


def pi_process_stats() -> tuple[int, float] | None:
    wmic = shutil.which("wmic")
    if not wmic:
        return None
    try:
        proc = subprocess.run(
            [wmic, "process", "where", "name='node.exe'", "get", "ProcessId,WorkingSetSize,CommandLine", "/format:csv"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
        count = 0
        total = 0
        for row in csv.reader(io.StringIO(proc.stdout)):
            if len(row) < 4:
                continue
            command, pid, memory = row[1], row[2], row[3]
            if "pi-coding-agent" not in command:
                continue
            try:
                total += int(memory)
                count += 1
            except ValueError:
                continue
        return count, total / (1024 * 1024)
    except Exception:
        return None


def selftest() -> None:
    state = load_state()
    sessions = scan_sessions()
    workspaces, added = discover_workspaces(state, sessions)
    print(f"sessions={len(sessions)} workspaces={len(workspaces)} new={added}")
    for ws in workspaces[:10]:
        print(f"- {ws.name}: {len(ws.sessions)} sessions  {ws.path}")
    if sessions:
        print("latest:", sessions[0].title, "|", sessions[0].model or "?", "|", pretty_date(sessions[0].updated))
    print("pi:", pi_process_stats())


if __name__ == "__main__":
    selftest()
