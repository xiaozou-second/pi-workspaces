# Pi Workspaces

![icon](assets/pi.png)

A small dark launcher for pi sessions on Windows and Linux. It records the
workspaces you use, lists their conversations, and opens them in a terminal —
no VS Code required.

> Unofficial launcher, not affiliated with the pi project.

## Features

- **Workspaces** — auto-imported from every `cwd` in `~/.pi/agent/sessions`,
  plus folders added with the picker (native GTK/KDE dialog via zenity, yad or
  kdialog on Linux, with a Tk fallback). Each row shows a colored initial, and
  removing a workspace only hides it; session files are untouched.
- **Conversations** — title (session name or first user message), relative date,
  message count and model, newest first. Search by title/model with a short
  debounce, either in the current workspace or across all of them.
- **Global search** — the `本工作区 / 全部工作区` toggle widens the search to every
  workspace; hits are tagged with their workspace and `Enter` opens the top one.
- **Open** — starts `pi` in a terminal at the workspace folder, resumes a
  selected session with `pi --session <path>`, or creates a new **named**
  conversation with `pi --name`.
- **Manage** — delete a conversation to the Recycle Bin / trash, reveal its
  file, copy its path or ID, pin/rename workspaces.
- **Shortcuts** — `Ctrl+F` search, `Ctrl+N` new chat, `Ctrl+R` / `F5` refresh,
  `Esc` clear search, `↑` / `↓` walk the workspace list, `Enter` open the top
  match (or start a chat when the search box is empty). Double-click a
  workspace for a new chat, or a conversation to open it. Right-click for the
  full menu.
- **Settings** — the header menu toggles auto-discovery, opens the state folder
  and error log, and shows the version.
- **Terminal tabs or windows** — toggle in the header; remembered. kitty,
  alacritty, wezterm and xterm have no CLI tabs, so they always open one
  window; xfce4-terminal gets a tab only when a window already exists (its
  `--tab` otherwise adds an empty tab).
- **Desktop shortcuts** — right-click a workspace → `桌面快捷方式`; a `.lnk` on
  Windows or a FreeDesktop `.desktop` file on Linux opens pi there directly.
- **Live pi usage** — bottom-right shows running `pi` processes and their
  resident memory.

The UI is in Chinese.

## Requirements

Windows 10/11:

- Python 3.12+
- `pip install -r requirements.txt` (`customtkinter==5.2.2`)
- `wt.exe` (Windows Terminal) and `pi` on `PATH`

Linux (X11 or Wayland):

- Python 3.12+ with Tk (`sudo apt install python3-tk`)
- `pip install -r requirements.txt`
- A terminal emulator: `kitty`, `xfce4-terminal`, `gnome-terminal`, `konsole`,
  `tilix`, `mate-terminal`, `alacritty`, `wezterm` or `xterm`
- `pi` on `PATH`, or in the usual nvm locations

The default terminal is taken from `$TERMINAL`, then the desktop setting
(XFCE `helpers.rc`, GNOME or KDE), then Debian's `x-terminal-emulator`
alternative, and only then the first installed terminal. Override it with
`$TERMINAL=kitty`.

## Install and run

Windows:

```powershell
git clone https://github.com/xiaozou-second/pi-workspaces.git
cd pi-workspaces
python -m pip install -r requirements.txt
pythonw app.py
```

Linux:

```bash
git clone https://github.com/xiaozou-second/pi-workspaces.git
cd pi-workspaces
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Create or refresh the desktop shortcut:

```powershell
python install_shortcuts.py
```

```bash
.venv/bin/python install_shortcuts.py
```

## Data

- State: `%LOCALAPPDATA%\pi-workspaces\state.json` (Windows) or
  `$XDG_DATA_HOME/pi-workspaces/state.json` (Linux)
- Session cache: the same folder, `sessions-cache.json`
- Errors: the same folder, `error.log`

Delete this folder to reset the launcher. Session files under
`~/.pi/agent/sessions` are never modified except when you explicitly delete a
conversation to the Recycle Bin / trash.

The cache is keyed by session file size + mtime; unchanged sessions are not
re-parsed on refresh.

## Performance

- Sidebar rows are reconciled in place: selecting a workspace only repaints the
  affected rows instead of rebuilding the list. The selected row is scrolled
  into view instead of resetting the sidebar to the top.
- Session cards are pooled and reused across workspaces; a search swaps the
  pool's backing list instead of re-creating widgets, and big workspaces fill
  the pool in batches of 8 so the first click paints immediately.
- Titles and paths are elided by pixel width (not character count), so long
  titles cannot push the layout around.
- Search waits 120 ms; the initial UI is primed from `sessions-cache.json`
  while a background scan refreshes it. A refresh with no changes does not
  re-render.
- Scans walk session folders with one `os.scandir` per folder, keep the parsed
  cache in memory, and run workspace existence checks in the worker thread, so
  a slow or disconnected drive cannot stall the UI.
- State saves are debounced; `state.json` and `sessions-cache.json` are only
  rewritten when their content actually changes.
- pi process stats read `/proc` on Linux and use the Win32 process API on
  Windows; both avoid spawning a helper process. They refresh every 30 s and
  pause while the window is hidden.

## Development

```bash
python test_app.py   # selection reuse, search scopes, keyboard, settings, delete, IO, empty state
python bench.py      # startup, selection, filtering and IO timings
```

## Notes

- The launcher does not read VS Code. It uses `wt.exe` on Windows and a
  detected terminal emulator on Linux.
- On Linux, `.desktop` shortcuts honor `XDG_DESKTOP_DIR` and
  `~/.config/user-dirs.dirs` (so `~/桌面` works on Chinese locales).
- Session deletion uses `gio trash` when available, with a FreeDesktop trash
  fallback, so nothing is unlinked permanently.
- Opening a session that is already open in another pi process can write to the
  same session file. Close the old window first when in doubt.
- `sys.modules["numpy"] = None` is intentional: Pillow imports numpy, and
  numpy's OpenBLAS arenas commit ~750 MB. The launcher never uses numpy; child
  pi processes are unaffected because this only patches the launcher process.
- Session cards are capped at `MAX_SESSION_CARDS` (120) per workspace and the
  widget pool keeps at most that many cards for instant workspace switching.

## Disclaimer

This is an unofficial tool and is not affiliated with the pi project. Use at
your own risk.
