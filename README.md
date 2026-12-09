# Pi Workspaces

<p align="center">
  <img src="assets/screenshot.png" alt="Pi Workspaces" width="900">
</p>

<p align="center">
  <em>A tiny native launcher for your pi sessions — Windows and Linux.</em><br>
  Every workspace, every conversation, one click back into the terminal you already use.
</p>

<p align="center">
  <a href="#installation"><img alt="Windows | Linux" src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-2d223d?style=flat-square"></a>
  <a href="#installation"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="#faq"><img alt="No telemetry" src="https://img.shields.io/badge/telemetry-none-7ee2b8?style=flat-square"></a>
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-ff8fc7?style=flat-square"></a>
</p>

---

Your pi sessions are scattered across `~/.pi/agent/sessions`, a dozen terminal
tabs, and projects you half remember. **Pi Workspaces** is a small dark desktop
window onto that folder:

- **All your workspaces and conversations** — title, model, message count and
  time, newest first. Search the current workspace or all of them.
- **Grouped by day** — sessions sit under 今天 / 昨天 / 本周 / 更早 headings, so a
  long list reads as a timeline instead of an endless stack.
- **One click to continue** — starts `pi`, `pi --session <path>` or
  `pi --name <title>` in Windows Terminal, xfce4-terminal, kitty, konsole,
  gnome-terminal, alacritty, wezterm and friends.
- **Your setup, untouched** — it does not embed an agent, open a PTY, or proxy
  model calls. Same models, skills, extensions and approvals as your `pi` CLI.
- **Native and fast** — ~4,200 lines of Python + Tk, zero third-party
  dependencies. No Chromium, no local server, no background daemon. Cold start
  is ~0.15 s and it idles around 37 MB.

> Pi Workspaces is a launcher, not an IDE. It hands the right folder and session
> file back to the CLI you already trust.

The UI is in Chinese.

## Why not just `/resume`?

`/resume` is great when you know which session you want. After a month of work
it stops being great:

- you have 15 projects and 100+ conversations under one cache directory;
- terminal tabs give no overview of what is where;
- finding "that pi session where I fixed the webhook retry" means grepping
  through JSONL files.

Pi Workspaces gives you the overview — grouped by workspace, searchable by title
or model, with the newest conversation one double-click away. It reads the same
session files pi writes, so nothing has to be imported or synced.

## Search across everything

<p align="center">
  <img src="assets/screenshot-search.png" alt="Global search" width="900">
</p>

Flip the scope toggle to `全部工作区` and type: results are gathered from every
workspace, tagged with their workspace name, sorted by recency. `Enter` opens the
top hit. No indexing step, no database — a session cache keeps it instant.

## Features

| | |
|---|---|
| **Workspaces** | Auto-imported from every `cwd` in `~/.pi/agent/sessions`, plus folders added with the picker. Colored initial, session count, pin, rename, remove. Removing only hides it; files are untouched. |
| **Conversations** | Title (session name or first user message), relative date, message count, model. Pooled cards, newest first, 120 per workspace. |
| **Open** | New chat, named chat (`pi --name`), or resume a session (`pi --session`). Choose tabs or new windows; the choice is remembered. |
| **Global search** | Search titles and model names in the current workspace or all of them, with a live result count, a clear button, workspace initials on each hit and `Enter` to open. |
| **Manage** | Move a conversation to the Recycle Bin / trash, reveal it in Explorer / your file manager, copy its path or ID. |
| **Desktop shortcuts** | Right-click a workspace → `桌面快捷方式`. A `.lnk` on Windows or a FreeDesktop `.desktop` file on Linux. |
| **Live pi usage** | Bottom-right shows running `pi` processes and their resident memory. |
| **Settings** | Toggle auto-discovery, open the state folder or error log, view the version. |

## Installation

**Windows 10/11**

```powershell
git clone https://github.com/xiaozou-second/pi-workspaces.git
cd pi-workspaces
pythonw app.py
```

Needs Python 3.12+ (Tk ships with the official installer), `wt.exe` (Windows
Terminal) and `pi` on `PATH`. No packages to install.

**Linux (X11 or Wayland)**

```bash
git clone https://github.com/xiaozou-second/pi-workspaces.git
cd pi-workspaces
python3 app.py
```

Needs Python 3.12+ with Tk (`sudo apt install python3-tk`) and a terminal
emulator. No packages to install. The default terminal comes from `$TERMINAL`,
then the desktop setting (XFCE `helpers.rc`, GNOME or KDE), then Debian's
`x-terminal-emulator`, then the first installed terminal. Override it with
`TERMINAL=kitty`.

Refresh the desktop shortcut any time with `python install_shortcuts.py`.

## Usage

- **Click** a workspace to see its conversations; **double-click** it for a new
  chat. **Double-click** a conversation to resume it.
- **Right-click** anywhere for the full menu.
- The `刷新` button or `F5` re-scans; unchanged sessions are not re-parsed.

| Shortcut | Action |
|---|---|
| `Ctrl+F` | Focus search |
| `Ctrl+N` | New chat in the selected workspace |
| `Ctrl+R` / `F5` | Refresh |
| `↑` / `↓` | Move the workspace selection |
| `Enter` | Open the top search hit, or start a chat when the box is empty |
| `Esc` | Clear search |

## How it compares

The pi ecosystem now has excellent **full workbenches** — chat, files, embedded
terminals and diffs. Pi Workspaces deliberately sits at the other end:

| | Pi Workspaces | Web / Electron pi GUIs | tmux supervisors |
|---|---|---|---|
| Footprint | Python + Tk, no Chromium | Node/Electron/web server | tmux + Node |
| Agent | your existing `pi` CLI | embedded runtime / RPC | wraps long-running processes |
| Terminal | your own terminal | built into the app | tmux |
| Windows | first-class | varies by project | limited / POSIX-first |
| Search | session titles & models, instant | often full-text, heavier | mostly live sessions |
| Best for | finding and relaunching sessions | staying inside one UI all day | keeping sessions alive |

See [Related projects](#related-projects) for the alternatives — use the right
tool for the job.

## FAQ

**Does it send anything anywhere?**
No. There are no API calls, analytics or update checks. It reads local session
JSONL files and launches local processes.

**Does it modify my sessions?**
Only when you explicitly delete one, and then it goes to the Recycle Bin / trash
via `SHFileOperation` or `gio trash`. Everything else is read-only.

**Can I use it without `pi` installed?**
You can browse sessions, but launching needs `pi` on `PATH` (or in the usual
nvm locations).

**Why Tk instead of Electron / Tauri?**
A launcher does not need a browser engine or a bundled runtime; Tk ships with
Python. The rounded buttons, panels and search field are drawn directly on Tk
canvases, so there is no GUI toolkit dependency either. This starts in ~0.15 s
and stays out of the way.

**Does it work with Claude Code?**
No; that uses a different session format. See
[switchboard](https://github.com/doctly/switchboard) and
[claude-ui](https://github.com/bartek-filipiuk/claude-ui) for that ecosystem.

## Data and performance

- State: `%LOCALAPPDATA%\pi-workspaces\state.json` (Windows) or
  `$XDG_DATA_HOME/pi-workspaces/state.json` (Linux). Delete the folder to reset.
- Session cache: `sessions-cache.json` in the same folder, keyed by file size and
  mtime. Unchanged sessions are not re-parsed. A cold scan of ~73 MB of JSONL
  takes ~90 ms: the file is read once, typed lines are counted in C, and only
  the head/tail lines are decoded for the title, model and name.
- Scans walk session folders with one `os.scandir`, keep the parsed cache in
  memory, and check workspace existence in the worker thread — a slow or
  disconnected drive cannot freeze the UI.
- Session cards and workspace rows are single canvases with a handful of items
  each: a fresh workspace paints its first batch ~5x faster than nested labels,
  and hover/selection recolor items instead of reconfiguring child widgets.
- Scrolling uses a small custom scroll area instead of two scrollbar widgets:
  the wheel works on X11 (Tk reports buttons 4/5 there), the bar is a thin
  overlay thumb, and startup builds two fewer scrollbar widgets.
- Session cards are pooled and grown in idle slices: 8 cards paint inline, the
  rest follow on a 1 ms timer under an 8 ms budget. Large workspaces show their
  first batch in ~2 ms instead of blocking on the full list.
- The chrome (buttons, segmented controls, search field, rounded panels) is
  drawn on Tk canvases. Dropping `customtkinter` removed a ~150 ms import and
  the Pillow/NumPy import chain, so `import app` is ~17 ms.
- Ellipsis widths are cached per font; repainting a title is a dict lookup, not
  a Tcl `font measure` call.
- The window title follows the selected workspace or the search scope.
- State and cache writes are debounced and skipped when the content is unchanged.
- pi process stats use the Win32 process API on Windows and `/proc` on Linux; no
  helper process is spawned. They refresh every 30 s and are posted after the
  session list, so a process walk never delays the first paint.

## Development

```bash
python test_app.py   # selection reuse, scrolling, search scopes, keyboard, settings, delete, IO, empty state
python bench.py      # startup, scan, selection, filtering, cold-card timings
python core.py       # data-layer smoke test
```

## Related projects

**pi ecosystem** — [pi-webapp](https://github.com/chengzhiyi/pi-webapp) (web &
desktop workbench), [pi-web](https://github.com/agegr/pi-web),
[pi-gui](https://github.com/minghinmatthewlam/pi-gui),
[piclaw](https://github.com/rcarmo/piclaw),
[pi-king](https://github.com/stanleytejakusuma/pi-king) (tmux supervisor),
[pi-desktop](https://github.com/gustavonline/pi-desktop),
[pi-studio](https://github.com/HycJack/pi-studio).

**Claude Code analogues** — [switchboard](https://github.com/doctly/switchboard),
[claude-ui](https://github.com/bartek-filipiuk/claude-ui),
[claude-session-manager](https://github.com/hankeGui/claude-session-manager),
[mux](https://github.com/fashton28/mux).

## Notes

- The launcher never reads VS Code; it uses `wt.exe` on Windows and a detected
  terminal on Linux.
- On Linux, `.desktop` shortcuts honor `XDG_DESKTOP_DIR` and
  `~/.config/user-dirs.dirs` (so `~/桌面` works on Chinese locales).
- Opening a session that is already running in another pi process can write to
  the same file. Close the old window first when in doubt.
- No third-party packages are imported at runtime; `requirements.txt` is
  intentionally empty.
- Screenshots use demo sessions and fictional paths.

## License

MIT — see [LICENSE](LICENSE).

---

Unofficial launcher, not affiliated with the pi project. Use at your own risk.
