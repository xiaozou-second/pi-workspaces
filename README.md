# Pi Workspaces

![icon](assets/pi.png)

A small dark Windows launcher for pi sessions. It records the workspaces you
use, lists their conversations, and opens them in Windows Terminal — no VS Code
required.

> Unofficial launcher, not affiliated with the pi project.

## Features

- **Workspaces** — auto-imported from every `cwd` in `~/.pi/agent/sessions`,
  plus folders added with the picker. Removing a workspace only hides it;
  session files are untouched.
- **Conversations** — title (session name or first user message), relative date,
  message count and model, newest first. Search by title/model with a short
  debounce.
- **Open** — starts `pi` in Windows Terminal at the workspace folder, resumes a
  selected session with `pi --session <path>`, or creates a new **named**
  conversation with `pi --name`.
- **Manage** — delete a conversation to the Recycle Bin, reveal its file, copy
  its path or ID, pin/rename workspaces.
- **Shortcuts** — `Ctrl+F` search, `Ctrl+N` new chat, `Ctrl+R` / `F5` refresh,
  `Esc` clear search. Double-click a workspace for a new chat, or a conversation
  to open it. Right-click for the full menu.
- **Windows Terminal tabs or windows** — toggle in the header; remembered.
- **Desktop shortcuts** — right-click a workspace → `桌面快捷方式`; the `.lnk`
  embeds the folder path and opens pi there directly.
- **Live pi usage** — bottom-right shows running `pi-coding-agent` processes and
  their total working set.

The UI is in Chinese.

## Requirements

- Windows 10/11
- Python 3.12
- `pip install -r requirements.txt` (`customtkinter==5.2.2`)
- `wt.exe` (Windows Terminal) and `pi` on `PATH`

## Install and run

```powershell
git clone https://github.com/xiaozou-second/pi-workspaces.git
cd pi-workspaces
python -m pip install -r requirements.txt
pythonw app.py
```

Create or refresh the desktop shortcut:

```powershell
python install_shortcuts.py
```

## Data

- State: `%LOCALAPPDATA%\pi-workspaces\state.json`
- Session cache: `%LOCALAPPDATA%\pi-workspaces\sessions-cache.json`
- Errors (pythonw has no console): `%LOCALAPPDATA%\pi-workspaces\error.log`

Delete this folder to reset the launcher. Session files under
`~/.pi/agent/sessions` are never modified except when you explicitly delete a
conversation to the Recycle Bin.

The cache is keyed by session file size + mtime; unchanged sessions are not
re-parsed on refresh.

## Performance

- Sidebar rows are reconciled in place: selecting a workspace only repaints the
  affected rows instead of rebuilding the list, so the list does not jitter or
  reset its scroll position.
- Session cards are pooled and reused across workspaces; search only
  `pack`/`pack_forget`s matching cards.
- Titles and paths are elided by pixel width (not character count), so long
  titles cannot push the layout around.
- Search waits 120 ms; the initial UI is primed from `sessions-cache.json`
  while a background scan refreshes it. A refresh with no changes does not
  re-render.
- State saves are debounced; `state.json` and `sessions-cache.json` are only
  rewritten when their content actually changes.
- pi process stats use the Win32 process API (~4 ms) instead of spawning
  `wmic` (~140 ms), refresh every 30 s, and pause while the window is hidden.

## Development

```powershell
python test_app.py   # selection reuse, search, deletion, IO dedupe, empty state
python bench.py      # startup, selection, filtering and IO timings
```

## Notes

- The launcher does not read VS Code. It uses `wt.exe`.
- Opening a session that is already open in another pi process can write to the
  same session file. Close the old window first when in doubt.
- `sys.modules["numpy"] = None` is intentional: Pillow imports numpy, and
  numpy's OpenBLAS arenas commit ~750 MB. The launcher never uses numpy; child
  pi processes are unaffected because this only patches the launcher process.
- Session cards are capped at `MAX_SESSION_CARDS` (120) per workspace and the
  widget pool keeps at most that many cards for instant workspace switching.
- pi process checks need no extra dependency; `wmic` is only a fallback on
  non-Windows or unusual systems.

## Disclaimer

This is an unofficial tool and is not affiliated with the pi project. Use at
your own risk.
