import json
import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import core
tmp = tempfile.mkdtemp(prefix="pi-test-")
core.STATE_DIR = Path(tmp); core.STATE_PATH = Path(tmp)/"state.json"; core.CACHE_PATH = Path(tmp)/"cache.json"
import app

a = app.PiWorkspaces(); a.withdraw()
deadline = time.time() + 8
while time.time() < deadline and not a.workspaces:
    a.update(); time.sleep(0.02)
assert a.workspaces, "workspaces"
ws = a.workspaces[0]
a._select(ws.key); a.update()
assert a._session_cards, "cards"
query = ws.sessions[0].title[:4]
a.search.insert(0, query); a._render_sessions(); a.update()
visible = [c for c in a._session_cards.values() if c.winfo_manager()]
assert visible, "search found nothing"
print("search visible", len(visible), "of", len(a._session_cards))
a.search.delete(0, "end"); a._render_sessions(); a.update()

fake = Path(tmp) / "fake.jsonl"
fake.write_text(json.dumps({"type": "session", "id": "fake", "cwd": str(ws.path), "timestamp": "2026-12-07T00:00:00Z"}) + "\n")
s = core.Session(path=str(fake), id="fake", cwd=ws.path, title="fake", name="", model="m", created=0, updated=time.time(), messages=1, size=fake.stat().st_size)
ws.sessions.insert(0, s); a.sessions.append(s)
app.messagebox.askyesno = lambda *args, **kwargs: True
a._delete_session(s)
assert not fake.exists(), "recycle failed"
print("delete ok")

assert "--name" in core.build_pi_command(None, "named chat")
print("command ok", core.build_pi_command(None, "named chat"))
print("bindings", bool(a.bind("<Control-f>")), bool(a.bind("<F5>")))
a.destroy()
print("test ok")
