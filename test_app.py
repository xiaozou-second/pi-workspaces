import json
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core

tmp = tempfile.mkdtemp(prefix="pi-test-")
core.STATE_DIR = Path(tmp)
core.STATE_PATH = Path(tmp) / "state.json"
core.CACHE_PATH = Path(tmp) / "cache.json"

import app

a = app.PiWorkspaces()
a.withdraw()
deadline = time.time() + 8
while time.time() < deadline and not a.workspaces:
    a.update()
    time.sleep(0.02)
assert a.workspaces, "workspaces"
ws = max(a.workspaces, key=lambda item: len(item.sessions))
a._select(ws.key)
a.update()
assert a._session_cards, "cards"

# Selection must reuse row widgets instead of rebuilding the sidebar.
row_frames = {key: id(entry["frame"]) for key, entry in a._ws_rows.items()}
first_card = next(iter(a._session_cards.values()))
other = next(item for item in a.workspaces if item.key != ws.key)
a._select(other.key)
a.update()
a._select(ws.key)
a.update()
assert {key: id(entry["frame"]) for key, entry in a._ws_rows.items()} == row_frames, "rows rebuilt"
assert next(iter(a._session_cards.values())) is first_card, "card pool not reused"

# Selecting a row must not move rows or reset the sidebar scroll position.
positions = {key: (entry["frame"].winfo_y(), entry["frame"].winfo_width()) for key, entry in a._ws_rows.items()}
a.ws_scroll._parent_canvas.yview_moveto(0.35)
a.update()
view = a.ws_scroll._parent_canvas.yview()
a._select(other.key)
a.update()
assert {key: (entry["frame"].winfo_y(), entry["frame"].winfo_width()) for key, entry in a._ws_rows.items()} == positions, "rows moved"
assert a.ws_scroll._parent_canvas.yview() == view, "sidebar scrolled"
a._select(ws.key)
a.update()
print("selection reuse ok", len(row_frames), "rows", len(a._session_cards), "cards")

query = ws.sessions[0].title[:4]
a.search.insert(0, query)
a._render_sessions()
a.update()
visible = [c for c in a._session_cards.values() if c.frame.winfo_manager()]
assert visible, "search found nothing"
print("search visible", len(visible), "of", len(a._session_cards))
a.search.delete(0, "end")
a._render_sessions()
a.update()

a.search.insert(0, "zzz-no-such-session")
a._render_sessions()
a.update()
assert not any(c.frame.winfo_manager() for c in a._session_cards.values()), "empty state"
assert a._empty_label is not None and a._empty_label.winfo_manager()
a.search.delete(0, "end")
a._render_sessions()
a.update()

fake = Path(tmp) / "fake.jsonl"
fake.write_text(json.dumps({"type": "session", "id": "fake", "cwd": str(ws.path), "timestamp": "2026-12-07T00:00:00Z"}) + "\n")
s = core.Session(path=str(fake), id="fake", cwd=ws.path, title="fake", name="", model="m", created=0, updated=time.time(), messages=1, size=fake.stat().st_size)
ws.sessions.insert(0, s)
a.sessions.append(s)
app.messagebox.askyesno = lambda *args, **kwargs: True
a._delete_session(s)
assert not fake.exists(), "recycle failed"
assert s.path not in a._session_cards, "deleted card still mapped"
print("delete ok")

# Unchanged state and cache must not be rewritten.
core.save_state(a.ui_state)
state_mtime = core.STATE_PATH.stat().st_mtime_ns
core.save_state(a.ui_state)
assert core.STATE_PATH.stat().st_mtime_ns == state_mtime, "state rewritten"
core.scan_sessions()
cache_mtime = core.CACHE_PATH.stat().st_mtime_ns
core.scan_sessions()
assert core.CACHE_PATH.stat().st_mtime_ns == cache_mtime, "cache rewritten"
print("io dedupe ok")

# One scandir per session folder must see exactly the files glob() sees.
sessions_root = core.AGENT_DIR / "sessions"
expected = {str(p) for p in sessions_root.glob("*/*.jsonl")}
walked = {str(p) for p, _ in core._session_files(sessions_root)}
assert walked == expected, f"walk mismatch {len(walked)} vs {len(expected)}"
print("scan walk ok", len(walked))

# Never schedule more than one queue poller; each queued item used to add one.
def poll_chains() -> int:
    ids = a.tk.splitlist(a.tk.call("after", "info"))
    return sum(1 for i in ids if "poll_queue" in str(a.tk.call("after", "info", i)))

a.queue.put({"kind": "stats", "data": None})
a.queue.put({"kind": "scan", "sessions": a.sessions, "stats": None})
for _ in range(20):
    a.update()
    time.sleep(0.01)
assert poll_chains() == 1, f"poll chains {poll_chains()}"
print("poll loop ok")

# Re-rendering unchanged main content must not touch any widget options.
a._render_main()
configured = []
real_configure = tk.Misc.configure

def counting_configure(widget, cnf=None, **kw):
    configured.append(widget)
    return real_configure(widget, cnf, **kw)

tk.Misc.configure = counting_configure
try:
    a._render_main()
finally:
    tk.Misc.configure = real_configure
assert not configured, f"{len(configured)} redundant configures"
print("render dedupe ok")

assert "--name" in core.build_pi_command(None, "named chat")
print("command ok", core.build_pi_command(None, "named chat"))
print("bindings", bool(a.bind("<Control-f>")), bool(a.bind("<F5>")))
a.destroy()

# A fresh install with no sessions must still show the empty state; run it in a
# child process so Tk has only one root interpreter.
empty_test = '''
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import core
tmp = Path(tempfile.mkdtemp(prefix="pi-empty-"))
core.STATE_DIR = tmp
core.STATE_PATH = tmp / "state.json"
core.CACHE_PATH = tmp / "cache.json"
core.load_cached_sessions = lambda: []
core.scan_sessions = lambda *a, **k: []
import app
a = app.PiWorkspaces()
a.withdraw()
assert a.main_empty.winfo_manager() == "grid"
assert a._ws_empty is not None and a._ws_empty.winfo_manager()
a.scanning = True
a._scan()
assert a._scan_again
a.scanning = False
a._scan_again = False
a.destroy()
print("empty state ok")
'''
proc = subprocess.run(
    [sys.executable, "-c", empty_test, str(Path(__file__).resolve().parent)],
    capture_output=True, text=True, timeout=30,
)
assert proc.returncode == 0, proc.stderr
print(proc.stdout.strip())

print("test ok")
