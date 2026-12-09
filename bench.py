"""Measure startup, selection and filtering costs."""

import subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core

tmp = tempfile.mkdtemp(prefix="pi-bench-")
core.STATE_DIR = Path(tmp)
core.STATE_PATH = Path(tmp) / "state.json"
core.CACHE_PATH = Path(tmp) / "cache.json"

import app
from theme import MAX_SESSION_CARDS

t = time.perf_counter()
subprocess.run(
    [sys.executable, "-c", "import app"],
    cwd=str(Path(__file__).resolve().parent),
    check=True,
)
print("cold import", round(time.perf_counter() - t, 3))

t0 = time.perf_counter()
a = app.PiWorkspaces()
a.withdraw()
a.update()
print("startup", round(time.perf_counter() - t0, 3))

deadline = time.time() + 8
while time.time() < deadline and not a.workspaces:
    a.update()
    time.sleep(0.02)
print("ready", round(time.perf_counter() - t0, 3), len(a.workspaces), len(a.sessions))

sample = a.workspaces[:8]
for ws in sample:
    a._select(ws.key)
    a.update()

select = []
for ws in sample:
    t = time.perf_counter()
    a._select(ws.key)
    a.update()
    select.append((time.perf_counter() - t) * 1000)
print("select ms", [round(x, 1) for x in select], "max", round(max(select), 1))

a._select(sample[0].key)
a.update()
filters = []
for _ in range(5):
    t = time.perf_counter()
    a._render_sessions()
    a.update()
    filters.append((time.perf_counter() - t) * 1000)
print("filter ms", [round(x, 1) for x in filters])

t = time.perf_counter()
for _ in range(10):
    a._render_workspaces()
a.update()
print("workspace sync ms", round((time.perf_counter() - t) * 100, 1))

t = time.perf_counter()
for _ in range(50):
    core.save_state(a.ui_state)
print("state save (unchanged) ms", round((time.perf_counter() - t) * 1000 / 50, 2))

t = time.perf_counter()
for _ in range(10):
    core.scan_sessions()
print("session scan ms", round((time.perf_counter() - t) * 100, 1))

# Clear the in-memory cache and point at a fresh file to measure a first parse.
core._SCAN_CACHE = None
core.CACHE_PATH = Path(tmp) / "cold-cache.json"
t = time.perf_counter()
core.scan_sessions()
print("cold scan ms", round((time.perf_counter() - t) * 1000, 1))

t = time.perf_counter()
for _ in range(10):
    core.discover_workspaces(a.ui_state, a.sessions)
print("discover ms", round((time.perf_counter() - t) * 100, 1))

# The sidebar builds one canvas per workspace when a scan first lands.
for entry in a._ws_rows.values():
    entry["frame"].destroy()
a._ws_rows.clear()
a._ws_order = []
t = time.perf_counter()
a._render_workspaces()
a.update()
print("sidebar cold ms", round((time.perf_counter() - t) * 1000, 1), len(a.workspaces), "rows")

# First visit to a workspace builds its card widgets from scratch.
for card in a._card_pool:
    card.frame.destroy()
a._card_pool.clear()
a._session_cards.clear()
a._cards_source = None
a._cards_key = None
biggest = max(a.workspaces, key=lambda ws: len(ws.sessions))
a.selected_key = None
t = time.perf_counter()
a._select(biggest.key)
print(
    "cold first batch ms", round((time.perf_counter() - t) * 1000, 1),
    len(a._card_pool), "of", len(biggest.sessions),
)
limit = min(len(biggest.sessions), MAX_SESSION_CARDS)
deadline = time.time() + 5
while len(a._card_pool) < limit and time.time() < deadline:
    a.update()
    time.sleep(0.002)
print("cold full ms", round((time.perf_counter() - t) * 1000, 1), len(a._card_pool))

a.destroy()
