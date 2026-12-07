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
from datetime import date, datetime
from pathlib import Path

APP_NAME = "Pi Workspaces"
CREATE_NO_WINDOW = 0x08000000
AGENT_DIR = Path(os.environ.get("PI_CODING_AGENT_DIR") or (Path.home() / ".pi" / "agent"))
LOCAL = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
STATE_DIR = LOCAL / "pi-workspaces"
STATE_PATH = STATE_DIR / "state.json"
CACHE_PATH = STATE_DIR / "sessions-cache.json"
TAB_COLORS = ["#ff8fc7", "#7ee2b8", "#ffd479", "#7fd4ff", "#c9a7ff", "#ff9f7a"]
_JSON_TEXT: dict[Path, str] = {}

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
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        _JSON_TEXT[path] = text
        return data
    except Exception:
        return default


def save_json(path: Path, data, pretty: bool = True) -> None:
    if pretty:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    else:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if _JSON_TEXT.get(path) == text and path.exists():
        return
    ensure_dirs()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    _JSON_TEXT[path] = text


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


def pretty_when(ts: float) -> str:
    if not ts:
        return "—"
    then = time.localtime(ts)
    days = (date.today() - date.fromtimestamp(ts)).days
    if days <= 0:
        return time.strftime("今天 %H:%M", then)
    if days == 1:
        return time.strftime("昨天 %H:%M", then)
    if days < 7:
        return f"{days} 天前"
    return time.strftime("%Y-%m-%d", then)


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
    if use_cache and fresh != cache:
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


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", ctypes.c_void_p),
    ]


_PROC_API = None
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x00000002


def _process_api():
    global _PROC_API
    if _PROC_API is not None:
        return _PROC_API
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long
    _PROC_API = (k32, psapi, ntdll)
    return _PROC_API


def _command_line(k32, ntdll, handle) -> str:
    size = 8192
    buf = ctypes.create_string_buffer(size)
    needed = wintypes.ULONG()
    if ntdll.NtQueryInformationProcess(handle, 60, buf, size, ctypes.byref(needed)) != 0:
        return ""
    if needed.value < ctypes.sizeof(_UNICODE_STRING) or needed.value > size:
        return ""
    text = _UNICODE_STRING.from_buffer_copy(buf)
    offset = int(text.Buffer or 0) - ctypes.addressof(buf)
    if text.Length <= 0 or offset < 0 or offset + text.Length > size:
        return ""
    return buf.raw[offset:offset + text.Length].decode("utf-16-le", "replace")


def _pi_process_stats_ctypes() -> tuple[int, float] | None:
    k32, psapi, ntdll = _process_api()
    snapshot = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return None
    count = 0
    total = 0
    entry = _PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
    try:
        more = k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower() == "node.exe":
                handle = k32.OpenProcess(
                    _PROCESS_QUERY_LIMITED_INFORMATION,
                    False,
                    entry.th32ProcessID,
                )
                if handle:
                    try:
                        if "pi-coding-agent" in _command_line(k32, ntdll, handle):
                            memory = _PROCESS_MEMORY_COUNTERS_EX()
                            memory.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
                            if psapi.GetProcessMemoryInfo(
                                handle, ctypes.byref(memory), memory.cb
                            ):
                                count += 1
                                total += int(memory.WorkingSetSize)
                    finally:
                        k32.CloseHandle(handle)
            more = k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snapshot)
    return count, total / (1024 * 1024)


def _pi_process_stats_wmic() -> tuple[int, float] | None:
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


def pi_process_stats() -> tuple[int, float] | None:
    """Running pi processes and their working set; Win32 API avoids spawning wmic."""
    if sys.platform.startswith("win"):
        try:
            stats = _pi_process_stats_ctypes()
        except Exception:
            stats = None
        if stats is not None:
            return stats
    return _pi_process_stats_wmic()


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
