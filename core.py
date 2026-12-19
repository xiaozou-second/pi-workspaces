"""Data and launch helpers for the Pi Workspaces launcher."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
import urllib.parse
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cached_property
from pathlib import Path

APP_NAME = "Pi Workspaces"
APP_VERSION = "1.6.0"
IS_WIN = sys.platform.startswith("win")
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
AGENT_DIR = Path(os.environ.get("PI_CODING_AGENT_DIR") or (Path.home() / ".pi" / "agent"))
XDG_DATA = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
LOCAL = Path(os.environ.get("LOCALAPPDATA") or XDG_DATA)
STATE_DIR = LOCAL / "pi-workspaces"
STATE_PATH = STATE_DIR / "state.json"
CACHE_PATH = STATE_DIR / "sessions-cache.json"
TAB_COLORS = ["#ff8fc7", "#7ee2b8", "#ffd479", "#7fd4ff", "#c9a7ff", "#ff9f7a"]
_JSON_TEXT: dict[Path, str] = {}
_PI_PATH: str | None = None
_WT_PATH: str | None = None
_PWSH_PATH: str | None = None
_TERMINAL_PATH: str | None = None
_KIND_CACHE: dict[str, str] = {}
_SCAN_CACHE: dict | None = None

DEFAULT_STATE = {
    "workspaces": [],
    "hidden": [],
    "lastSelected": None,
    "openMode": "tab",
    "autoDiscover": True,
    "searchAll": False,
    "searchScope": "ws",
    "favorites": [],
    "aliases": {},
    "autoClean": {"enabled": False, "days": 30, "mode": "archive", "lastRun": 0},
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
    if not isinstance(state.get("favorites"), list):
        state["favorites"] = []
    if not isinstance(state.get("aliases"), dict):
        state["aliases"] = {}
    if state.get("searchScope") not in ("ws", "all", "fav"):
        state["searchScope"] = "all" if state.get("searchAll") else "ws"
    clean = state.get("autoClean")
    if not isinstance(clean, dict):
        clean = {}
    clean.setdefault("enabled", False)
    try:
        clean["days"] = max(1, int(clean.get("days") or 30))
    except (TypeError, ValueError):
        clean["days"] = 30
    if clean.get("mode") not in ("archive", "trash"):
        clean["mode"] = "archive"
    clean["lastRun"] = float(clean.get("lastRun") or 0)
    state["autoClean"] = clean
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


def workspace_initial(name: str) -> str:
    """One-letter avatar text; names starting with dots keep their first letter."""
    for ch in name.strip().lstrip(".\\/_ "):
        if ch.isalnum():
            return ch.upper()
    return "π"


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


_PARSE_WINDOW = 65536
_MSG_COMPACT = b'\n{"type":"message"'
_MSG_SPACED = b'\n{"type": "message"'


def _line_at(raw: bytes, pos: int) -> bytes:
    start = raw.rfind(b"\n", 0, pos) + 1
    end = raw.find(b"\n", pos)
    return raw[start:] if end < 0 else raw[start:end]


def _typed_line(raw: bytes, needle: bytes, kind: str, last: bool = False) -> dict | None:
    """Find a JSONL record by key near the head/tail, avoiding a full scan."""
    if last:
        tail = raw[-_PARSE_WINDOW:]
        pos = tail.rfind(needle)
        if pos >= 0:
            pos += len(raw) - len(tail)
        else:
            head = raw[:_PARSE_WINDOW]
            pos = head.rfind(needle)
            if pos < 0:
                pos = raw.rfind(needle)
    else:
        pos = raw.find(needle)
    seen = 0
    while pos >= 0 and seen < 8:
        try:
            item = json.loads(_line_at(raw, pos))
            if isinstance(item, dict) and item.get("type") == kind:
                return item
        except Exception:
            pass
        seen += 1
        pos = raw.rfind(needle, 0, pos) if last else raw.find(needle, pos + 1)
    return None


def parse_session(path: Path, st: os.stat_result) -> dict | None:
    """Parse one JSONL session from bytes.

    Reading the file once and counting type prefixes in C is ~1.6x faster
    than iterating 73 MB of text line by line, and the title/model/name are
    found by reading only the first/last lines instead of decoding everything.
    """
    try:
        raw = path.read_bytes()
        if not raw:
            return None
        newline = raw.find(b"\n")
        header_line = raw if newline < 0 else raw[:newline]
        header = json.loads(header_line)
        if header.get("type") != "session":
            return None
        cwd = header.get("cwd") or ""
        if not cwd:
            return None

        head = raw[:_PARSE_WINDOW]
        spaced = _MSG_SPACED in head
        compact = _MSG_COMPACT in head
        if spaced and not compact:
            messages = raw.count(_MSG_SPACED)
        elif compact and not spaced:
            messages = raw.count(_MSG_COMPACT)
        else:
            messages = raw.count(_MSG_COMPACT) + raw.count(_MSG_SPACED)

        name = ""
        info = _typed_line(raw, b'"session_info"', "session_info", last=True)
        if info and info.get("name"):
            name = str(info["name"]).strip()
        model = ""
        change = _typed_line(raw, b'"model_change"', "model_change", last=True)
        if change and change.get("modelId"):
            model = str(change["modelId"])

        first_text = None
        pos = newline if newline >= 0 else len(raw)
        budget = 0
        while pos >= 0 and budget < 2048 and (first_text is None or not model):
            nxt = raw.find(b"\n", pos + 1)
            line = raw[pos + 1:] if nxt < 0 else raw[pos + 1:nxt]
            budget += 1
            if line.startswith(b'{"type":"message"') or line.startswith(b'{"type": "message"'):
                head = line[:320]
                if first_text is None and (
                    b'"role":"user"' in head or b'"role": "user"' in head
                ):
                    try:
                        msg = json.loads(line).get("message") or {}
                        if msg.get("role") == "user" and not msg.get("fromHook") and not msg.get("customType"):
                            first_text = extract_user_text(msg)
                    except Exception:
                        pass
                if not model and (
                    b'"role":"assistant"' in head or b'"role": "assistant"' in head
                ):
                    try:
                        msg = json.loads(line).get("message") or {}
                        if msg.get("role") == "assistant" and msg.get("model"):
                            model = str(msg["model"])
                    except Exception:
                        pass
            pos = nxt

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

    @cached_property
    def key(self) -> str:
        return norm_key(self.cwd)

    @cached_property
    def blob(self) -> str:
        """Lowercased haystack for title/model search."""
        return f"{self.title}\n{self.name}\n{self.model}".lower()


def _session_files(sessions_dir: Path):
    """Yield (path, stat) for `sessions/<folder>/*.jsonl` with one scandir each.

    scandir fills DirEntry.stat() from the directory listing on Windows, so an
    unchanged scan costs ~6x less than glob() + Path.stat() per file.
    """
    try:
        subdirs = os.scandir(sessions_dir)
    except OSError:
        return
    with subdirs:
        for sub in subdirs:
            try:
                if not sub.is_dir():
                    continue
            except OSError:
                continue
            try:
                entries = os.scandir(sub.path)
            except OSError:
                continue
            with entries:
                for entry in entries:
                    if not entry.name.endswith(".jsonl"):
                        continue
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    yield Path(entry.path), st


def _scan_cache() -> dict:
    """Parsed session cache, kept in memory so scans skip re-reading the file."""
    global _SCAN_CACHE
    if _SCAN_CACHE is None:
        raw = load_json(CACHE_PATH, {})
        _SCAN_CACHE = raw if isinstance(raw, dict) else {}
    return _SCAN_CACHE


def scan_sessions(agent_dir: Path = AGENT_DIR, use_cache: bool = True) -> list[Session]:
    global _SCAN_CACHE
    sessions_dir = agent_dir / "sessions"
    if not sessions_dir.exists():
        return []
    cache = _scan_cache() if use_cache else {}
    fresh: dict[str, dict] = {}
    result: list[Session] = []
    for path, st in _session_files(sessions_dir):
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
        _SCAN_CACHE = fresh
    result.sort(key=lambda s: s.updated, reverse=True)
    return result


def load_cached_sessions() -> list[Session]:
    """Fast startup view from the last scan; a background scan replaces it."""
    cache = _scan_cache()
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


def existing_paths(paths) -> dict[str, bool]:
    """Check folders in the scan worker; keys match Workspace.key."""
    found: dict[str, bool] = {}
    for path in paths:
        if not path:
            continue
        key = norm_key(str(path))
        if key in found:
            continue
        try:
            found[key] = Path(path).exists()
        except OSError:
            found[key] = False
    return found


def discover_workspaces(
    state: dict,
    sessions: list[Session],
    exists: dict[str, bool] | None = None,
) -> tuple[list[Workspace], int]:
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
        # `sessions` arrives newest-first, so each group stays ordered without
        # the per-workspace sort the old code did.
        grouped.setdefault(session.key, []).append(session)

    workspaces: list[Workspace] = []
    for key, data in by_key.items():
        ws_sessions = grouped.get(key, [])
        workspaces.append(
            Workspace(
                key=key,
                path=data["path"],
                name="",
                custom_name=data["name"],
                pinned=data["pinned"],
                last_opened=data["lastOpened"],
                added=data["added"],
                exists=(
                    exists.get(key, True) if exists is not None
                    else Path(data["path"]).exists()
                ),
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


def _run_picker(args: list[str]) -> tuple[bool, str | None]:
    """Run a native folder picker; (False, None) means it is not available."""
    try:
        proc = subprocess.run(args, capture_output=True, text=True, errors="replace")
    except OSError:
        return False, None
    if proc.returncode == 0:
        return True, proc.stdout.strip() or None
    if proc.returncode == 1:
        return True, None
    return False, None


def pick_directory(initial: str, title: str) -> tuple[bool, str | None]:
    """Native folder chooser; (False, None) tells the caller to use tkinter."""
    if IS_WIN:
        return False, None
    start = Path(initial).expanduser()
    if not start.is_dir():
        start = Path.home()
    start_arg = str(start).rstrip(os.sep) + os.sep
    pickers = (
        ("zenity", ["--file-selection", "--directory", "--modal",
                    f"--title={title}", f"--filename={start_arg}"]),
        ("yad", ["--file", "--directory", "--modal",
                 f"--title={title}", f"--filename={start_arg}"]),
        ("kdialog", ["--getexistingdirectory", str(start), "--title", title]),
    )
    for tool, extra in pickers:
        found = shutil.which(tool)
        if not found:
            continue
        handled, path = _run_picker([found, *extra])
        if handled:
            return True, path
    return False, None


def desktop_dir() -> Path:
    if IS_WIN:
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
    candidates = []
    xdg = os.environ.get("XDG_DESKTOP_DIR")
    if xdg:
        candidates.append(Path(xdg))
    user_dirs = Path.home() / ".config" / "user-dirs.dirs"
    try:
        for line in user_dirs.read_text(encoding="utf-8").splitlines():
            if line.startswith("XDG_DESKTOP_DIR="):
                raw = line.split("=", 1)[1].strip().strip('"')
                candidates.append(Path(raw.replace("$HOME", str(Path.home()))))
    except OSError:
        pass
    candidates += [Path.home() / "桌面", Path.home() / "Desktop"]
    for path in candidates:
        if path.is_dir():
            return path
    return Path.home()


def ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sh_quote(value: str) -> str:
    return shlex.quote(value)


def wt_path() -> str | None:
    global _WT_PATH
    if _WT_PATH:
        return _WT_PATH
    # Unpackaged install skips the MSIX alias, which fails with WinError -1058406399
    # when the Store package has no usable license.
    hits = list((LOCAL / "Programs" / "WindowsTerminal").glob("*/wt.exe"))
    if hits:
        _WT_PATH = str(max(hits, key=lambda hit: hit.stat().st_mtime))
        return _WT_PATH
    found = shutil.which("wt") or shutil.which("wt.exe")
    if not found:
        alias = LOCAL / "Microsoft" / "WindowsApps" / "wt.exe"
        found = str(alias) if alias.exists() else None
    _WT_PATH = found
    return found


def pwsh_path() -> str:
    """Resolve pwsh so stale-env callers (WT server, shortcuts) still find it."""
    global _PWSH_PATH
    if _PWSH_PATH:
        return _PWSH_PATH
    found = shutil.which("pwsh") or shutil.which("pwsh.exe")
    if not found:
        program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        for path in (
            LOCAL / "Programs" / "PowerShell" / "7" / "pwsh.exe",
            program_files / "PowerShell" / "7" / "pwsh.exe",
            program_files / "PowerShell" / "7-preview" / "pwsh.exe",
        ):
            if path.is_file():
                found = str(path)
                break
    _PWSH_PATH = found or "pwsh.exe"
    return _PWSH_PATH


def workspace_color(name: str) -> str:
    total = sum(ord(ch) for ch in name)
    return TAB_COLORS[total % len(TAB_COLORS)]


def quote(value: str) -> str:
    return ps_quote(value) if IS_WIN else sh_quote(value)


def pi_path() -> str:
    """Resolve pi so GUI-launched shortcuts do not need the shell PATH."""
    global _PI_PATH
    if _PI_PATH:
        return _PI_PATH
    found = shutil.which("pi")
    if not found:
        for pattern in (
            ".config/nvm/versions/node/*/bin/pi",
            ".nvm/versions/node/*/bin/pi",
            ".local/bin/pi",
        ):
            hits = list(Path.home().glob(pattern))
            if hits:
                found = str(max(hits, key=lambda hit: hit.stat().st_mtime))
                break
    if not found:
        for path in (Path("/usr/local/bin/pi"), Path("/usr/bin/pi")):
            if path.exists():
                found = str(path)
                break
    _PI_PATH = found or "pi"
    return _PI_PATH


def build_pi_command(session_path: str | None = None, name: str | None = None) -> str:
    parts = ["pi"] if IS_WIN else [sh_quote(pi_path())]
    if name:
        parts += ["--name", quote(name)]
    if session_path:
        parts += ["--session", quote(session_path)]
    return " ".join(parts)


TERMINALS = (
    "xfce4-terminal",
    "konsole",
    "gnome-terminal",
    "tilix",
    "mate-terminal",
    "kitty",
    "alacritty",
    "wezterm",
    "xterm",
)


def _existing_tool(value: str | None) -> str | None:
    if not value:
        return None
    found = shutil.which(value)
    if found:
        return found
    candidate = Path(value).expanduser()
    return str(candidate) if candidate.is_file() else None


def _xfce_default_terminal() -> str | None:
    conf = Path.home() / ".config" / "xfce4" / "helpers.rc"
    try:
        for line in conf.read_text(encoding="utf-8").splitlines():
            if line.startswith("TerminalEmulator="):
                return _existing_tool(line.split("=", 1)[1].strip())
    except OSError:
        pass
    return None


def _gsettings_default_terminal() -> str | None:
    gsettings = shutil.which("gsettings")
    if not gsettings:
        return None
    try:
        proc = subprocess.run(
            [gsettings, "get", "org.gnome.desktop.default-applications.terminal", "exec"],
            capture_output=True, text=True, timeout=3,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    return _existing_tool(proc.stdout.strip().strip("'"))


def _kde_default_terminal() -> str | None:
    for tool in ("kreadconfig6", "kreadconfig5"):
        reader = shutil.which(tool)
        if not reader:
            continue
        try:
            proc = subprocess.run(
                [reader, "--group", "General", "--key", "TerminalApplication", "--file", "kdeglobals"],
                capture_output=True, text=True, timeout=3,
            )
        except Exception:
            continue
        if proc.returncode == 0:
            found = _existing_tool(proc.stdout.strip())
            if found:
                return found
    return None


def _link_names(path: str) -> list[str]:
    names = []
    current = Path(os.path.abspath(path))
    for _ in range(10):
        names.append(current.name)
        try:
            if not current.is_symlink():
                break
            target = current.readlink()
        except OSError:
            break
        current = target if target.is_absolute() else current.parent / target
    return names


def terminal_kind(path: str) -> str:
    """Map wrappers and symlinks (x-terminal-emulator) back to a known terminal."""
    cached = _KIND_CACHE.get(path)
    if cached:
        return cached
    kind = Path(path).name
    for name in _link_names(path):
        base = name.replace(".wrapper", "")
        if base in TERMINALS:
            kind = base
            break
    _KIND_CACHE[path] = kind
    return kind


def _xfce_terminal_running() -> bool:
    """--tab with no open window creates an extra empty tab, so detect windows."""
    root = Path("/proc")
    if not root.is_dir():
        return bool(shutil.which("pgrep") and subprocess.run(
            ["pgrep", "-x", "xfce4-terminal"], capture_output=True
        ).returncode == 0)
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            state = (entry / "stat").read_text(encoding="utf-8", errors="replace").split()[2]
        except (OSError, IndexError):
            continue
        if comm == "xfce4-terminal" and state != "Z":
            return True
    return False


def terminal_path() -> str | None:
    """$TERMINAL, then the desktop default, then the first installed terminal."""
    global _TERMINAL_PATH
    if _TERMINAL_PATH:
        return _TERMINAL_PATH
    env = _existing_tool(os.environ.get("TERMINAL"))
    if env:
        _TERMINAL_PATH = env
        return env
    if not IS_WIN:
        for detect in (_xfce_default_terminal, _gsettings_default_terminal, _kde_default_terminal):
            found = detect()
            if found:
                _TERMINAL_PATH = found
                return found
        found = _existing_tool("x-terminal-emulator")
        if found:
            _TERMINAL_PATH = found
            return found
    for name in TERMINALS:
        found = shutil.which(name)
        if found:
            _TERMINAL_PATH = found
            return found
    return None


def _terminal_argv(term: str, workdir: str, title: str, command: list[str],
                   mode: str = "tab") -> list[str]:
    """Wrap a command in the right flags for each supported terminal emulator."""
    exe = terminal_kind(term)
    if exe.startswith("xfce4-terminal"):
        tab = mode == "tab" and _xfce_terminal_running()
        return [term, "--tab" if tab else "--window",
                f"--working-directory={workdir}", f"--title={title}", "-x", *command]
    if exe == "gnome-terminal":
        return [term, "--tab" if mode == "tab" else "--window",
                f"--working-directory={workdir}", "--title", title, "--", *command]
    if exe == "konsole":
        return [term, "--new-tab" if mode == "tab" else "--new-window",
                "--workdir", workdir, "-p", f"tabtitle={title}", "-e", *command]
    if exe == "tilix":
        return [term, "--tab" if mode == "tab" else "--window",
                f"--working-directory={workdir}", "--title", title, "-e", *command]
    if exe == "mate-terminal":
        return [term, "--tab" if mode == "tab" else "--window",
                f"--working-directory={workdir}", f"--title={title}", "-x", *command]
    if exe == "kitty":
        return [term, "--directory", workdir, "-T", title, *command]
    if exe == "alacritty":
        return [term, "--working-directory", workdir, "--title", title, "-e", *command]
    if exe == "wezterm":
        return [term, "start", "--cwd", workdir, "--", *command]
    return [term, "-e", *command]


def build_terminal_args(
    workdir: str,
    session_path: str | None,
    mode: str = "tab",
    name: str | None = None,
) -> list[str]:
    """Terminal emulator argv for POSIX; tabs fall back to windows where unsupported."""
    term = terminal_path()
    if not term:
        raise RuntimeError("找不到终端模拟器（试试安装 xfce4-terminal 或 xterm）")
    pi_args = [pi_path()]
    if name:
        pi_args += ["--name", name]
    if session_path:
        pi_args += ["--session", session_path]
    title = f"Pi · {Path(workdir).name or workdir}"
    return _terminal_argv(term, workdir, title, pi_args, mode)


def open_shell(workdir: str) -> None:
    """Open a plain shell (no pi) in the workspace directory."""
    path = Path(workdir)
    if not path.exists():
        raise FileNotFoundError(f"目录不存在：{workdir}")
    title = f"终端 · {path.name or workdir}"
    if IS_WIN:
        wt = wt_path()
        shell = pwsh_path()
        if wt:
            args = [wt, "-w", "-1", "nt", "-d", str(path),
                    "--title", title, shell, "-NoLogo"]
        else:
            args = [os.environ.get("COMSPEC", "cmd.exe"), "/c", "start", "",
                    shell, "-NoLogo"]
        subprocess.Popen(
            args, cwd=str(path), close_fds=True, creationflags=CREATE_NO_WINDOW,
        )
        return
    term = terminal_path()
    if not term:
        raise RuntimeError("找不到终端模拟器")
    shell = os.environ.get("SHELL") or "/bin/sh"
    args = _terminal_argv(term, str(path), title, [shell], "window")
    subprocess.Popen(
        args, cwd=str(path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, start_new_session=True,
    )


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
        pwsh_path(),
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
    args = (
        build_wt_args(str(path), session_path, mode, name)
        if IS_WIN
        else build_terminal_args(str(path), session_path, mode, name)
    )
    quiet = {}
    if not IS_WIN:
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    proc = subprocess.Popen(
        args,
        cwd=str(path),
        creationflags=CREATE_NO_WINDOW,
        close_fds=True,
        start_new_session=not IS_WIN,
        **quiet,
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


def _linux_icon(icon: str | None) -> str | None:
    if not icon:
        return None
    path = Path(icon).resolve()
    if path.suffix.lower() == ".ico":
        png = path.with_suffix(".png")
        if png.exists():
            path = png
    return str(path)


def desktop_quote(value: str) -> str:
    """Quote one Exec argument per the FreeDesktop desktop-entry spec."""
    value = value.replace("%", "%%")
    if value and re.fullmatch(r"[A-Za-z0-9_./:=+@,-]+", value):
        return value
    escaped = re.sub(r'([\\"`$])', r"\\\1", value)
    return f'"{escaped}"'


def create_desktop_entry(
    name: str,
    argv: list[str],
    workdir: str,
    icon: str | None,
    terminal: bool = False,
) -> Path:
    """Write a FreeDesktop .desktop launcher to the desktop folder."""
    dest = desktop_dir() / f"{safe_filename(name)}.desktop"
    icon_line = f"Icon={icon}\n" if icon else ""
    body = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        f"Exec={' '.join(desktop_quote(part) for part in argv)}\n"
        f"Path={workdir}\n"
        f"{icon_line}"
        f"Terminal={'true' if terminal else 'false'}\n"
        "Categories=Development;\n"
    )
    dest.write_text(body, encoding="utf-8")
    dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    gio = shutil.which("gio")
    if gio:
        try:
            subprocess.run(
                [gio, "set", str(dest), "metadata::trusted", "true"],
                capture_output=True, timeout=5,
            )
        except Exception:
            pass
    return dest


def create_workspace_shortcut(workspace: Workspace, icon: str | None) -> Path:
    if not IS_WIN:
        argv = build_terminal_args(workspace.path, None, "window", None)
        return create_desktop_entry(
            f"Pi - {workspace.name}", argv, workspace.path, _linux_icon(icon)
        )
    wt = wt_path()
    if not wt:
        raise RuntimeError("找不到 Windows Terminal")
    pwsh = pwsh_path()
    if " " in pwsh:
        pwsh = f'"{pwsh}"'
    args = (
        f'-w -1 nt -d "{workspace.path}" '
        f'--tabColor "{workspace_color(workspace.name)}" '
        f"{pwsh} -NoLogo -NoExit -Command pi"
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


def _trash_file(path: Path) -> None:
    """Move to the FreeDesktop trash; gio also updates metadata and caches."""
    source = Path(path).resolve()
    gio = shutil.which("gio")
    if gio:
        try:
            proc = subprocess.run(
                [gio, "trash", str(source)], capture_output=True, text=True, timeout=15
            )
            if proc.returncode == 0 and not source.exists():
                return
        except Exception:
            pass
    files = XDG_DATA / "Trash" / "files"
    info = XDG_DATA / "Trash" / "info"
    files.mkdir(parents=True, exist_ok=True)
    info.mkdir(parents=True, exist_ok=True)
    dest = files / source.name
    counter = 1
    while dest.exists():
        dest = files / f"{source.stem}.{counter}{source.suffix}"
        counter += 1
    (info / f"{dest.name}.trashinfo").write_text(
        "[Trash Info]\n"
        f"Path={urllib.parse.quote(str(source))}\n"
        f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n",
        encoding="utf-8",
    )
    shutil.move(str(source), str(dest))
    if source.exists():
        raise OSError("文件仍在原位置，删除未完成")


def recycle_file(path: Path) -> None:
    """Move a file to the Recycle Bin / trash instead of deleting it permanently."""
    if not IS_WIN:
        _trash_file(Path(path))
        return
    source = str(Path(path).resolve()) + "\0\0"
    flags = 0x40 | 0x10 | 0x04 | 0x400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = _SHFILEOPSTRUCTW(None, 3, source, None, flags, False, None, None)
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0:
        raise OSError(f"SHFileOperation 失败：{result}")
    if Path(path).exists():
        raise OSError("文件仍在原位置，删除未完成")


def create_launcher_shortcut(app_path: Path, icon: str | None) -> Path:
    if not IS_WIN:
        argv = [sys.executable, str(app_path)]
        return create_desktop_entry(
            "Pi Workspaces", argv, str(app_path.parent), _linux_icon(icon), terminal=False
        )
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    target = str(pythonw if pythonw.exists() else python)
    args = f'"{app_path}"'
    return create_shortcut(target, args, str(app_path.parent), "Pi Workspaces", icon)


def open_path(path: str | Path) -> None:
    target = str(path)
    if IS_WIN:
        os.startfile(target)
        return
    opener = shutil.which("xdg-open") or shutil.which("gio")
    if not opener:
        raise RuntimeError("找不到 xdg-open")
    subprocess.Popen(
        [opener, target], cwd=str(Path(target).parent),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, start_new_session=True,
    )


def open_url(url: str) -> None:
    """Open an http(s) URL in the default browser."""
    import webbrowser

    if not webbrowser.open(url, new=2):
        raise RuntimeError(f"无法打开链接：{url}")


def reveal_file(file: str | Path) -> None:
    target = Path(file)
    if IS_WIN:
        subprocess.Popen(
            ["explorer.exe", "/select,", str(target)],
            creationflags=CREATE_NO_WINDOW,
        )
        return
    thunar = shutil.which("thunar")
    if thunar:
        subprocess.Popen(
            [thunar, "--select", str(target)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, start_new_session=True,
        )
        return
    open_path(target.parent if target.is_file() else target)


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


def _pi_runtime_ctypes():
    k32, psapi, ntdll = _process_api()
    snapshot = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return None
    count = 0
    total = 0
    active: set[str] = set()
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
                        cmdline = _command_line(k32, ntdll, handle)
                        if "pi-coding-agent" in cmdline:
                            active.update(_sessions_from_cmdline(cmdline))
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
    return (count, total / (1024 * 1024)), active


def _pi_runtime_wmic():
    import csv
    import io

    wmic = shutil.which("wmic")
    if not wmic:
        return None
    try:
        proc = subprocess.run(
            [wmic, "process", "where", "name='node.exe'",
             "get", "ProcessId,WorkingSetSize,CommandLine", "/format:csv"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
        count = 0
        total = 0
        active: set[str] = set()
        for row in csv.reader(io.StringIO(proc.stdout)):
            if len(row) < 4:
                continue
            command, memory = row[1], row[3]
            if "pi-coding-agent" not in command:
                continue
            active.update(_sessions_from_cmdline(command))
            try:
                total += int(memory)
                count += 1
            except ValueError:
                continue
        return (count, total / (1024 * 1024)), active
    except Exception:
        return None


def _cmdline_is_pi(parts: list[str]) -> bool:
    """pi sets its process title to `pi`, so the bundle path is not in argv."""
    if any("pi-coding-agent" in part for part in parts):
        return True
    return any(part and Path(part).name == "pi" for part in parts)


def _pi_runtime_proc():
    """Linux: read /proc directly, which is much cheaper than spawning ps."""
    root = Path("/proc")
    if not root.is_dir():
        return None
    count = 0
    total = 0
    active: set[str] = set()
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = Path(os.readlink(entry / "exe")).name
        except OSError:
            continue
        if exe not in ("node", "nodejs", "pi"):
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        parts = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        if not _cmdline_is_pi(parts):
            continue
        active.update(_sessions_from_cmdline(" ".join(parts)))
        try:
            for line in (entry / "status").read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1]) * 1024
                    count += 1
                    break
        except (OSError, ValueError, IndexError):
            continue
    return (count, total / (1024 * 1024)), active


def _pi_runtime_ps():
    ps = shutil.which("ps")
    if not ps:
        return None
    try:
        proc = subprocess.run(
            [ps, "-axo", "rss=,args="],
            capture_output=True,
            text=True,
            timeout=8,
            encoding="utf-8",
            errors="replace",
        )
    except Exception:
        return None
    count = 0
    total = 0
    active: set[str] = set()
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not _cmdline_is_pi(parts[1].split()[:3]):
            continue
        active.update(_sessions_from_cmdline(parts[1]))
        try:
            total += int(parts[0])
            count += 1
        except ValueError:
            continue
    return (count, total / 1024), active


def pi_runtime():
    """Running pi processes, their memory and open sessions in one process walk."""
    data = None
    if IS_WIN:
        try:
            data = _pi_runtime_ctypes()
        except Exception:
            data = None
        if data is None:
            try:
                data = _pi_runtime_wmic()
            except Exception:
                data = None
        return data if data is not None else (None, set())
    if sys.platform.startswith("linux"):
        data = _pi_runtime_proc()
        if data is not None:
            return data
    data = _pi_runtime_ps()
    return data if data is not None else (None, set())


def pi_process_stats() -> tuple[int, float] | None:
    """Running pi processes and their resident memory."""
    return pi_runtime()[0]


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
        key = norm_key(path)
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
        _GIT_CACHE.pop(norm_key(path), None)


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


# ----------------------------------------------------------------- editor

_EDITOR_PATH: str | None = None
_EDITOR_NAMES = ("code", "code-insiders", "codium", "cursor", "windsurf", "zed", "subl")


def editor_path() -> str | None:
    """Find a GUI editor; prefer real .exe launchers on Windows over .cmd shims."""
    global _EDITOR_PATH
    if _EDITOR_PATH is not None:
        return _EDITOR_PATH or None
    found = ""
    if IS_WIN:
        local = LOCAL / "Programs"
        program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        for candidate in (
            local / "Microsoft VS Code" / "Code.exe",
            local / "cursor" / "Cursor.exe",
            local / "Microsoft VS Code Insiders" / "Code - Insiders.exe",
            local / "VSCodium" / "VSCodium.exe",
            program_files / "Microsoft VS Code" / "Code.exe",
        ):
            if candidate.is_file():
                found = str(candidate)
                break
    if not found:
        for name in _EDITOR_NAMES:
            found = (
                shutil.which(name) or shutil.which(name + ".exe")
                or shutil.which(name + ".cmd")
            ) or ""
            if found:
                break
    _EDITOR_PATH = found
    return found or None


def open_in_editor(path: str) -> None:
    editor = editor_path()
    if not editor:
        raise RuntimeError("未找到 VS Code / Cursor 等编辑器")
    if IS_WIN and editor.lower().endswith((".cmd", ".bat")):
        # Batch shims need cmd.exe; CreateProcess cannot run them directly.
        args = [os.environ.get("COMSPEC", "cmd.exe"), "/c", editor, path]
    else:
        args = [editor, path]
    subprocess.Popen(
        args, close_fds=True,
        creationflags=CREATE_NO_WINDOW if IS_WIN else 0,
    )


# --------------------------------------------------------------- sessions io

def sessions_signature(agent_dir: Path = AGENT_DIR) -> int:
    """Cheap fingerprint of the sessions tree for change detection."""
    sessions_dir = agent_dir / "sessions"
    total = 0
    try:
        with os.scandir(sessions_dir) as subs:
            for sub in subs:
                try:
                    if not sub.is_dir():
                        continue
                    total += sub.stat().st_mtime_ns
                    with os.scandir(sub.path) as entries:
                        for entry in entries:
                            if entry.name.endswith(".jsonl"):
                                total += entry.stat().st_mtime_ns
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def _dialog_text(message: dict, tools: bool = False) -> str:
    """Plain text of a message; `tools` adds one-line placeholders for tool calls."""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            parts.append(str(block.get("text") or ""))
        elif kind == "image":
            parts.append("[图片]")
        elif kind in ("tool_use", "toolCall") and tools:
            parts.append(f"> 工具调用：{block.get('name') or 'tool'}")
    return "\n".join(parts).strip()


def _dialog_message(item: dict) -> tuple[str, dict] | None:
    """(role, message) for real user/assistant dialog lines."""
    if not isinstance(item, dict) or item.get("type") != "message":
        return None
    message = item.get("message")
    if not isinstance(message, dict):
        return None
    role = message.get("role")
    if role not in ("user", "assistant"):
        return None
    if message.get("fromHook") or message.get("customType") or message.get("toolCallId"):
        return None
    if message.get("stopReason") == "toolUse":
        return None
    return role, message


def session_messages(path: str):
    """Yield (role, text) for a session, skipping tool and hook noise."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return
    for line in raw.split(b"\n"):
        if b'"type"' not in line or b'"message"' not in line:
            continue
        try:
            item = json.loads(line)
        except Exception:
            continue
        dialog = _dialog_message(item)
        if dialog is None:
            continue
        role, message = dialog
        text = _dialog_text(message, tools=True)
        if text:
            yield role, text


def session_preview(path: str, limit: int = 240) -> str:
    """First user prompt, read from the head of the file for tooltips."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for count, line in enumerate(handle):
                if count > 400:
                    break
                if '"role":"user"' not in line and '"role": "user"' not in line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                dialog = _dialog_message(item)
                if dialog is None or dialog[0] != "user":
                    continue
                text = extract_user_text(dialog[1])
                if text:
                    flat = re.sub(r"\s+", " ", text).strip()
                    return flat[:limit] + ("…" if len(flat) > limit else "")
    except OSError:
        return ""
    return ""


_INTRO_TAIL = 512 * 1024


def session_intro(path: str, limit: int = 140) -> dict:
    """First prompt plus a tail read of the last line and touched files.

    Only the head and the last 512 KB are read so hover previews stay instant
    even for very long sessions.
    """
    result = {"first": session_preview(path, limit), "last": "", "files": []}
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            if size > _INTRO_TAIL:
                handle.seek(size - _INTRO_TAIL)
            chunk = handle.read().decode("utf-8", "replace")
    except OSError:
        return result
    files: list[str] = []
    seen: set[str] = set()
    last = ""
    for line in chunk.splitlines():
        if '"type"' not in line or '"message"' not in line:
            continue
        try:
            item = json.loads(line)
        except Exception:
            continue
        dialog = _dialog_message(item)
        if dialog is None:
            continue
        role, message = dialog
        text = _dialog_text(message)
        if text:
            flat = re.sub(r"\s+", " ", text).strip()
            last = (f"我：{flat}" if role == "user" else flat)[:limit]
        content = message.get("content")
        if isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") not in ("tool_use", "toolCall"):
                    continue
                payload = block.get("input") or block.get("arguments")
                if not isinstance(payload, dict):
                    continue
                for key in ("path", "file_path", "filePath"):
                    value = payload.get(key)
                    if isinstance(value, str) and value and value not in seen:
                        seen.add(value)
                        files.append(value)
    result["last"] = last
    result["files"] = files[-4:]
    return result


def session_markdown(path: str, title: str = "") -> str:
    """Render a session as a Markdown transcript."""
    head = f"# {title or 'Pi 会话'}\n\n"
    chunks: list[str] = []
    for role, text in session_messages(path):
        who = "我" if role == "user" else "助手"
        chunks.append(f"## {who}\n\n{text}\n")
    return head + "\n".join(chunks)


def _snippet(text: str, needle: str, width: int = 34) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    index = flat.lower().find(needle)
    if index < 0:
        return flat[:width * 2]
    start = max(0, index - width)
    end = min(len(flat), index + len(needle) + width)
    head = "…" if start > 0 else ""
    tail = "…" if end < len(flat) else ""
    return f"{head}{flat[start:end]}{tail}"


def search_content(query: str, sessions, limit: int = 60,
                   max_bytes: int = 64 * 1024 * 1024) -> dict[str, str]:
    """Full-text scan of session files -> {path: snippet} for content hits.

    Runs on a worker thread; stops after `limit` hits or `max_bytes` read.
    """
    needle = query.strip().lower()
    if len(needle) < 2:
        return {}
    hits: dict[str, str] = {}
    budget = max_bytes
    for session in sessions:
        if len(hits) >= limit or budget <= 0:
            break
        try:
            size = os.path.getsize(session.path)
        except OSError:
            continue
        if size > budget:
            continue
        budget -= size
        try:
            with open(session.path, "r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if needle not in line.lower():
                        continue
                    try:
                        item = json.loads(line)
                    except Exception:
                        item = None
                    dialog = _dialog_message(item) if isinstance(item, dict) else None
                    if dialog is not None:
                        text = _dialog_text(dialog[1])
                        if needle in text.lower():
                            hits[session.path] = _snippet(text, needle)
                            break
                    elif '"message"' not in line and '"type"' not in line:
                        # Plain text record (older or foreign format): raw match.
                        hits[session.path] = _snippet(line, needle)
                        break
        except OSError:
            continue
    return hits


# ------------------------------------------------------ archive & cleanup

def sessions_dir() -> Path:
    return AGENT_DIR / "sessions"


def archive_dir() -> Path:
    return AGENT_DIR / "sessions-archive"


def _active_session_keys() -> set[str]:
    try:
        return {norm_key(path) for path in pi_active_sessions()}
    except Exception:
        return set()


def find_old_sessions(days: float, sessions=None, now: float | None = None) -> list[Session]:
    """Sessions whose last activity is older than `days`, minus live ones."""
    now = time.time() if now is None else now
    cutoff = now - max(0.0, float(days)) * 86400
    if sessions is None:
        sessions = scan_sessions()
    busy = _active_session_keys()
    return [
        session for session in sessions
        if session.updated < cutoff and norm_key(session.path) not in busy
    ]


def archive_session(path: str) -> str:
    """Move a session file out of the sessions tree into the archive folder."""
    src = Path(path).resolve()
    root = sessions_dir().resolve()
    if root not in src.parents:
        raise ValueError("只能归档会话目录内的文件")
    if src.suffix != ".jsonl":
        raise ValueError("只能归档会话文件")
    if not src.exists():
        raise FileNotFoundError("会话文件不存在")
    target = archive_dir() / src.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"归档中已存在同名会话：{target.name}")
    shutil.move(str(src), str(target))
    return str(target)


def restore_archived(path: str) -> str:
    """Move an archived session back under the sessions tree."""
    src = Path(path).resolve()
    root = archive_dir().resolve()
    if root not in src.parents:
        raise ValueError("不是归档目录内的文件")
    if src.suffix != ".jsonl":
        raise ValueError("只能恢复会话文件")
    if not src.exists():
        raise FileNotFoundError("归档文件不存在")
    target = sessions_dir() / src.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError("原位置已存在同名会话")
    shutil.move(str(src), str(target))
    return str(target)


def list_archived_sessions() -> list[Session]:
    """Parsed metadata for every archived session, newest first."""
    root = archive_dir()
    if not root.is_dir():
        return []
    result: list[Session] = []
    for path in root.rglob("*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        data = parse_session(path, st)
        if data:
            try:
                result.append(Session(**data))
                continue
            except TypeError:
                pass
        result.append(Session(
            path=str(path), id="", cwd="", title=path.stem, name="", model="",
            created=st.st_mtime, updated=st.st_mtime, messages=0, size=st.st_size,
        ))
    result.sort(key=lambda item: item.updated, reverse=True)
    return result


def delete_archived(path: str) -> None:
    """Send one archived session file to the recycle bin / trash."""
    src = Path(path).resolve()
    root = archive_dir().resolve()
    if root not in src.parents or src.suffix != ".jsonl":
        raise ValueError("不是归档目录内的会话")
    if not src.exists():
        raise FileNotFoundError("归档文件不存在")
    recycle_file(src)


def auto_clean(days: float, mode: str = "archive", sessions=None,
               now: float | None = None) -> dict:
    """Archive or trash sessions older than `days`; returns a small report."""
    if mode not in ("archive", "trash"):
        raise ValueError("未知清理模式")
    old = find_old_sessions(days, sessions, now)
    done = 0
    failed = 0
    for session in old:
        try:
            if mode == "trash":
                recycle_file(Path(session.path))
            else:
                archive_session(session.path)
            done += 1
        except Exception:
            failed += 1
    return {"candidates": len(old), "done": done, "failed": failed, "mode": mode}


# ------------------------------------------------------- running pi sessions

_SESSION_ARG = re.compile(r"""--session(?:=|\s+)(?:"([^"]+)"|'([^']+)'|(\S+))""")


def _sessions_from_cmdline(cmdline: str) -> list[str]:
    paths: list[str] = []
    for match in _SESSION_ARG.finditer(cmdline or ""):
        raw = match.group(1) or match.group(2) or match.group(3) or ""
        if raw:
            paths.append(norm_key(raw))
    return paths


def pi_active_sessions() -> set[str]:
    """Session keys currently held open by a running pi process."""
    return pi_runtime()[1]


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
