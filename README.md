# Pi Workspaces

![icon](assets/pi.png)

A small dark GUI launcher for pi: it records the workspaces you have used, lists
their conversations, and opens them in Windows Terminal without starting VS Code.

## Features

- **Workspace list** — auto-imported from every `cwd` in `~/.pi/agent/sessions`,
  plus manual folders via the picker.
- **Conversation list** — title (session name or first user message), date,
  message count and model, newest first. Search by title/model.
- **Open** — starts `pi` in Windows Terminal at the workspace folder, or resumes
  the selected session with `pi --session <path>`.
- **Windows Terminal tabs or windows** — toggle in the header; remembered.
- **Desktop shortcuts** — the `桌面快捷方式` button creates a `.lnk` that opens
  `pi` in that workspace directly. This is how a shortcut "records" a workspace.
- **Remove** — hides a workspace from the launcher; session files are untouched.
- **Pin / rename** — right-click a workspace.
- **Live pi usage** — bottom-right shows running `node` processes that host
  `pi-coding-agent` and their total working set.

## Run

```powershell
pythonw %USERPROFILE%\.pi\agent\launcher\app.py
```

Create or refresh the desktop shortcut:

```powershell
python %USERPROFILE%\.pi\agent\launcher\install_shortcuts.py
```

The app requires Python 3.12 with `customtkinter`:

```powershell
pip install customtkinter==5.2.2
```

## Data

- State: `%LOCALAPPDATA%\pi-workspaces\state.json`
- Session cache: `%LOCALAPPDATA%\pi-workspaces\sessions-cache.json`
- Errors (pythonw has no console): `%LOCALAPPDATA%\pi-workspaces\error.log`

The cache is keyed by session file size + mtime; unchanged sessions are not
re-parsed on refresh.

## Notes

- The launcher does not read VS Code. It uses `wt.exe`; `pi` must be on `PATH`.
- Opening a session that is already open in another pi process can write to the
  same session file. Close the old window first when in doubt.
- `sys.modules["numpy"] = None` is intentional: Pillow imports numpy, and
  numpy's OpenBLAS arenas commit ~750 MB. The launcher never uses numpy; child
  pi processes are unaffected because this only patches the launcher process.
- The UI is drawn with CustomTkinter; the launcher stays around 30–50 MB.
