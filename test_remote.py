"""Headless tests for remote.py against a fake pi --mode rpc process."""

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core

tmp = tempfile.mkdtemp(prefix="pi-remote-test-")
core.STATE_DIR = Path(tmp)
core.STATE_PATH = Path(tmp) / "state.json"
core.CACHE_PATH = Path(tmp) / "cache.json"
workdir = Path(tmp) / "proj"
workdir.mkdir()
core.AGENT_DIR = Path(tmp) / "agent"
(core.AGENT_DIR / "sessions").mkdir(parents=True)
session_file = core.AGENT_DIR / "sessions" / "s.jsonl"
session_file.write_text('{"text": "hello-needle inside session"}\n', encoding="utf-8")

# Minimal session record so the workspace shows up via core.scan_sessions().
orig_scan = core.scan_sessions
orig_load = core.load_state
core.scan_sessions = lambda *a, **k: [
    core.Session(
        path=str(session_file), id="sid", cwd=str(workdir), title="测试对话",
        name="", model="fake/model", created=1.0, updated=time.time(),
        messages=2, size=10,
    )
]
core.load_state = lambda: {
    **core.DEFAULT_STATE, "workspaces": [
        {"path": str(workdir), "name": "", "pinned": False, "lastOpened": 0, "added": 0}
    ]
}

import remote

fake_pi = Path(tmp) / "fake_pi.py"
fake_pi.write_text(
    "session_file = " + repr(str(session_file)) + "\n"
    "import json, sys\n"
    "for line in sys.stdin:\n"
    "    try:\n"
    "        cmd = json.loads(line)\n"
    "    except ValueError:\n"
    "        continue\n"
    "    t = cmd.get('type')\n"
    "    cid = cmd.get('id')\n"
    "    if t == 'get_state':\n"
    "        print(json.dumps({'type': 'response', 'id': cid, 'command': 'get_state', 'success': True, 'data': {'sessionId': 'fake', 'isStreaming': False, 'thinkingLevel': 'low', 'model': {'provider': 'fake', 'id': 'model'}, 'sessionFile': str(session_file), 'sessionName': 'Fake'}}), flush=True)\n"
    "    elif t == 'get_messages':\n"
    "        print(json.dumps({'type': 'response', 'id': cid, 'command': 'get_messages', 'success': True, 'data': {'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': '旧问题'}]}, {'role': 'assistant', 'content': [{'type': 'text', 'text': '旧回答'}]}]}}), flush=True)\n"
    "    elif t == 'prompt':\n"
    "        print(json.dumps({'type': 'response', 'id': cid, 'command': 'prompt', 'success': True, 'data': {'disposition': 'queued'}}), flush=True)\n"
    "        print(json.dumps({'type': 'message_start', 'message': {'role': 'assistant'}}), flush=True)\n"
    "        print(json.dumps({'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': 'hello '}}), flush=True)\n"
    "        print(json.dumps({'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': 'world'}}), flush=True)\n"
    "        print(json.dumps({'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'hello world'}]}}), flush=True)\n"
    "        print(json.dumps({'type': 'agent_end', 'messages': [], 'willRetry': False}), flush=True)\n"
    "    elif t == 'abort':\n"
    "        print(json.dumps({'type': 'response', 'id': cid, 'command': 'abort', 'success': True}), flush=True)\n"
    "    elif t == 'extension_ui_response':\n"
    "        print(json.dumps({'type': 'message_end', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'ui=' + str(cmd.get('value'))}]}}), flush=True)\n",
    encoding="utf-8",
)

launches = []
srv = remote.RemoteServer(
    "127.0.0.1", 0, token="test-token-1234567890",
    pi_cmd=[sys.executable, "-u", str(fake_pi)],
    launcher=lambda *a, **k: launches.append((a, k)) or 4242,
)
srv.start()
base = f"http://127.0.0.1:{srv.port}"


CURRENT = {"token": "test-token-1234567890"}


def call(path, method="GET", body=None, token="current", pin=None):
    if token == "current":
        token = CURRENT["token"]
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if token is not None:
        req.add_header("X-Token", token)
    if pin:
        req.add_header("X-Pin", pin)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


try:
    # Auth
    assert call("/api/workspaces", token=None)[0] == 401
    assert call("/api/workspaces", token="wrong")[0] == 401
    with urllib.request.urlopen(base + "/") as res:
        assert b"Pi Workspaces" in res.read()

    # Workspaces
    code, data = call("/api/workspaces")
    assert code == 200, data
    ws = data["workspaces"][0]
    assert ws["name"] == "proj" and ws["sessions"][0]["title"] == "测试对话", ws

    assert "favorites" in data and "aliases" in data, data
    assert ws["git"]["isRepo"] in (True, False)
    assert ws["sessions"][0]["favorite"] is False

    # Favorites + alias are shared with the desktop state file.
    code, data = call("/api/session/favorite", "POST", {"path": str(session_file), "favorite": True})
    assert code == 200 and str(session_file) in data["favorites"], data
    code, data = call("/api/session/rename", "POST", {"path": str(session_file), "name": "手机改名"})
    assert code == 200 and data["aliases"][str(session_file)] == "手机改名", data
    code, data = call("/api/session/favorite", "POST", {"path": str(session_file), "favorite": False})
    assert code == 200 and str(session_file) not in data["favorites"], data
    code, data = call("/api/session/rename", "POST", {"path": str(session_file), "name": ""})
    assert code == 200 and str(session_file) not in data["aliases"], data
    code, data = call("/api/session/intro?path=" + urllib.parse.quote(str(session_file)))
    assert code == 200 and set(data) == {"first", "last", "files"}, data
    code, data = call("/api/session/markdown?path=" + urllib.parse.quote(str(session_file)))
    assert code == 200 and "markdown" in data, data
    assert call("/api/open", "POST", {"path": str(workdir), "target": "nope"})[0] == 400

    # Launch (desktop)
    code, data = call("/api/launch", "POST", {"path": str(workdir), "session": str(session_file)})
    assert code == 200 and data["pid"] == 4242, data
    assert launches and launches[0][0][0] == str(workdir)
    assert call("/api/launch", "POST", {"path": str(Path(tmp) / "nope")})[0] == 400
    assert call("/api/launch", "POST", {"path": "/etc"})[0] == 400

    # Live session
    code, info = call("/api/live/start", "POST", {"path": str(workdir), "session": str(session_file), "title": "t"})
    assert code == 200 and info["id"], info
    sid = info["id"]
    code, data = call(f"/api/live/{sid}/send", "POST", {"command": {"type": "get_state", "id": "1"}})
    assert code == 200, data
    assert call(f"/api/live/{sid}/send", "POST", {"command": {"type": "evil"}})[0] == 400

    deadline = time.time() + 5
    events = []
    seq = 0
    while time.time() < deadline:
        _, data = call(f"/api/live/{sid}/events?since={seq}")
        events.extend(data["events"])
        seq = data["seq"]
        if any(e.get("type") == "response" and e.get("command") == "get_state" for e in events):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("get_state response never arrived")

    call(f"/api/live/{sid}/send", "POST", {"command": {"type": "prompt", "id": "2", "message": "hi"}})
    deadline = time.time() + 5
    while time.time() < deadline:
        _, data = call(f"/api/live/{sid}/events?since={seq}")
        events.extend(data["events"])
        seq = data["seq"]
        if any(e.get("type") == "agent_end" for e in events):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("prompt events never arrived")
    deltas = "".join(
        e["assistantMessageEvent"]["delta"]
        for e in events
        if e.get("type") == "message_update"
    )
    assert deltas == "hello world", deltas

    # Stop
    assert call(f"/api/live/{sid}/stop", "POST", {})[0] == 200
    _, data = call("/api/live")
    assert data["sessions"] == []

    # ---------- full-text search ----------
    code, data = call("/api/search?q=needle")
    assert code == 200 and data["results"], data
    hit = data["results"][0]
    assert hit["path"] == str(session_file) and "needle" in hit["snippet"], hit
    code, data = call("/api/search?q=x")
    assert code == 200 and data["results"] == []
    assert "score" in hit

    # ---------- related sessions ----------
    code, data = call("/api/session/related?path=" + urllib.parse.quote(str(session_file)))
    assert code == 200 and data["related"] == [], data
    code, data = call("/api/session/related?path=" + urllib.parse.quote(str(session_file) + ".nope"))
    assert code == 400, (code, data)

    # ---------- files & git ----------
    import subprocess as _sp
    def git(*args):
        _sp.run(["git", "-C", str(workdir), *args], check=True, capture_output=True)
    try:
        git("init", "-q")
        git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
        (workdir / "tracked.txt").write_text("line1\nline2\n", encoding="utf-8")
        git("add", "tracked.txt")
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
        (workdir / "tracked.txt").write_text("line1\nline2 changed\nline3\n", encoding="utf-8")
        (workdir / "new.txt").write_text("brand new\n", encoding="utf-8")
        code, data = call(f"/api/files?path={urllib.parse.quote(str(workdir))}")
        assert code == 200, data
        names = [e["name"] for e in data["entries"]]
        assert "tracked.txt" in names and "new.txt" in names, names
        code, data = call(f"/api/file?path={urllib.parse.quote(str(workdir))}&file=tracked.txt")
        assert code == 200 and "line2 changed" in data["content"] and not data["binary"], data
        code, data = call(f"/api/file?path={urllib.parse.quote(str(workdir))}&file=../../outside.txt")
        assert code == 400, (code, data)
        code, data = call(f"/api/git/status?path={urllib.parse.quote(str(workdir))}")
        assert code == 200 and data["isRepo"] and data["branch"], data
        changed = {f["path"]: f["code"] for f in data["files"]}
        assert "tracked.txt" in changed and "new.txt" in changed, changed
        code, data = call(f"/api/git/diff?path={urllib.parse.quote(str(workdir))}&file=tracked.txt")
        assert code == 200 and "line2 changed" in data["diff"], data
        code, data = call("/api/git/status?path=" + urllib.parse.quote("/etc"))
        assert code == 400, (code, data)
        assert data is not None
        assert "ahead" in call(f"/api/git/status?path={urllib.parse.quote(str(workdir))}")[1]
        code, data = call("/api/git/log?path=" + urllib.parse.quote(str(workdir)))
        assert code == 200 and data["commits"] and data["commits"][0]["subject"] == "init", data
        code, data = call("/api/git/commit", "POST", {"path": str(workdir), "message": "from phone"})
        assert code == 200 and data["ok"], data
        code, data = call("/api/git/log?path=" + urllib.parse.quote(str(workdir)))
        assert data["commits"][0]["subject"] == "from phone", data
        code, data = call("/api/git/worktree", "POST", {"path": str(workdir), "branch": "wt-test"})
        assert code == 200 and Path(data["path"]).is_dir(), data
        assert call("/api/git/worktree", "POST", {"path": str(workdir), "branch": "bad/../name"})[0] == 400
        code, data = call("/api/files?path=" + urllib.parse.quote(str(workdir)) + "&dir=..")
        assert code == 400, (code, data)
    except FileNotFoundError:
        pass  # git missing: skip

    # ---------- stats / archive / clean ----------
    code, data = call("/api/stats")
    assert code == 200 and {"workspaces", "sessions", "days", "models"} <= set(data), data
    old_file = Path(core.AGENT_DIR) / "sessions" / "old.jsonl"
    old_file.write_text(
        json.dumps({"type": "session", "id": "old", "cwd": str(workdir), "timestamp": "2026-01-01T00:00:00Z"}) + "\n"
        + json.dumps({"type": "message", "message": {"role": "user", "content": "老问题"}}) + "\n",
        encoding="utf-8",
    )
    old_session = core.Session(
        path=str(old_file), id="old", cwd=str(workdir), title="老对话", name="",
        model="", created=0, updated=time.time() - 60 * 86400, messages=1,
        size=old_file.stat().st_size,
    )
    saved_scan = core.scan_sessions
    core.scan_sessions = lambda *a, **k: [old_session]
    try:
        code, data = call("/api/clean", "POST", {"days": 30, "mode": "archive"})
        assert code == 200 and data["done"] == 1, data
        assert not old_file.exists()
        code, data = call("/api/archive")
        assert code == 200 and data["count"] == 1, data
        assert data["sessions"][0]["title"] == "老问题"
        archived_path = data["sessions"][0]["path"]
        code, data = call("/api/archive/restore", "POST", {"path": archived_path})
        assert code == 200 and old_file.exists(), data
        call("/api/clean", "POST", {"days": 30, "mode": "archive"})
        code, data = call("/api/archive/restore-all", "POST", {})
        assert code == 200 and data["restored"] == 1, data
        assert old_file.exists()
        assert call("/api/clean", "POST", {"days": 30, "mode": "weird"})[0] == 400
        assert call("/api/clean", "POST", {"days": 0, "mode": "archive"})[0] == 400
    finally:
        core.scan_sessions = saved_scan

    # ---------- PWA assets ----------
    with urllib.request.urlopen(base + "/manifest.webmanifest", timeout=5) as res:
        manifest = json.loads(res.read().decode())
    assert manifest["display"] == "standalone" and len(manifest["icons"]) >= 2, manifest
    with urllib.request.urlopen(base + "/sw.js", timeout=5) as res:
        assert b"fetch" in res.read()
    with urllib.request.urlopen(base + "/icon-192.png", timeout=5) as res:
        assert res.headers.get("Content-Type") == "image/png" and len(res.read()) > 100

    # ---------- SSE stream ----------
    code, info = call("/api/live/start", "POST", {"path": str(workdir), "title": "sse"})
    assert code == 200, info
    sse_id = info["id"]
    import socket
    parsed = urllib.parse.urlsplit(base)
    sock = socket.create_connection((parsed.hostname, parsed.port), timeout=5)
    sock.sendall((
        f"GET /api/live/{sse_id}/stream?since=0&token=test-token-1234567890 HTTP/1.1\r\n"
        f"Host: {parsed.hostname}\r\nAccept: text/event-stream\r\n\r\n"
    ).encode())
    sock.settimeout(4)
    chunks = b""
    deadline = time.time() + 4
    while b"data:" not in chunks and time.time() < deadline:
        try:
            part = sock.recv(4096)
        except socket.timeout:
            break
        if not part:
            break
        chunks += part
    sock.close()
    assert b"text/event-stream" in chunks and b'"response"' in chunks, chunks[:200]
    call(f"/api/live/{sse_id}/stop", "POST", {})

    # ---------- session delete (sandboxed, never touches real sessions) ----------
    import core as _core
    agent_tmp = Path(tmp) / "agent"
    sess_dir = agent_tmp / "sessions" / "proj"
    sess_dir.mkdir(parents=True)
    victim = sess_dir / "victim.jsonl"
    victim.write_text("{}\n", encoding="utf-8")
    trashed = []
    orig_agent_dir, orig_recycle = _core.AGENT_DIR, _core.recycle_file
    _core.AGENT_DIR = agent_tmp
    _core.recycle_file = lambda p: trashed.append(p)
    try:
        code, data = call("/api/session/delete", "POST", {"path": str(victim)})
        assert code == 200 and trashed and str(trashed[0]).endswith("victim.jsonl"), (code, data)
        code, data = call("/api/session/delete", "POST", {"path": str(_core.STATE_PATH)})
        assert code == 400, (code, data)
        code, data = call("/api/session/delete", "POST", {"path": str(sess_dir / "nope.jsonl")})
        assert code == 400, (code, data)
    finally:
        _core.AGENT_DIR, _core.recycle_file = orig_agent_dir, orig_recycle

    # ---------- PIN lock + device unlock ----------
    code, data = call("/api/auth/status")
    assert code == 200 and data["pinRequired"] is False, data
    code, data = call("/api/auth/pin/set", "POST", {"pin": "2468", "deviceSecret": "dev-secret-1"})
    assert code == 200 and data.get("pinToken"), data
    pin_token = data["pinToken"]
    code, data = call("/api/workspaces")
    assert code == 401 and data.get("pin") is True, data
    code, data = call("/api/workspaces", pin=pin_token)
    assert code == 200, data
    code, data = call("/api/auth/pin/verify", "POST", {"pin": "0000"})
    assert code == 400, data
    code, data = call("/api/auth/pin/verify", "POST", {"pin": "2468"})
    assert code == 200 and data.get("pinToken"), data
    code, data = call("/api/auth/pin/verify-device", "POST", {"secret": "wrong"})
    assert code == 400, data
    code, data = call("/api/auth/pin/verify-device", "POST", {"secret": "dev-secret-1"})
    assert code == 200 and data.get("pinToken"), data
    code, data = call("/api/auth/status")
    assert data["pinRequired"] is True and data["deviceRegistered"] is True, data
    code, data = call("/api/auth/pin/clear", "POST", {"pin": "2468"}, pin=pin_token)
    assert code == 200, data
    assert call("/api/workspaces")[0] == 200

    # ---------- token rotation ----------
    code, data = call("/api/token/rotate", "POST", {})
    assert code == 200 and data.get("token") and data["token"] != "test-token-1234567890", data
    new_token = data["token"]
    assert call("/api/workspaces", token="test-token-1234567890")[0] == 401
    assert call("/api/workspaces", token=new_token)[0] == 200
    CURRENT["token"] = new_token

    # Cross-check the token via cookie on / (old token is invalid after rotation)

    # Handoff: stop the RPC child and reopen the session in a desktop terminal.
    launches.clear()
    code, info = call("/api/live/start", "POST", {"path": str(workdir), "title": "handoff"})
    assert code == 200, info
    hid = info["id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        _, data = call("/api/live")
        if data["sessions"] and data["sessions"][0]["session_path"] == str(session_file):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("session_file was not captured from get_state")
    code, data = call(f"/api/live/{hid}/handoff", "POST", {})
    assert code == 200 and data["opened"] and data["session"] == str(session_file), data
    assert launches and launches[-1][0][:3] == (str(workdir), str(session_file), "window"), launches
    _, data = call("/api/live")
    assert data["sessions"] == []

    # Cross-check the token via cookie on /
    req = urllib.request.Request(base + "/?token=" + new_token)
    with urllib.request.urlopen(req) as res:
        assert "pw_token=" in res.headers.get("Set-Cookie", "")
    print("remote tests ok")
finally:
    srv.stop()
    core.scan_sessions = orig_scan
    core.load_state = orig_load
