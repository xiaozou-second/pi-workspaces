"""Optional web/phone remote control for Pi Workspaces.

Serves a mobile page plus a small JSON API on a local port. All API calls need
the per-install token from remote.json. Sessions opened from the page run in
`pi --mode rpc` children so prompts and events stream over polling.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import rank  # noqa: E402

REMOTE_CONFIG = core.STATE_DIR / "remote.json"
UI_PATH = Path(__file__).resolve().parent / "remote_ui.html"
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
SW_JS = """const CACHE = "pi-remote-v1";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/sw.js") return;
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy)).catch(() => {});
        return res;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || caches.match("/")))
  );
});
"""
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
MAX_BODY = 24 * 1024 * 1024
PIN_ITERATIONS = 120_000
PIN_EXEMPT = {
    "/api/ping",
    "/api/auth/status",
    "/api/auth/pin/verify",
    "/api/auth/pin/verify-device",
}
MAX_EVENTS = 4000
MAX_LINES = 2000
TUNNEL_URL_RE = re.compile(r"https://[-\w]+\.trycloudflare\.com")

# RPC commands the phone page may send to a hosted pi process.
ALLOWED_COMMANDS = {
    "prompt", "steer", "follow_up", "abort", "clear_queue", "new_session",
    "get_state", "set_model", "cycle_model", "get_available_models",
    "set_thinking_level", "cycle_thinking_level", "get_available_thinking_levels",
    "compact", "set_auto_compaction", "set_auto_retry", "abort_retry",
    "bash", "abort_bash", "get_session_stats", "switch_session", "fork", "clone",
    "get_fork_messages", "get_entries", "get_tree", "get_last_assistant_text",
    "set_session_name", "get_messages", "get_commands", "extension_ui_response",
}


def load_config() -> dict:
    """Token + port persisted in the state dir so phones keep working after restart."""
    data = core.load_json(REMOTE_CONFIG, {})
    if not isinstance(data, dict):
        data = {}
    token = data.get("token")
    if not isinstance(token, str) or len(token) < 16:
        token = secrets.token_urlsafe(18)
        data["token"] = token
        try:
            core.save_json(REMOTE_CONFIG, data)
        except OSError:
            pass
    data.setdefault("port", DEFAULT_PORT)
    return data


def local_ips() -> list[str]:
    """LAN addresses this machine can be reached on; no packet is sent."""
    ips: list[str] = []
    for probe in ("8.8.8.8", "10.255.255.255"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((probe, 1))
            ip = sock.getsockname()[0]
        except OSError:
            ip = ""
        finally:
            sock.close()
        if ip and not ip.startswith("127.") and ip not in ips:
            ips.append(ip)
    return ips


class LiveSession:
    """A hosted `pi --mode rpc` process plus its ordered event log."""

    def __init__(self, sid: str, workdir: str, session_path: str | None, title: str, pi_cmd: str) -> None:
        self.id = sid
        self.workdir = workdir
        self.session_path = session_path
        self.title = title
        self.pi_cmd = pi_cmd
        self.session_file = session_path
        self.last_poll = 0.0
        self.events: list[dict] = []
        self.seq = 0
        self.alive = False
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self._write_lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.stderr_tail = ""

    def start(self) -> None:
        cmd = [self.pi_cmd] if isinstance(self.pi_cmd, str) else list(self.pi_cmd)
        cmd += ["--mode", "rpc"]
        if self.session_path:
            cmd += ["--session", self.session_path]
        env = dict(os.environ)
        env.setdefault("NO_COLOR", "1")
        kwargs = {}
        if core.IS_WIN:
            kwargs["creationflags"] = core.CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            cmd,
            cwd=self.workdir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            **kwargs,
        )
        self.alive = True
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        # Ask pi for the resolved session file so handoff works for new chats too.
        try:
            self.send({"type": "get_state", "id": "__init__"})
        except Exception:
            pass

    def _append(self, event: dict) -> None:
        if (
            event.get("type") == "response"
            and event.get("id") == "__init__"
            and event.get("success")
        ):
            data = event.get("data")
            if isinstance(data, dict) and isinstance(data.get("sessionFile"), str):
                self.session_file = data["sessionFile"]
        with self.cond:
            self.seq += 1
            event = dict(event)
            event["seq"] = self.seq
            self.events.append(event)
            if len(self.events) > MAX_EVENTS:
                del self.events[: len(self.events) - MAX_EVENTS]
            self.cond.notify_all()

    def _read_stdout(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stdout is not None
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._append(event)
        except Exception:
            pass
        finally:
            with self.cond:
                self.alive = False
                self.cond.notify_all()
            self._append({"type": "process_exit", "code": proc.poll()})

    def _read_stderr(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stderr is not None
        try:
            for line in proc.stderr:
                self.stderr_tail = (self.stderr_tail + line)[-MAX_LINES:]
        except Exception:
            pass

    def send(self, command: dict) -> None:
        if not self.alive or self.proc is None or self.proc.stdin is None:
            raise RuntimeError("会话进程已结束")
        payload = json.dumps(command, ensure_ascii=False) + "\n"
        with self._write_lock:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()

    def events_since(self, since: int) -> tuple[list[dict], int, bool]:
        with self.cond:
            items = [e for e in self.events if e["seq"] > since]
            return items, self.seq, self.alive

    def stop(self) -> None:
        with self.cond:
            self.alive = False
            self.cond.notify_all()
        proc = self.proc
        if proc is None:
            return
        try:
            proc.terminate()
        except OSError:
            pass
        threading.Timer(2.0, self._kill).start()

    def _kill(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def info(self) -> dict:
        return {
            "id": self.id,
            "workdir": self.workdir,
            "session_path": self.session_file or self.session_path,
            "title": self.title,
            "alive": self.alive,
            "seq": self.seq,
            "last_poll": self.last_poll,
        }


class RemoteServer:
    """Threaded HTTP server exposing workspaces, launch and live RPC sessions."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        token: str | None = None,
        pi_cmd: str | None = None,
        launcher=core.launch,
    ) -> None:
        self.config = load_config()
        self.host = host
        self.port = port
        self.token = token or self.config["token"]
        self.pi_cmd = pi_cmd or core.pi_path()
        self.launcher = launcher
        self.lives: dict[str, LiveSession] = {}
        self.lock = threading.Lock()
        self.pin_tokens: dict[str, float] = {}
        self.pin_failures: list[float] = []
        self.httpd = ThreadingHTTPServer((host, port), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.remote = self  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        with self.lock:
            lives = list(self.lives.values())
            self.lives.clear()
        for live in lives:
            live.stop()
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    # ------------------------------------------------------------ auth
    def save_config(self) -> None:
        try:
            core.save_json(REMOTE_CONFIG, self.config)
        except OSError:
            pass

    def pin_required(self) -> bool:
        pin = self.config.get("pin")
        return isinstance(pin, dict) and bool(pin.get("hash"))

    def _hash_pin(self, pin: str, salt: bytes) -> str:
        return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, PIN_ITERATIONS).hex()

    @staticmethod
    def _hash_secret(secret: str) -> str:
        return hashlib.sha256(("pi-device:" + secret).encode("utf-8")).hexdigest()

    def set_pin(self, pin: str, device_secret: str | None = None) -> None:
        salt = secrets.token_bytes(16)
        self.config["pin"] = {"salt": salt.hex(), "hash": self._hash_pin(pin, salt)}
        if device_secret:
            self.config["deviceKey"] = self._hash_secret(device_secret)
        self.save_config()
        with self.lock:
            self.pin_tokens.clear()

    def clear_pin(self) -> None:
        self.config.pop("pin", None)
        self.config.pop("deviceKey", None)
        self.save_config()
        with self.lock:
            self.pin_tokens.clear()

    def register_device(self, secret: str) -> None:
        if not secret:
            raise ValueError("缺少设备密钥")
        self.config["deviceKey"] = self._hash_secret(secret)
        self.save_config()

    def _issue_pin_token(self) -> str:
        token = secrets.token_urlsafe(24)
        with self.lock:
            self.pin_tokens[token] = time.time() + 12 * 3600
        return token

    def verify_pin(self, pin: str) -> str | None:
        if not self.pin_required():
            return self._issue_pin_token()
        now = time.time()
        with self.lock:
            self.pin_failures = [t for t in self.pin_failures if now - t < 60]
            if len(self.pin_failures) >= 8:
                raise ValueError("尝试次数过多，请一分钟后再试")
            self.pin_failures.append(now)
        pin_cfg = self.config.get("pin") or {}
        try:
            salt = bytes.fromhex(str(pin_cfg.get("salt") or ""))
        except ValueError:
            return None
        if hmac.compare_digest(self._hash_pin(pin, salt), str(pin_cfg.get("hash") or "")):
            with self.lock:
                self.pin_failures.clear()
            return self._issue_pin_token()
        return None

    def verify_device(self, secret: str) -> str | None:
        stored = self.config.get("deviceKey")
        if not stored or not secret:
            return None
        if hmac.compare_digest(self._hash_secret(secret), str(stored)):
            return self._issue_pin_token()
        return None

    def pin_ok(self, pin_token: str | None) -> bool:
        if not self.pin_required():
            return True
        if not pin_token:
            return False
        with self.lock:
            expires = self.pin_tokens.get(pin_token)
            if expires is None:
                return False
            if expires < time.time():
                self.pin_tokens.pop(pin_token, None)
                return False
        return True

    def rotate_token(self) -> str:
        token = secrets.token_urlsafe(18)
        self.config["token"] = token
        self.token = token
        self.save_config()
        with self.lock:
            self.pin_tokens.clear()
        return token

    @staticmethod
    def _session_path(path_str: str) -> Path:
        try:
            resolved = Path(path_str).resolve()
            root = (core.AGENT_DIR / "sessions").resolve()
        except OSError as exc:
            raise ValueError(str(exc))
        if root != resolved and root not in resolved.parents:
            raise ValueError("只能操作会话目录内的文件")
        if resolved.suffix != ".jsonl":
            raise ValueError("只能操作会话文件")
        if not resolved.exists():
            raise FileNotFoundError("会话文件不存在")
        return resolved

    def delete_session(self, path_str: str) -> None:
        core.recycle_file(self._session_path(path_str))

    def session_markdown(self, path_str: str) -> str:
        resolved = self._session_path(path_str)
        return core.session_markdown(str(resolved))

    def session_intro(self, path_str: str) -> dict:
        return core.session_intro(str(self._session_path(path_str)))

    # ------------------------------------------------------- shared prefs
    def set_favorite(self, path_str: str, favorite: bool) -> list[str]:
        """Star/unstar a session in the state shared with the desktop app."""
        state = core.load_state()
        favorites = {p for p in state.get("favorites", []) if isinstance(p, str)}
        if favorite:
            favorites.add(path_str)
        else:
            favorites.discard(path_str)
        state["favorites"] = sorted(favorites)
        core.save_state(state)
        return state["favorites"]

    def set_alias(self, path_str: str, name: str) -> dict:
        state = core.load_state()
        aliases = dict(state.get("aliases") or {})
        name = name.strip()
        if name:
            aliases[path_str] = name[:96]
        else:
            aliases.pop(path_str, None)
        state["aliases"] = aliases
        core.save_state(state)
        return aliases

    def urls(self, include_token: bool = True) -> list[str]:
        hosts = []
        if self.host in ("0.0.0.0", "::"):
            hosts = ["127.0.0.1"] + local_ips()
        else:
            hosts = [self.host]
        out = []
        for h in hosts:
            base = f"http://{h}:{self.port}/"
            out.append(base + (f"?token={urllib.parse.quote(self.token)}" if include_token else ""))
        return out

    def auth_ok(self, token: str | None) -> bool:
        if not token:
            return False
        return hmac.compare_digest(token.encode(), self.token.encode())

    # ------------------------------------------------------- files & git
    def workspace_root(self, path_str: str) -> Path:
        if core.norm_key(path_str) not in self.known_paths():
            raise ValueError("未知工作区")
        root = Path(path_str).resolve()
        if not root.is_dir():
            raise FileNotFoundError("工作区不存在")
        return root

    @staticmethod
    def _safe_child(root: Path, rel: str) -> Path:
        rel = (rel or "").replace("\\", "/").strip("/")
        if rel in ("", "."):
            return root
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise ValueError("路径越界")
        return target

    def list_dir(self, path_str: str, rel: str) -> dict:
        root = self.workspace_root(path_str)
        target = self._safe_child(root, rel)
        if not target.is_dir():
            raise FileNotFoundError("目录不存在")
        entries = []
        try:
            iterator = list(os.scandir(target))
        except OSError as exc:
            raise ValueError(str(exc))
        for entry in iterator:
            if len(entries) >= 500:
                break
            try:
                is_dir = entry.is_dir()
                stat = entry.stat()
            except OSError:
                continue
            entries.append({
                "name": entry.name,
                "dir": is_dir,
                "size": 0 if is_dir else stat.st_size,
                "mtime": stat.st_mtime,
            })
        entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
        rel_out = "" if target == root else target.relative_to(root).as_posix()
        return {"dir": rel_out, "entries": entries}

    def read_workspace_file(self, path_str: str, rel: str) -> dict:
        root = self.workspace_root(path_str)
        target = self._safe_child(root, rel)
        if not target.is_file():
            raise FileNotFoundError("文件不存在")
        size = target.stat().st_size
        with target.open("rb") as fh:
            head = fh.read(4096)
            if b"\0" in head:
                return {"binary": True, "size": size, "content": ""}
            fh.seek(0)
            raw = fh.read(300_000)
        text = raw.decode("utf-8", errors="replace")
        return {
            "binary": False,
            "size": size,
            "truncated": size > len(raw),
            "content": text,
            "name": target.name,
        }

    def git_status(self, path_str: str) -> dict:
        root = self.workspace_root(path_str)
        if not core.git_path():
            return {"isRepo": False, "reason": "找不到 git"}
        info = core.git_info(str(root))
        if not info.is_repo:
            return {"isRepo": False, "reason": "不是 git 仓库"}
        files = [
            {"code": code, "path": name}
            for code, name in core.git_changes(str(root))
        ]
        return {
            "isRepo": True,
            "branch": info.branch or ("detached" if info.detached else ""),
            "dirty": info.dirty,
            "ahead": info.ahead,
            "behind": info.behind,
            "files": files,
        }

    def git_action(self, path_str: str, action: str) -> dict:
        root = self.workspace_root(path_str)
        if action not in ("fetch", "pull", "push"):
            raise ValueError("不支持的 Git 操作")
        ok, out = core.git_action(str(root), action)
        return {"ok": ok, "output": out[-4000:]}

    def git_commit(self, path_str: str, message: str) -> dict:
        root = self.workspace_root(path_str)
        if not message.strip():
            raise ValueError("提交说明不能为空")
        ok, out = core.git_commit(str(root), message.strip())
        return {"ok": ok, "output": out[-4000:]}

    def git_worktree(self, path_str: str, branch: str) -> dict:
        root = self.workspace_root(path_str)
        ok, out = core.git_worktree_add(str(root), branch)
        if not ok:
            raise ValueError(out or "创建工作树失败")
        state = core.load_state()
        key = core.norm_key(out)
        known = {
            core.norm_key(str(item.get("path") or ""))
            for item in state.get("workspaces", [])
            if isinstance(item, dict)
        }
        if key not in known:
            state.setdefault("workspaces", []).append({
                "path": out, "name": "", "pinned": False,
                "lastOpened": time.time(), "added": time.time(),
            })
            state["hidden"] = [
                item for item in state.get("hidden", [])
                if core.norm_key(str(item)) != key
            ]
            core.save_state(state)
        return {"ok": True, "path": out}

    def stats(self) -> dict:
        sessions = core.scan_sessions()
        state = core.load_state()
        workspaces, _added = core.discover_workspaces(state, sessions)
        return core.stats_summary(sessions, workspaces)

    def archive_list(self) -> dict:
        items = core.list_archived_sessions()
        return {
            "sessions": [
                {
                    "path": item.path,
                    "title": item.title,
                    "updated": item.updated,
                    "size": item.size,
                    "cwd": item.cwd,
                }
                for item in items
            ],
            "count": len(items),
            "size": sum(item.size for item in items),
        }

    def archive_restore(self, path_str: str) -> dict:
        target = core.restore_archived(path_str)
        return {"ok": True, "path": target}

    def archive_delete(self, path_str: str) -> dict:
        core.delete_archived(path_str)
        return {"ok": True}

    def clean(self, days, mode: str) -> dict:
        try:
            days_value = int(days)
        except (TypeError, ValueError):
            raise ValueError("天数无效")
        if not 1 <= days_value <= 3650:
            raise ValueError("天数需在 1-3650 之间")
        if mode not in ("archive", "trash"):
            raise ValueError("未知清理模式")
        return core.auto_clean(days_value, mode)

    def open_target(self, path_str: str, target: str) -> dict:
        """Open the workspace on the computer: editor, terminal or file manager."""
        root = self.workspace_root(path_str)
        if target == "editor":
            core.open_in_editor(str(root))
        elif target == "terminal":
            core.open_shell(str(root))
        elif target == "folder":
            core.open_path(root)
        else:
            raise ValueError("未知目标")
        return {"ok": True}

    def git_diff(self, path_str: str, rel: str) -> dict:
        root = self.workspace_root(path_str)
        target = self._safe_child(root, rel)
        if target == root:
            raise ValueError("缺少文件")
        if not core.git_path():
            raise ValueError("找不到 git")
        rel_posix = target.relative_to(root).as_posix()
        return core.git_diff(str(root), rel_posix)

    def search_sessions(self, q: str, limit: int = 30) -> list[dict]:
        """BM25-ranked search over titles, models and message bodies."""
        needle = q.strip().lower()
        if len(needle) < 2:
            return []
        state = core.load_state()
        aliases = state.get("aliases") if isinstance(state.get("aliases"), dict) else {}
        favorites = set(state.get("favorites") or [])
        sessions = core.scan_sessions()
        if not sessions:
            return []
        ranked = rank.search(q, sessions, limit=limit, extras=aliases)
        by_path = {session.path: session for session in sessions}
        results: list[dict] = []
        for path, score, snippet in ranked:
            session = by_path.get(path)
            if session is None:
                continue
            results.append({
                "path": session.path,
                "id": session.id,
                "cwd": session.cwd,
                "title": aliases.get(session.path) or session.title,
                "name": session.name,
                "model": session.model,
                "updated": session.updated,
                "messages": session.messages,
                "favorite": session.path in favorites,
                "snippet": (snippet or "")[:180],
                "score": round(score, 2),
            })
        return results

    def related_sessions(self, path_str: str, limit: int = 5) -> list[dict]:
        """Conversations sharing the most vocabulary with a given session."""
        resolved = self._session_path(path_str)
        state = core.load_state()
        aliases = state.get("aliases") if isinstance(state.get("aliases"), dict) else {}
        sessions = core.scan_sessions()
        by_path = {session.path: session for session in sessions}
        target = by_path.get(str(resolved))
        if target is None:
            raise ValueError("会话不存在")
        rows = rank.related(target, sessions, limit=limit, extras=aliases)
        return [
            {
                "path": by_path[path].path,
                "cwd": by_path[path].cwd,
                "title": aliases.get(path) or by_path[path].title,
                "name": by_path[path].name,
                "model": by_path[path].model,
                "updated": by_path[path].updated,
                "messages": by_path[path].messages,
                "score": score,
            }
            for path, score in rows if path in by_path
        ]

    def workspaces_payload(self) -> dict:
        sessions = core.scan_sessions()
        state = core.load_state()
        workspaces, _ = core.discover_workspaces(state, sessions)
        favorites = [p for p in state.get("favorites", []) if isinstance(p, str)]
        aliases = state.get("aliases") if isinstance(state.get("aliases"), dict) else {}
        rank.prewarm(sessions, aliases)
        git = core.git_info_many([ws.path for ws in workspaces]) if core.git_path() else {}
        return {
            "workspaces": [
                _workspace_json(ws, favorites, aliases, git.get(ws.key))
                for ws in workspaces
            ],
            "favorites": favorites,
            "aliases": aliases,
        }

    def known_paths(self) -> set[str]:
        sessions = core.scan_sessions()
        state = core.load_state()
        workspaces, _ = core.discover_workspaces(state, sessions)
        return {ws.key for ws in workspaces}

    def start_live(self, workdir: str, session_path: str | None, title: str) -> dict:
        key = core.norm_key(workdir)
        if key not in self.known_paths():
            raise ValueError("未知工作区")
        if not Path(workdir).exists():
            raise FileNotFoundError("工作区不存在")
        if isinstance(self.pi_cmd, str) and shutil.which(self.pi_cmd) is None and not Path(self.pi_cmd).exists():
            raise ValueError("找不到 pi 可执行文件")
        sid = secrets.token_hex(6)
        live = LiveSession(sid, workdir, session_path, title, self.pi_cmd)
        live.start()
        with self.lock:
            self.lives[sid] = live
        return live.info()

    def get_live(self, sid: str) -> LiveSession:
        with self.lock:
            live = self.lives.get(sid)
        if live is None:
            raise KeyError("会话不存在")
        return live

    def stop_live(self, sid: str) -> None:
        with self.lock:
            live = self.lives.pop(sid, None)
        if live is not None:
            live.stop()

    def handoff(self, sid: str) -> dict:
        """Stop the phone's RPC child and reopen the same session in a desktop terminal."""
        live = self.get_live(sid)
        session = live.session_file or live.session_path
        workdir = live.workdir
        if not Path(workdir).exists():
            raise FileNotFoundError("工作区不存在")
        self.stop_live(sid)
        session_path = session if session and Path(session).exists() else None
        pid = self.launcher(workdir, session_path, "window", None)
        return {"opened": True, "session": session_path, "pid": pid}


def _workspace_json(ws: core.Workspace, favorites=(), aliases=None,
                    git: core.GitInfo | None = None) -> dict:
    favorites = set(favorites or ())
    aliases = aliases or {}
    return {
        "key": ws.key,
        "path": ws.path,
        "name": ws.name,
        "pinned": ws.pinned,
        "exists": ws.exists,
        "git": {
            "isRepo": bool(git and git.is_repo),
            "branch": git.branch if git else "",
            "dirty": git.dirty if git else 0,
            "ahead": git.ahead if git else 0,
            "behind": git.behind if git else 0,
        },
        "sessions": [
            {
                "path": s.path,
                "id": s.id,
                "cwd": s.cwd,
                "title": s.title,
                "alias": aliases.get(s.path, ""),
                "favorite": s.path in favorites,
                "name": s.name,
                "model": s.model,
                "updated": s.updated,
                "messages": s.messages,
            }
            for s in ws.sessions
        ],
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "PiWorkspacesRemote/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # keep console quiet
        pass

    @property
    def remote(self) -> RemoteServer:
        return self.server.remote  # type: ignore[attr-defined]

    def _token(self, query: dict) -> str | None:
        header = self.headers.get("X-Token")
        if header:
            return header.strip()
        cookie = self.headers.get("Cookie")
        if cookie:
            try:
                jar = SimpleCookie()
                jar.load(cookie)
                morsel = jar.get("pw_token")
                if morsel is not None and morsel.value:
                    return morsel.value
            except Exception:
                pass
        value = query.get("token")
        if value:
            return value[0]
        return None

    def _authorized(self, query: dict) -> bool:
        return self.remote.auth_ok(self._token(query))

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        """Always drain the request body so keep-alive stays in sync on early replies."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return b""
        return self.rfile.read(length)

    @staticmethod
    def _parse_json(raw: bytes) -> dict:
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _pin(self, query: dict) -> str | None:
        header = self.headers.get("X-Pin")
        if header:
            return header.strip()
        return (query.get("pin") or [None])[0]

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            self._serve_ui(query)
            return
        if path == "/manifest.webmanifest":
            self._serve_manifest()
            return
        if path == "/sw.js":
            self._send(200, SW_JS.encode("utf-8"), "application/javascript; charset=utf-8")
            return
        if path in ("/icon.png", "/icon-192.png", "/icon-512.png"):
            self._serve_icon(path)
            return
        if not path.startswith("/api/"):
            self._json(404, {"error": "not found"})
            return
        if not self._authorized(query):
            self._json(401, {"error": "unauthorized"})
            return
        if path not in PIN_EXEMPT and not self.remote.pin_ok(self._pin(query)):
            self._json(401, {"error": "pin required", "pin": True})
            return
        match = re.fullmatch(r"/api/live/([0-9a-f]+)/stream", path)
        if match:
            self._stream_events(match.group(1), query)
            return
        try:
            self._get_api(path, query)
        except (ValueError, FileNotFoundError) as exc:
            self._json(400, {"error": str(exc)})
        except KeyError as exc:
            self._json(404, {"error": str(exc).strip("'")})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def _serve_ui(self, query: dict) -> None:
        try:
            html = UI_PATH.read_bytes()
        except OSError:
            self._json(500, {"error": "remote_ui.html missing"})
            return
        extra = {"Content-Security-Policy": "default-src 'self' 'unsafe-inline'; img-src 'self' data: blob:"}
        token = query.get("token")
        if token and self.remote.auth_ok(token[0]):
            # Remember the token so a bookmark without ?token keeps working.
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
            extra["Set-Cookie"] = f"pw_token={token[0]}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000{secure}"
        self._send(200, html, "text/html; charset=utf-8", extra)

    def _serve_manifest(self) -> None:
        manifest = {
            "name": core.APP_NAME + " 远控",
            "short_name": "Pi 远控",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": "#f6f1fb",
            "theme_color": "#f6f1fb",
            "icons": [
                {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }
        raw = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        self._send(200, raw, "application/manifest+json; charset=utf-8")

    def _serve_icon(self, path: str) -> None:
        name = {"/icon-192.png": "icon-192.png", "/icon-512.png": "icon-512.png"}.get(path, "pi.png")
        try:
            raw = (ASSETS_DIR / name).read_bytes()
        except OSError:
            self._json(404, {"error": "icon missing"})
            return
        self._send(200, raw, "image/png")

    def _stream_events(self, sid: str, query: dict) -> None:
        """Server-sent events for one live session (EventSource, no polling)."""
        try:
            live = self.remote.get_live(sid)
        except KeyError:
            self._json(404, {"error": "会话不存在"})
            return
        try:
            since = int((query.get("since") or ["0"])[0])
        except ValueError:
            since = 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        heartbeat = time.time()
        try:
            while True:
                with live.cond:
                    if live.seq <= since and live.alive:
                        live.cond.wait(timeout=15)
                    events = [e for e in live.events if e["seq"] > since]
                    seq = live.seq
                    alive = live.alive
                if events:
                    live.last_poll = time.time()
                    for event in events:
                        payload = json.dumps(event, ensure_ascii=False)
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        since = max(since, int(event.get("seq", since)))
                    self.wfile.flush()
                    heartbeat = time.time()
                elif time.time() - heartbeat > 14:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    heartbeat = time.time()
                if not alive and seq <= since:
                    self.wfile.write(b"event: end\ndata: {}\n\n")
                    self.wfile.flush()
                    return
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _get_api(self, path: str, query: dict) -> None:
        if path == "/api/ping":
            self._json(200, {"ok": True, "version": core.APP_VERSION, "app": core.APP_NAME})
            return
        if path == "/api/auth/status":
            self._json(200, {
                "pinRequired": self.remote.pin_required(),
                "deviceRegistered": bool(self.remote.config.get("deviceKey")),
            })
            return
        if path == "/api/workspaces":
            self._json(200, self.remote.workspaces_payload())
            return
        if path == "/api/search":
            q = (query.get("q") or [""])[0]
            self._json(200, {"results": self.remote.search_sessions(q)})
            return
        if path == "/api/files":
            path_str = (query.get("path") or [""])[0]
            rel = (query.get("dir") or [""])[0]
            self._json(200, self.remote.list_dir(path_str, rel))
            return
        if path == "/api/file":
            path_str = (query.get("path") or [""])[0]
            rel = (query.get("file") or [""])[0]
            self._json(200, self.remote.read_workspace_file(path_str, rel))
            return
        if path == "/api/git/status":
            path_str = (query.get("path") or [""])[0]
            self._json(200, self.remote.git_status(path_str))
            return
        if path == "/api/git/diff":
            path_str = (query.get("path") or [""])[0]
            rel = (query.get("file") or [""])[0]
            self._json(200, self.remote.git_diff(path_str, rel))
            return
        if path == "/api/stats":
            self._json(200, self.remote.stats())
            return
        if path == "/api/archive":
            self._json(200, self.remote.archive_list())
            return
        if path == "/api/git/log":
            path_str = (query.get("path") or [""])[0]
            self.remote.workspace_root(path_str)
            rows = core.git_log(path_str, 12)
            self._json(200, {"commits": [
                {"sha": sha, "date": when, "subject": subject, "author": author}
                for sha, when, subject, author in rows
            ]})
            return
        if path == "/api/session/intro":
            session_path = (query.get("path") or [""])[0]
            self._json(200, self.remote.session_intro(session_path))
            return
        if path == "/api/session/related":
            session_path = (query.get("path") or [""])[0]
            self._json(200, {"related": self.remote.related_sessions(session_path)})
            return
        if path == "/api/session/markdown":
            session_path = (query.get("path") or [""])[0]
            self._json(200, {"markdown": self.remote.session_markdown(session_path)})
            return
        if path == "/api/live":
            with self.remote.lock:
                lives = [live.info() for live in self.remote.lives.values()]
            self._json(200, {"sessions": lives})
            return
        match = re.fullmatch(r"/api/live/([0-9a-f]+)/events", path)
        if match:
            try:
                live = self.remote.get_live(match.group(1))
            except KeyError:
                self._json(404, {"error": "会话不存在"})
                return
            since_raw = (query.get("since") or ["0"])[0]
            try:
                since = int(since_raw)
            except ValueError:
                since = 0
            live.last_poll = time.time()
            events, seq, alive = live.events_since(since)
            self._json(200, {"events": events, "seq": seq, "alive": alive})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        raw_body = self._read_body()
        if not self._authorized(query):
            self._json(401, {"error": "unauthorized"})
            return
        if path not in PIN_EXEMPT and not self.remote.pin_ok(self._pin(query)):
            self._json(401, {"error": "pin required", "pin": True})
            return
        try:
            self._post_api(path, self._parse_json(raw_body))
        except FileNotFoundError as exc:
            self._json(400, {"error": str(exc)})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except KeyError as exc:
            self._json(404, {"error": str(exc).strip("'")})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def _post_api(self, path: str, data: dict) -> None:
        remote = self.remote
        if path == "/api/auth/pin/verify":
            token = remote.verify_pin(str(data.get("pin") or ""))
            if not token:
                raise ValueError("PIN 错误")
            self._json(200, {"ok": True, "pinToken": token})
            return
        if path == "/api/auth/pin/verify-device":
            token = remote.verify_device(str(data.get("secret") or ""))
            if not token:
                raise ValueError("此设备未授权")
            self._json(200, {"ok": True, "pinToken": token})
            return
        if path == "/api/auth/pin/set":
            pin = str(data.get("pin") or "")
            if not (pin.isdigit() and 4 <= len(pin) <= 8):
                raise ValueError("PIN 需为 4-8 位数字")
            device = data.get("deviceSecret") or None
            remote.set_pin(pin, str(device) if device else None)
            self._json(200, {"ok": True, "pinToken": remote.verify_pin(pin)})
            return
        if path == "/api/auth/pin/clear":
            remote.clear_pin()
            self._json(200, {"ok": True})
            return
        if path == "/api/auth/device/register":
            remote.register_device(str(data.get("secret") or ""))
            self._json(200, {"ok": True})
            return
        if path == "/api/token/rotate":
            self._json(200, {"ok": True, "token": remote.rotate_token()})
            return
        if path == "/api/session/delete":
            remote.delete_session(str(data.get("path") or ""))
            self._json(200, {"ok": True})
            return
        if path == "/api/session/favorite":
            favorites = remote.set_favorite(
                str(data.get("path") or ""), bool(data.get("favorite"))
            )
            self._json(200, {"ok": True, "favorites": favorites})
            return
        if path == "/api/session/rename":
            aliases = remote.set_alias(
                str(data.get("path") or ""), str(data.get("name") or "")
            )
            self._json(200, {"ok": True, "aliases": aliases})
            return
        if path == "/api/git/action":
            self._json(200, remote.git_action(
                str(data.get("path") or ""), str(data.get("action") or "")
            ))
            return
        if path == "/api/git/commit":
            self._json(200, remote.git_commit(
                str(data.get("path") or ""), str(data.get("message") or "")
            ))
            return
        if path == "/api/git/worktree":
            self._json(200, remote.git_worktree(
                str(data.get("path") or ""), str(data.get("branch") or "")
            ))
            return
        if path == "/api/archive/restore":
            self._json(200, remote.archive_restore(str(data.get("path") or "")))
            return
        if path == "/api/archive/restore-all":
            self._json(200, core.restore_all_archived())
            return
        if path == "/api/archive/delete":
            self._json(200, remote.archive_delete(str(data.get("path") or "")))
            return
        if path == "/api/clean":
            self._json(200, remote.clean(data.get("days"), str(data.get("mode") or "archive")))
            return
        if path == "/api/open":
            self._json(200, remote.open_target(
                str(data.get("path") or ""), str(data.get("target") or "")
            ))
            return
        if path == "/api/launch":
            workdir = str(data.get("path") or "")
            if core.norm_key(workdir) not in remote.known_paths():
                raise ValueError("未知工作区")
            if not Path(workdir).exists():
                raise FileNotFoundError("工作区不存在")
            session_path = data.get("session") or None
            name = data.get("name") or None
            pid = remote.launcher(str(workdir), session_path, data.get("mode") or "window", name)
            self._json(200, {"pid": pid})
            return
        if path == "/api/live/start":
            workdir = str(data.get("path") or "")
            session_path = data.get("session") or None
            title = str(data.get("title") or core.base_name(workdir))
            info = remote.start_live(workdir, session_path, title)
            self._json(200, info)
            return
        match = re.fullmatch(r"/api/live/([0-9a-f]+)/(send|stop|handoff)", path)
        if not match:
            self._json(404, {"error": "not found"})
            return
        sid, action = match.groups()
        if action == "stop":
            remote.stop_live(sid)
            self._json(200, {"ok": True})
            return
        if action == "handoff":
            self._json(200, remote.handoff(sid))
            return
        live = remote.get_live(sid)
        command = data.get("command")
        if not isinstance(command, dict):
            raise ValueError("缺少 command")
        ctype = command.get("type")
        if ctype not in ALLOWED_COMMANDS:
            raise ValueError(f"不支持的命令：{ctype}")
        live.send(command)
        self._json(200, {"ok": True})

class Tunnel:
    """Optional cloudflared quick tunnel for access outside the LAN."""

    def __init__(self, port: int, on_url=None, binary: str = "cloudflared") -> None:
        self.port = port
        self.on_url = on_url
        self.binary = binary
        self.url: str | None = None
        self.proc: subprocess.Popen | None = None

    def start(self) -> bool:
        exe = shutil.which(self.binary)
        if not exe:
            return False
        kwargs = {}
        if core.IS_WIN:
            kwargs["creationflags"] = core.CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            [exe, "tunnel", "--url", f"http://127.0.0.1:{self.port}", "--no-autoupdate"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **kwargs,
        )
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def _read(self) -> None:
        proc = self.proc
        if proc is None or proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                if self.url:
                    continue
                match = TUNNEL_URL_RE.search(line)
                if match:
                    self.url = match.group(0)
                    if self.on_url:
                        self.on_url(self.url)
        except Exception:
            pass

    def stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass


def serve(
    host: str = DEFAULT_HOST,
    port: int | None = None,
    token: str | None = None,
    tunnel: bool = False,
    pi_cmd: str | None = None,
) -> None:
    """Run the remote server in the foreground and print reachable URLs."""
    cfg = load_config()
    srv = RemoteServer(host, port or int(cfg.get("port") or DEFAULT_PORT), token, pi_cmd)
    srv.start()
    print(f"[pi-remote] 令牌：{srv.token}")
    for url in srv.urls():
        print(f"[pi-remote] 本地/局域网：{url}")
    if tunnel:
        tun = Tunnel(srv.port, on_url=lambda u: print(f"[pi-remote] 公网隧道：{u}?token={srv.token}"))
        if tun.start():
            print("[pi-remote] cloudflared 已启动，等待隧道地址…")
        else:
            print("[pi-remote] 未找到 cloudflared，跳过隧道（安装后重试或使用 Tailscale）")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[pi-remote] 已停止")
    finally:
        srv.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pi Workspaces 手机/网页远控")
    parser.add_argument("--host", default=DEFAULT_HOST, help="监听地址（默认所有网卡，令牌保护；--host 127.0.0.1 仅本机）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8765）")
    parser.add_argument("--token", default=None, help="覆盖自动生成的访问令牌")
    parser.add_argument("--tunnel", action="store_true", help="通过 cloudflared 快速隧道暴露到公网")
    parser.add_argument("--pi", dest="pi_cmd", default=None, help="pi 可执行文件路径")
    parser.add_argument("--print-token", action="store_true", help="只打印访问令牌后退出")
    args = parser.parse_args(argv)
    if args.print_token:
        print(load_config()["token"])
        return 0
    serve(args.host, args.port, args.token, args.tunnel, args.pi_cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
