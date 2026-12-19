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

from theme import CARD, CARD_BATCH, CARD_HOVER, MAX_SESSION_CARDS

a = app.PiWorkspaces()
a.geometry("1200x780+3000+3000")
a.update()
deadline = time.time() + 8
while time.time() < deadline and (not a.workspaces or a.scanning):
    a.update()
    time.sleep(0.02)
assert a.workspaces, "workspaces"
assert a._exists, "existence map"
ws = max(a.workspaces, key=lambda item: len(item.sessions))
a._select(ws.key)
a.update()
assert a._session_cards, "cards"


def drain_cards(target):
    limit = min(len(target), MAX_SESSION_CARDS)
    deadline = time.time() + 5
    while len(a._card_pool) < limit and time.time() < deadline:
        a.update()
        time.sleep(0.005)
    assert len(a._card_pool) == limit, (len(a._card_pool), limit)


# A fresh click must build only one batch inline; timers fill the rest.
for card in a._card_pool:
    card.frame.destroy()
a._card_pool.clear()
a._session_cards.clear()
a._cards_source = None
a._cards_key = None
a.selected_key = None
a._select(ws.key)
expected = min(len(ws.sessions), MAX_SESSION_CARDS)
assert len(a._card_pool) == min(expected, CARD_BATCH), f"first batch {len(a._card_pool)}"

# Switching away mid-growth drops the remaining batches.
small = min(a.workspaces, key=lambda item: len(item.sessions))
a._select(small.key)
assert a._card_after is None and a._card_target is small.sessions
pooled = len(a._card_pool)
for _ in range(5):
    a.update()
    time.sleep(0.01)
assert len(a._card_pool) == pooled, "growth continued after switch"
a._select(ws.key)
drain_cards(ws.sessions)
assert len(a._session_cards) == expected, (len(a._session_cards), expected)
print("progressive cards ok", CARD_BATCH, "->", expected)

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

# Selecting a row must not move rows, and must reveal the selected one.
positions = {key: (entry["frame"].winfo_y(), entry["frame"].winfo_width()) for key, entry in a._ws_rows.items()}
a.ws_scroll._parent_canvas.yview_moveto(0.35)
a.update()
last = a.workspaces[-1]
a._select(last.key)
a.update()
assert {key: (entry["frame"].winfo_y(), entry["frame"].winfo_width()) for key, entry in a._ws_rows.items()} == positions, "rows moved"
canvas = a.ws_scroll._parent_canvas
row = a._ws_rows[last.key]["frame"]
top = canvas.canvasy(0)
assert row.winfo_y() >= top - 1, "selection above viewport"
assert row.winfo_y() + row.winfo_height() <= top + canvas.winfo_height() + 1, "selection below viewport"
a._select(ws.key)
a.update()
print("selection reuse ok", len(row_frames), "rows", len(a._session_cards), "cards")

# Wheel scrolling works with X11 buttons 4/5 and with MouseWheel elsewhere;
# the thin overlay scrollbar keeps its thumb inside the track. Only runs when
# the sidebar actually overflows, which depends on the window height.
canvas = a.ws_scroll._parent_canvas
canvas.yview_moveto(0)
a.update()
row = next(iter(a._ws_rows.values()))["frame"]
if a.ws_scroll.winfo_reqheight() > canvas.winfo_height() + 2:
    x, y = row.winfo_rootx() + 30, row.winfo_rooty() + 20
    row.event_generate("<Button-5>", x=30, y=20, rootx=x, rooty=y)
    a.update()
    down = canvas.yview()[0]
    assert down > 0, "wheel down did not scroll"
    row.event_generate("<Button-4>", x=30, y=20, rootx=x, rooty=y)
    a.update()
    assert canvas.yview()[0] < down, "wheel up did not scroll"
    row.event_generate("<MouseWheel>", delta=-120, x=30, y=20, rootx=x, rooty=y)
    a.update()
    assert canvas.yview()[0] > 0, "MouseWheel did not scroll"
    bar = a.ws_scroll._bar
    assert bar.winfo_manager() == "grid" and bar.winfo_width() > 0
    left, top, right, bottom = bar.bbox(a.ws_scroll._thumb)
    assert 0 <= top < bottom <= canvas.winfo_height() + 1, (top, bottom)
    assert 0 <= left < right <= bar.winfo_width()
    canvas.yview_moveto(0)
    print("wheel scroll ok")
else:
    print("wheel scroll skipped (sidebar fits)")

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

# Global scope searches every workspace and tags each card with its owner.
other = next(item for item in a.workspaces if item.key != ws.key and item.sessions)
target = other.sessions[0]
probe_query = target.title[:6]
a.search.insert(0, probe_query)
a._on_scope("全部工作区")
a.update()
assert a.search_all
hit = next(
    (c for c in a._visible_cards if c.session is not None and c.session.path == target.path),
    None,
)
assert hit is not None, f"global miss for {probe_query!r}"
assert other.name in hit.meta_text, hit.meta_text
assert a._first_result() is not None
assert a.search_count.cget("text").endswith("条")
a._on_scope("本工作区")
a.update()
assert not a.search_all
assert all(c.session.key == ws.key for c in a._visible_cards if c.session), "scope leak"
a.search.delete(0, "end")
a._render_sessions()
a.update()
print("global search ok")

# Hits from workspaces missing from the sidebar still open and stay labelled.
ghost_path = str(Path(tmp) / "ghost-workspace")
ghost = core.Session(
    path=str(Path(tmp) / "ghost.jsonl"), id="ghost", cwd=ghost_path,
    title="ghost chat", name="", model="m", created=0, updated=time.time(),
    messages=1, size=1,
)
a.sessions.append(ghost)
a.search.insert(0, "ghost chat")
a._on_scope("全部工作区")
a.update()
ghost_card = next(c for c in a._visible_cards if c.session is ghost)
assert "ghost-workspace" in ghost_card.meta_text, ghost_card.meta_text
assert a._first_result() is not None
a._on_scope("本工作区")
a.search.delete(0, "end")
a._render_sessions()
a.sessions.remove(ghost)
a.update()
print("unlisted hits ok")

# Arrow keys walk the sidebar selection.
a._select(a.workspaces[0].key)
a.update()
a._move_selection(1)
assert a.selected_key == a.workspaces[1].key
a._move_selection(-1)
assert a.selected_key == a.workspaces[0].key
print("keyboard nav ok")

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

# The parsed scan cache stays in memory; repeat scans must not re-read the file.
core._SCAN_CACHE = None
core.scan_sessions()
reloaded = []
real_load = core.load_json
core.load_json = lambda path, default: (reloaded.append(path), real_load(path, default))[1]
try:
    core.scan_sessions()
finally:
    core.load_json = real_load
assert core.CACHE_PATH not in reloaded, "scan cache re-read"
print("scan cache ok")

# Folder checks run in the scan worker; discover must honor the passed map.
missing = str(Path(tmp) / "missing-workspace")
found = core.existing_paths([missing, str(Path(tmp))])
assert found[core.norm_key(missing)] is False
assert found[core.norm_key(str(Path(tmp)))] is True
probe_state = {"workspaces": [{"path": missing}], "hidden": [], "autoDiscover": False}
by_map, _ = core.discover_workspaces(probe_state, [], found)
by_stat, _ = core.discover_workspaces(probe_state, [])
assert by_map[0].exists is False and by_stat[0].exists is False
print("existence map ok")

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

# Launch helpers resolve pi/terminal once per process; both sit behind slow
# PATH globs and desktop-settings subprocesses.
which_calls = []
real_which = core.shutil.which
core._PI_PATH = None

def counting_which(name):
    which_calls.append(name)
    return real_which(name)

core.shutil.which = counting_which
try:
    core.pi_path()
    resolved = len(which_calls)
    core.pi_path()
    assert len(which_calls) == resolved, "pi path not cached"
finally:
    core.shutil.which = real_which
    core._PI_PATH = None

core._KIND_CACHE.clear()
link_calls = []
real_links = core._link_names
core._link_names = lambda path: (link_calls.append(path), ["x-terminal-emulator", "kitty"])[1]
try:
    assert core.terminal_kind("/usr/bin/x-terminal-emulator") == "kitty"
    assert core.terminal_kind("/usr/bin/x-terminal-emulator") == "kitty"
    assert len(link_calls) == 1, "terminal kind not cached"
finally:
    core._link_names = real_links
    core._KIND_CACHE.clear()
print("launch cache ok")

# Session.key normalizes cwd once; grouping and lookups reuse the result.
fields = ("path", "id", "cwd", "title", "name", "model", "created", "updated", "messages", "size")
probe = core.Session(**{name: getattr(a.sessions[0], name) for name in fields})
normalized = []
real_norm = core.norm_key
core.norm_key = lambda path: (normalized.append(path), real_norm(path))[1]
try:
    first, second = probe.key, probe.key
finally:
    core.norm_key = real_norm
assert first == second and len(normalized) == 1, f"key normalized {len(normalized)}x"
assert probe.blob == f"{probe.title}\n{probe.name}\n{probe.model}".lower()
print("session key cache ok")

for name, initial in ((".pi", "P"), ("E 盘", "E"), ("数据结构", "数"), ("---", "π")):
    assert core.workspace_initial(name) == initial, name
row = next(iter(a._ws_rows.values()))
assert row["frame"].itemcget(row["avatar_text"], "text")
assert row["avatar_color"] == core.workspace_color(row["ws"].name)
shown = row["frame"].itemcget(row["name"], "text")
assert shown and row["name_text"].startswith(shown.rstrip("…"))
# Context menus open on release; X11 would otherwise activate the first item.
assert row["frame"].bind("<ButtonRelease-3>") and not row["frame"].bind("<Button-3>")
assert row["frame"].itemcget(row["chip_text"], "text") == f"{len(row['ws'].sessions)} 会话"
print("avatars ok")

# Cards are a single canvas each: text is elided into items and hover repaints
# in place instead of reconfiguring five child widgets.
card = next(iter(a._session_cards.values()))
assert isinstance(card.frame, tk.Canvas)
assert card.frame.bind("<ButtonRelease-3>") and not card.frame.bind("<Button-3>")
shown = card.frame.itemcget(card.title_item, "text")
assert shown and card.title_text.startswith(shown.rstrip("…"))
card.frame.event_generate("<Enter>")
a.update()
assert card.frame.itemcget(card.card_item, "fill") == CARD_HOVER
card.frame.event_generate("<Leave>")
a.update()
assert card.frame.itemcget(card.card_item, "fill") == CARD
hovered = []
a._open_session = lambda session: hovered.append(session.path)
card.frame.event_generate("<Button-1>", x=60, y=30)
a.update()
assert hovered == [card.session.path], hovered
# Meta line is drawn as separate colored chips, at least one visible.
assert card.sub_items and any(
    card.frame.itemcget(item, "state") == "normal" for item in card.sub_items
), "meta chips"
assert a._group_labels, "day headers"
assert any(label.winfo_manager() for label in a._group_labels.values())
label = next(iter(a._group_labels.values()))
assert label.cget("text").count(" · ") == 1
# Git lives in the main panel as a second page, not in a separate window.
a._open_git()
a.update()
assert a.view_var.get() == "Git" and a._git_panel is not None
assert a._git_panel.winfo_manager() == "grid" and not a.main_content.winfo_manager()
a._toggle_git()
a.update()
assert a.view_var.get() == "对话" and not a._git_panel.winfo_manager()
assert a.main_content.winfo_manager() == "grid"
# Favorites, local aliases and the 收藏 scope.
fav_card = next(iter(a._session_cards.values()))
fav_session = fav_card.session
a._toggle_favorite(fav_session)
a.update()
assert a._is_favorite(fav_session)
a.aliases[fav_session.path] = "本地别名"
a._cards_source = None
a._render_sessions()
a.update()
assert fav_card.title_text.startswith("★ 本地别名"), fav_card.title_text
a._on_scope("收藏")
a.update()
assert a.scope_mode == "fav" and len(a._visible_cards) == 1
a._on_scope("本工作区")
a._toggle_favorite(fav_session)
a.aliases.pop(fav_session.path, None)
a._cards_source = None
a._render_sessions()
a.update()

# The stats page is a third view in the same panel.
a.view_var.set("统计")
a._on_view("统计")
a.update()
assert a._stats_panel is not None and a._stats_panel.winfo_manager() == "grid"
# Identical stats data must not repaint; changed counts reuse the same rows.
panel = a._stats_panel
summary = core.stats_summary(core.scan_sessions(), a.workspaces)
panel._render(dict(summary))
a.update()
before = (panel.card_values[2].cget("text"), list(panel.models.winfo_children()))
panel._render(dict(summary))
a.update()
assert (panel.card_values[2].cget("text"), list(panel.models.winfo_children())) == before
bumped = {**summary, "messages": summary["messages"] + 1,
          "models": [[n, c + 1] for n, c in summary["models"]]}
panel._render(bumped)
a.update()
assert list(panel.models.winfo_children()) == before[1]
assert panel.card_values[2].cget("text") == f"{bumped['messages']:,}"
a.view_var.set("对话")
a._on_view("对话")
a.update()
assert a.main_content.winfo_manager() == "grid"

# Ctrl+P palette now carries commands, not only workspaces and chats.
a._quick_switch()
a.update()
palette = a._palette
assert palette is not None and any(e[0] == "cmd" for e in palette.entries)
palette.search.insert(0, "使用统计")
palette._filter()
palette.listbox.selection_clear(0, "end")
palette.listbox.selection_set(0)
palette._activate()
a.update()
assert a.view_var.get() == "统计" and a._palette is None
a.view_var.set("对话")
a._on_view("对话")
a.update()

# Background rescans stay silent: no button text/state flash.
a._scan(silent=True)
assert a.refresh_btn.cget("state") == "normal" and a.refresh_btn.cget("text") == "刷新"
deadline = time.time() + 5
while time.time() < deadline and a.scanning:
    a.update()
    time.sleep(0.02)
assert not a.scanning and a.refresh_btn.cget("state") == "normal"

# A rescan that returns the same view keeps the scroll position (no reset).
resets = []
real_sync = a._sync_session_cards

def spy_sync(sessions, reset=False):
    resets.append(reset)
    return real_sync(sessions, reset=reset)

a._sync_session_cards = spy_sync
try:
    a._cards_source = None
    a._render_sessions()
    assert resets and resets[-1] is False, resets
    a.search.insert(0, "zz")
    a._cards_source = None
    a._render_sessions()
    assert resets[-1] is True, resets
finally:
    a._sync_session_cards = real_sync
    a.search.delete(0, "end")
    a._cards_source = None
    a._render_sessions()
    a.update()

# Space preview overlay, time-range filter and the "show more" footer.
a._preview_selected()
a.update()
assert a._preview_overlay is not None
a._preview_overlay._close()
a.update()
assert a._preview_overlay is None
range_before = a.range_days
a._cycle_range()
a.update()
assert a.range_days == (7 if range_before == 0 else 30 if range_before == 7 else 0)
while a.range_days != range_before:
    a._cycle_range()
a.update()
a._render_more_row(200, 120)
assert a._more_row.winfo_manager() and "80" in a._more_row.winfo_children()[0].cget("text")
a._render_more_row(120, 120)
assert not a._more_row.winfo_manager()
print("canvas cards ok")

# Pixel ellipsis must fit the requested width and leave short text untouched.
from theme import elide, elide_middle

for text in ("A short title", "很长的中文标题" * 6, "mixed 中英 text " * 4):
    for width in (24, 60, 160, 420):
        clipped = elide(a.k_title, text, width)
        if a.k_title.measure(text) <= width:
            assert clipped == text, (text, clipped)
        assert a.k_title.measure(clipped) <= width, (clipped, width)
        middle = elide_middle(a.k_sub, text, width)
        assert a.k_sub.measure(middle) <= width, (middle, width)
print("ellipsis ok")

# The drawn search field keeps the placeholder out of get() and handles text.
a.search.delete(0, "end")
a.search._activate_placeholder()
assert a.search.get() == ""
a.search.insert(0, "probe")
assert a.search.get() == "probe"
assert a.search._clear_visible
a.search._do_clear()
assert a.search.get() == "" and not a.search._clear_visible
a.search._activate_placeholder()

# Segmented controls redraw from the same variable the app persists.
scope_before = a.scope_var.get()
a.scope.set("全部工作区")
assert a.scope_var.get() == "全部工作区"
a.scope.set(scope_before)
assert a.refresh_btn.cget("state") == "normal"
a.refresh_btn.configure(state="disabled")
assert a.refresh_btn.cget("state") == "disabled"
a.refresh_btn.configure(state="normal")
print("widgets ok")

# Session files written with spaced JSON still yield a title and model.
spaced = Path(tmp) / "spaced.jsonl"
spaced.write_text(
    "\n".join([
        json.dumps({"type": "session", "id": "spaced", "cwd": str(ws.path), "timestamp": "2026-12-07T00:00:00Z"}),
        json.dumps({"type": "message", "message": {"role": "user", "content": "Spaced title"}}),
        json.dumps({"type": "message", "message": {"role": "assistant", "model": "m-spaced"}}),
    ]) + "\n",
    encoding="utf-8",
)
spaced_data = core.parse_session(spaced, spaced.stat())
assert spaced_data and spaced_data["title"] == "Spaced title", spaced_data
assert spaced_data["model"] == "m-spaced", spaced_data
print("spaced json ok")

# Line-start counting must ignore a message body that mentions the type, and
# trailing session_info/model_change records must win.
tricky = Path(tmp) / "tricky.jsonl"
tricky.write_text(
    "\n".join([
        json.dumps({"type": "session", "id": "tricky", "cwd": str(ws.path), "timestamp": "2026-12-07T00:00:00Z"}),
        json.dumps({"type": "message", "message": {"role": "user", "content": 'example: {"type":"message"}'}}),
        json.dumps({"type": "message", "message": {"role": "assistant", "model": "m-first"}}),
        json.dumps({"type": "session_info", "name": "Renamed at end"}),
        json.dumps({"type": "model_change", "modelId": "m-last"}),
    ]) + "\n",
    encoding="utf-8",
)
tricky_data = core.parse_session(tricky, tricky.stat())
assert tricky_data and tricky_data["messages"] == 2, tricky_data
assert tricky_data["name"] == "Renamed at end", tricky_data
assert tricky_data["model"] == "m-last", tricky_data
print("parser edge cases ok")

# Settings toggle auto-discovery and persist it.
menu = a._fill_settings_menu()
labels = [
    menu.entrycget(i, "label")
    for i in range(menu.index("end") + 1)
    if menu.type(i) != "separator"
]
assert any("自动发现工作区" in label for label in labels), labels
assert any(label.startswith("关于") for label in labels), labels
boot_disc = a.ui_state.get("autoDiscover", True)
a._auto_var.set(not boot_disc)
a._on_autodiscover()
assert a.ui_state["autoDiscover"] is (not boot_disc)
a._auto_var.set(boot_disc)
a._on_autodiscover()
deadline = time.time() + 5
while a.scanning and time.time() < deadline:
    a.update()
    time.sleep(0.01)
assert a.ui_state["autoDiscover"] is boot_disc
print("settings ok")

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

# Git helpers, remote URL normalization and transcript export.
if core.git_path():
    repo = Path(tmp) / "repo"
    repo.mkdir(exist_ok=True)
    subprocess.run([core.git_path(), "init", "-q"], cwd=repo, check=True)
    (repo / "a.txt").write_text("hi", encoding="utf-8")
    ginfo = core.git_info(str(repo))
    assert ginfo.is_repo and ginfo.dirty >= 1 and ginfo.label, ginfo
    assert "a.txt" in [name for _status, name in core.git_changes(str(repo))]
    assert not core.git_info(str(Path(tmp))).is_repo
assert core.remote_web_url("git@github.com:a/b.git") == "https://github.com/a/b"
assert core.remote_web_url("https://github.com/a/b.git") == "https://github.com/a/b"
assert core.remote_web_url("ssh://git@github.com:22/a/b.git") == "https://github.com/a/b"
assert core.remote_web_url("") == ""
assert core.parse_git_branch_line("main...origin/main [ahead 1, behind 2]") == ("main", 1, 2, False)

export_file = Path(tmp) / "export.jsonl"
export_file.write_text(
    "\n".join([
        json.dumps({"type": "session", "id": "e", "cwd": str(tmp), "timestamp": "2026-12-07T00:00:00Z"}),
        json.dumps({"type": "message", "message": {"role": "user", "content": "导出标题"}}),
        json.dumps({"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "回答"}]}}),
    ]) + "\n",
    encoding="utf-8",
)
assert core.session_preview(str(export_file)) == "导出标题"
markdown = core.session_markdown(str(export_file), "导出标题")
assert markdown.startswith("# 导出标题") and "回答" in markdown

# Content search finds words that are not in the title, and intro reports files.
probe = Path(tmp) / "probe.jsonl"
probe.write_text(
    "\n".join([
        json.dumps({"type": "session", "id": "p", "cwd": str(tmp), "timestamp": "2026-12-07T00:00:00Z"}),
        json.dumps({"type": "message", "message": {"role": "user", "content": "普通标题"}}),
        json.dumps({"type": "message", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "查看 zebracorn 的日志"},
            {"type": "toolCall", "name": "edit", "arguments": {"path": "/tmp/alpha.py"}},
        ]}}),
    ]) + "\n",
    encoding="utf-8",
)
probe_session = core.Session(
    path=str(probe), id="p", cwd=str(tmp), title="普通标题", name="", model="m",
    created=0, updated=time.time(), messages=2, size=probe.stat().st_size,
)
assert core.search_content("zebra", [probe_session]) == {str(probe): core.search_content("zebra", [probe_session])[str(probe)]}
if core.git_path():
    assert core.git_diff(str(repo), "a.txt")["untracked"] is True
    core.invalidate_git()
    cached = core.git_info_many([str(repo)], max_age=60)
    assert cached[core.norm_key(str(repo))].is_repo
    core.invalidate_git(str(repo))
    assert core.norm_key(str(repo)) not in core._GIT_CACHE
    # branch / discard / worktree helpers on a committed throwaway repo.
    repo2 = Path(tmp) / "repo2"
    repo2.mkdir()
    gitc = core.git_path()
    def git2(*args):
        subprocess.run(
            [gitc, "-C", str(repo2), "-c", "user.email=t@t", "-c", "user.name=t", *args],
            check=True, capture_output=True,
        )
    git2("init", "-q")
    (repo2 / "a.txt").write_text("orig\n", encoding="utf-8")
    git2("add", "-A")
    git2("commit", "-qm", "init")
    branches = core.git_branches(str(repo2))
    assert branches and branches[0] in ("main", "master"), branches
    (repo2 / "a.txt").write_text("changed\n", encoding="utf-8")
    (repo2 / "new.txt").write_text("x\n", encoding="utf-8")
    ok, out = core.git_discard(str(repo2), "new.txt")
    assert not ok, "untracked file must not be discarded"
    ok, out = core.git_discard(str(repo2), "a.txt")
    assert ok and (repo2 / "a.txt").read_text(encoding="utf-8").startswith("orig"), out
    ok, wt = core.git_worktree_add(str(repo2), "wt-branch")
    assert ok and Path(wt).is_dir(), wt
    assert any(core.norm_key(p) == core.norm_key(wt) for p, _b in core.git_worktrees(str(repo2)))
    ok, out = core.git_worktree_remove(str(repo2), wt)
    assert ok and not Path(wt).exists(), out
    ok, out = core.git_checkout(str(repo2), "no-such-branch")
    assert not ok
stats_pair, active_keys = core.pi_runtime()
assert isinstance(active_keys, set)
assert core.pi_process_stats() == core.pi_runtime()[0]

# Title cleanup strips prompt noise such as image markers and wrapper tags.
assert core.clean_title("[#image 1] 帮我看下 Attached image paths: - a.png") == "帮我看下"
assert core.clean_title("<command-name>/plan</command-name> hello") == "hello"
assert core.clean_title("[#image 1]") == "[图片]"
noisy = Path(tmp) / "noisy.jsonl"
noisy.write_text(
    json.dumps({"type": "session", "id": "n", "cwd": str(tmp), "timestamp": "2026-12-07T00:00:00Z"}) + "\n"
    + json.dumps({"type": "message", "message": {"role": "user", "content": "[#image 1] 看图说话 Attached image paths: - clipboard.png"}}) + "\n",
    encoding="utf-8",
)
parsed = core.parse_session(noisy, noisy.stat())
assert parsed and parsed["title"] == "看图说话", parsed

# stats summary feeds both the desktop panel and the remote endpoint.
summary = core.stats_summary(core.scan_sessions(), a.workspaces)
assert summary["workspaces"] == len(a.workspaces) and len(summary["days"]) == 7

# Incremental content search reports completeness.
hits_ex, complete = core.search_content_ex("zebra", [probe_session])
assert "zebracorn" in hits_ex[str(probe)] and complete is True

# Archive / cleanup helpers work against a throwaway agent dir.
original_agent = core.AGENT_DIR
try:
    core.AGENT_DIR = Path(tmp) / "agent-archive"
    sdir = core.AGENT_DIR / "sessions" / "--p--"
    sdir.mkdir(parents=True)
    old_file = sdir / "old.jsonl"
    old_file.write_text(
        json.dumps({"type": "session", "id": "o", "cwd": "/p", "timestamp": "2026-01-01T00:00:00Z"}) + "\n"
        + json.dumps({"type": "message", "message": {"role": "user", "content": "旧问题"}}) + "\n",
        encoding="utf-8",
    )
    old_session = core.Session(
        path=str(old_file), id="o", cwd="/p", title="旧对话", name="", model="",
        created=0, updated=time.time() - 40 * 86400, messages=1,
        size=old_file.stat().st_size,
    )
    fresh_session = core.Session(
        path=str(sdir / "new.jsonl"), id="n", cwd="/p", title="新对话", name="",
        model="", created=0, updated=time.time(), messages=1, size=1,
    )
    assert core.find_old_sessions(30, [old_session, fresh_session]) == [old_session]
    report = core.auto_clean(30, "archive", [old_session, fresh_session])
    assert report["done"] == 1 and not old_file.exists(), report
    archived = core.list_archived_sessions()
    assert len(archived) == 1 and archived[0].path.endswith("old.jsonl"), archived
    stats_info = core.archived_stats()
    assert stats_info["count"] == 1 and stats_info["size"] > 0, stats_info
    restored_path = core.restore_archived(archived[0].path)
    assert Path(restored_path) == old_file and old_file.exists()
    assert core.list_archived_sessions() == []
    old_file.unlink()
    old_file.write_text("{\"type\":\"session\",\"id\":\"o2\",\"cwd\":\"/p\"}\n", encoding="utf-8")
    core.archive_session(str(old_file))
    report_all = core.restore_all_archived()
    assert report_all["restored"] == 1 and old_file.exists(), report_all
    try:
        core.auto_clean(30, "bogus", [])
        raise AssertionError("bad mode accepted")
    except ValueError:
        pass
finally:
    core.AGENT_DIR = original_agent
print("archive ok")
hits = core.search_content("zebra", [probe_session])
assert "zebracorn" in hits[str(probe)], hits
assert core.search_content("z", [probe_session]) == {}
intro = core.session_intro(str(probe))
assert intro["first"] == "普通标题" and "alpha.py" in intro["files"][0], intro
print("git + export ok")

print("test ok")
