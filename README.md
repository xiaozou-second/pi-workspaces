# Pi Workspaces

![icon](assets/pi.png)

A small dark GUI launcher for pi: it records the workspaces you use, lists their
conversations, and opens them in Windows Terminal without starting VS Code.

Repository: `%REPO%`

## Features

- **Workspaces** — auto-imported from every `cwd` in `~/.pi/agent/sessions`,
  plus folders added with the picker. Remove hides a workspace; session files
  are untouched.
- **Conversations** — title (session name or first user message), date, message
  count and model, newest first. Search by title/model with debounce.
- **Open** — starts `pi` in Windows Terminal at the workspace folder, resumes a
  selected session with `pi --session <path>`, or opens a new **named**
  conversation with `pi --name`.
- **Manage** — delete a conversation to the Recycle Bin, reveal its file, copy
  its path or ID, pin/rename workspaces.
- **Shorts** — `Ctrl+F` search, `Ctrl+N` new chat, `Ctrl+R` / `F5` refresh,
  `Esc` clear search. Double-click a workspace for a new chat, a conversation to
  open it.
- **Windows Terminal tabs or windows** — toggle in the header, remembered.
- **Desktop shortcuts** — right-click a workspace → `桌面快捷方式`; the `.lnk`
  embeds the folder path and opens pi there directly.
- **Live pi usage** — bottom-right shows running `pi-coding-agent` processes and
  their total working set.

## Run

```powershell
pythonw %REPO%\app.py
```

Create or refresh the desktop shortcut:

```powershell
python %REPO%\install_shortcuts.py
```

Requirements: Python 3.12 and `pip install -r requirements.txt`
(`customtkinter==5.2.2`). The launcher uses `wt.exe`; `pi` must be on `PATH`.

## Performance

- Workspace/session rows are plain Tk widgets; session cards are cached and
  filtered with `pack`/`pack_forget` instead of being rebuilt per keystroke.
- Search waits 120 ms; initial UI is primed from `sessions-cache.json` while a
  background scan refreshes it.
- `python bench.py` measures startup, card build and filter times.
- `python test_app.py` exercises search, deletion and command building.

Typical launcher memory: ~45–55 MB working set (VS Code + Pylance is several GB).

## Data

- State: `%LOCALAPPDATA%\pi-workspaces\state.json`
- Session cache: `%LOCALAPPDATA%\pi-workspaces\sessions-cache.json`
- Errors (pythonw has no console): `%LOCALAPPDATA%\pi-workspaces\error.log`

The cache is keyed by session file size + mtime; unchanged sessions are not
re-parsed on refresh.

## Notes

- The launcher does not read VS Code. It uses `wt.exe`.
- Opening a session that is already open in another pi process can write to the
  same session file. Close the old window first when in doubt.
- `sys.modules["numpy"] = None` is intentional: Pillow imports numpy, and
  numpy's OpenBLAS arenas commit ~750 MB. The launcher never uses numpy; child
  pi processes are unaffected because this only patches the launcher process.
- Session cards are capped at `MAX_SESSION_CARDS` (120) per workspace.
