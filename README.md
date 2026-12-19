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
- **Full-text search** — titles, models and message contents are searchable; hits
  from message bodies show a snippet, and `收藏` narrows everything to starred
  conversations. Local aliases let you rename a session without touching
  `~/.pi`.
- **Know what is running** — cards for conversations open in a live `pi`
  process show a teal `运行中` chip next to the model, and hovering a card
  previews its first prompt, last line and touched files.
- **Git at a glance** — each workspace shows its branch and dirty count in the
  sidebar; a Git panel lists changes and recent commits and can fetch, pull,
  push, commit, open the remote, or create a worktree (`repo@branch`, registered
  as a new workspace automatically).
- **Native and fast** — ~5,400 lines of Python + Tk, zero third-party
  dependencies. No Chromium, no local server, no background daemon. Cold start
  is ~0.07 s and it idles around 37 MB.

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

## Git, without leaving the launcher

The sidebar shows each workspace's branch and dirty count (`⎇ main ±3`, amber
when dirty) and the workspace header repeats it with ahead/behind drift.
`Git 管理` (or `Ctrl+G`) switches the main panel to a Git page for the
selected workspace — no extra window — and `对话` switches back:

- change list with per-status colors, recent commits, and existing worktrees;
- `获取 / 拉取 / 推送 / 提交…` run against your real repository and refresh the
  sidebar when they finish;
- `打开仓库` opens the remote in the browser, `编辑器` opens the folder in VS
  Code / Cursor / VSCodium / Zed / Sublime (whichever is installed);
- `新建工作树…` runs `git worktree add -b <branch>`, checks it out next to the
  repo (`<repo>@<branch>`) and adds that folder as a workspace right away.

Everything is plain `git` invoked with the repo as cwd; nothing is written to
your history on its own.

## Features

| | |
|---|---|
| **Workspaces** | Auto-imported from every `cwd` in `~/.pi/agent/sessions`, plus folders added with the picker. Colored initial, session count, pin, rename, remove. Removing only hides it; files are untouched. |
| **Conversations** | Title (session name or first user message), relative date, message count, model. Pooled cards, newest first, 120 per workspace. |
| **Open** | New chat, named chat (`pi --name`), or resume a session (`pi --session`). Choose tabs or new windows; the choice is remembered. |
| **Global search** | Search titles and model names in the current workspace or all of them, with a live result count, a clear button, workspace initials on each hit and `Enter` to open. |
| **Manage** | Move a conversation to the Recycle Bin / trash, reveal it in Explorer / your file manager, copy its path or ID, export a transcript as Markdown or copy it to the clipboard, favorite (★) it or give it a local display name. |
| **Full-text search** | The scope toggle offers `本工作区 / 全部工作区 / 收藏`. Queries of 2+ characters also scan message bodies on a worker thread; content-only hits get a colored snippet in place of the model chip. |
| **Live sessions** | `运行中` chips on cards whose session file is held by a running `pi` process (parsed from `--session` in its command line). Hover preview: first prompt, last line, recently touched files. |
| **Git** | Branch, dirty count and ahead/behind in the sidebar and header. `Git 管理` / `Ctrl+G` switches the main panel to a Git page (no extra window): change list with click-to-view inline diffs, click a commit to copy its sha, discard one file's changes, switch branch, remove a linked worktree, recent commits, worktrees, and fetch / pull / push / commit / open remote / new worktree actions. Uses your local `git` and explains itself when it is missing. |
| **Views & keys** | `对话 / Git / 统计` share the main panel; `Ctrl+1/2/3` switch them, `Ctrl+G` toggles Git, `Ctrl+P` opens the command palette. |
| **Editor / shell** | Right-click a workspace → `在编辑器中打开` (VS Code, Cursor, VSCodium, Zed, Sublime…), `在终端中打开` (a plain shell, no pi) or `复制工作区路径`. |
| **Quick switcher** | `Ctrl+P` filters workspaces, recent conversations and 16 commands (新建对话、预览、Git 管理、使用统计、切换时间范围、只看收藏…) as you type; `Enter` runs the top hit. |
| **Relevance search & related** | Searches are BM25-ranked offline (`rank.py`, CJK bigrams + English words, cached term vectors) instead of substring order; the preview card and the phone's session sheet list 相关对话 — conversations sharing the most vocabulary with the one you're looking at. |
| **Filters & preview** | Time-range chip in the search row (`全部时间 / 近 7 天 / 近 30 天`); `Space` opens a preview card (first prompt, last line, touched files, copy Markdown); big workspaces show `还有 N 条未显示` with `显示更多` (+120 cards). |
| **Auto-clean old sessions** | Settings → `清理老会话…`: after N days of inactivity, move sessions into `~/.pi/agent/sessions-archive` (restorable) or to the recycle bin; runs once a day at most, skips sessions a running `pi` still holds, prunes empty session folders and shows archive size. `已归档会话…` lists the archive with restore / restore-all / delete. |
| **Autostart** | Settings → `开机自启动` writes the Startup shortcut (Windows) or `~/.config/autostart` entry (Linux). |
| **统计** | Third page in the main panel: workspace / conversation / message / disk totals, a 7-day activity chart, top models and the busiest workspaces, all computed from the local session files. |
| **Live refresh** | A cheap mtime watch on the sessions folder rescans within seconds when pi writes a new conversation; hovering a card previews its first prompt. |
| **Desktop shortcuts** | Right-click a workspace → `桌面快捷方式`. A `.lnk` on Windows or a FreeDesktop `.desktop` file on Linux. |
| **Live pi usage** | Bottom-right shows running `pi` processes and their resident memory. |
| **Phone remote** | Optional web page: browse workspaces and sessions from your phone, resume or start a chat over `pi --mode rpc`, or hand it back to the desktop terminal. Runs on a local port with a token; use a tunnel to reach it from outside your LAN. |
| **Settings** | Toggle auto-discovery, open the state folder or error log, view the version. |

## Tests

```bash
python run_tests.py     # runs test_app.py and test_remote.py with localhost proxy bypass
```

## Phone remote

`remote.py` is an optional, zero-dependency web server that puts the same
workspace list on your phone and lets you keep working over the network.

```bash
python remote.py            # binds 0.0.0.0:8765, prints the token and URLs
python remote.py --tunnel   # also opens a cloudflared quick tunnel
```

Or open the settings menu in the launcher and pick `开启手机远控（局域网）` /
`开启手机远控（公网隧道）`. The first link is copied to your clipboard so you can
paste it into a chat app to get it onto the phone.

What the phone page does:

- **Browse** every workspace and conversation from the same session files.
- **Continue or start a chat** — tapping a conversation starts `pi --mode rpc` on
  the computer and streams assistant replies to the page. The page ships a light lavender theme (dark indigo is one tap away
  via the moon/sun button) and replies render Markdown
  (headings, lists, bold, links, inline code and fenced code blocks); thinking
  blocks and tool output are collapsed into one-line cards
  and expand on tap (long bash dumps stay hidden until you ask), messages with
  image attachments show the image, and you can send prompts, abort, and answer
  extension prompts (select / confirm / input).
- **Extensions show up too** — `setStatus` chips (e.g. plan mode) sit above the
  chat, `setWidget` blocks (plan todos) appear above the composer, and custom
  entries/messages such as `done-line` ("✓ 12s · done 19:51") or `plan-complete`
  render as slim dividers or cards.
- **Images** — the composer's photo button picks pictures from the gallery/photo
  picker; they are downscaled in the page and sent as `prompt.images`.
- **Model & thinking** — the chat's `⋯` menu lists models from
  `get_available_models`, switches with `set_model`, and offers the thinking
  levels from `get_available_thinking_levels`. It also renames, compacts, clones
  the session into a branch, or ends it. Session rows have their own `⋯` sheet
  with "open on desktop" and "delete (to trash)".
- **Notifications** — replies finishing or extension prompts waiting while the
  phone is away trigger a notification (Web Notification in HTTPS browsers,
  native Android notification in the APK); pending confirmations re-notify every
  45 s, and completed live sessions get an unread `新` badge until opened.
- **Streaming** — new events arrive over Server-Sent Events
  (`/api/live/<id>/stream`), falling back to polling if SSE is blocked.
- **Files & Git** — each workspace has `文件` and `Git` buttons: browse the
  tree read-only, open text files (300 KB cap, binary detected), inspect
  `git status` / per-file diffs with coloured hunks, and run `获取 / 拉取 / 推送 /
  提交… / 新建工作树…` against the repo; the last commits are listed too.
- **Workspace extras** — the workspace card shows the git branch and dirty count,
  and `编辑器` / `终端` open that folder in VS Code/Cursor or a shell on the
  computer. Favorites (★) and renames are shared with the desktop app, the
  session `⋯` sheet can preview a conversation (first prompt, last line, files)
  and copy it as Markdown, and the `★ 收藏` chip filters the list.
- **More on the chat menu** — session stats (tokens, cost, context usage),
  `export_html` to a file on the computer, and a slash-command picker
  (`get_commands`) that inserts the command into the composer; long-press any
  message to copy it; expanded workspaces are remembered.
- **Maintenance** — the gear menu also offers 使用统计 (`/api/stats`), 清理老会话
  (archive or trash old conversations, `/api/clean`) and 已归档会话 (restore
  or restore-all from the archive), mirroring the desktop dialogs.
- **Keep-alive** — the APK starts a `dataSync` foreground service while a chat
  stream is open, so Android is less likely to kill the SSE connection during a
  long run (a "Pi 远控运行中" notification stays in the shade).
- **Drafts & resilient input** — the composer keeps per-session drafts in `localStorage`, so leaving a chat or reloading the page restores what you typed; a failed send puts the text back and removes the optimistic bubble instead of losing it.
- **Search & misc** — the search box runs full-text search over session JSONL
  (`/api/search`) when the query is 2+ characters; tool output that looks like a
  unified diff is coloured; queued follow-ups show a pill with a clear button; a
  floating button jumps back to the bottom; the menu copies the last reply.
- **Voice input** — the APK adds a mic button that calls the system speech
  recognizer and appends the transcript to the composer.
- **PWA** — the page ships `manifest.webmanifest`, a service worker and icons, so
  it can be installed to the home screen with an offline shell.
- **Open on desktop / handoff** — "在电脑打开" in the `⋯` menu stops the phone's
  `pi --mode rpc` child and opens the same session in a desktop terminal (the
  session file is taken from `get_state`, so new chats work too). Only one process
  writes a session at a time; the desktop opens once the phone side stops.
- **PIN lock, device unlock & token rotation** — set a 4-8 digit PIN in the gear
  menu; API calls then need an `X-Pin` session. The APK can unlock with the
  phone's fingerprint/PIN (registered per-install device secret) and the settings
  sheet can rotate the access token (the old one stops working immediately).

### From outside your LAN

The server speaks plain HTTP with a bearer token; put it behind something that
adds encryption instead of exposing the port directly.

**Recommended: your own VPS with frp + Caddy.** The computer dials out to the
VPS, so nothing on your home network needs a public port, and the phone opens a
fixed `https://pi.example.com/?token=...` URL.

1. On the VPS: install [frp](https://github.com/fatedier/frp/releases) and
   Caddy. Copy `deploy/frps.toml` and `deploy/Caddyfile`, replace
   `CHANGE_ME_STRONG_TOKEN` and `pi.example.com`, then run
   `./frps -c frps.toml` and `caddy run --config Caddyfile` (or `caddy start`).
   Point the domain's DNS A/AAAA record at the VPS and open port 80/443 for
   Caddy.
2. On the computer: copy `deploy/frpc.toml`, fill in the VPS IP, the same token
   and the domain, then run `./frpc -c frpc.toml`.
3. Start the remote server bound to loopback only:
   `python remote.py --host 127.0.0.1`. Then open
   `https://pi.example.com/?token=<打印出的令牌>` on the phone.

frp proxies the HTTP traffic; Caddy terminates TLS. Keep port 8080 closed in
the VPS firewall so only Caddy is reachable. Latency is roughly two round trips
to the VPS — pick a VPS close to you.

Other options:

- **Cloudflare quick tunnel** — `python remote.py --tunnel`, or
  `cloudflared tunnel --url http://127.0.0.1:8765` until you see a
  `https://xxx.trycloudflare.com` address. No account needed; the URL changes
  on restart. Install cloudflared with `winget install Cloudflare.cloudflared`
  on Windows or from the Cloudflare package repo on Linux.
- **Tailscale** — install on the computer and the phone, then open the
  `100.x.y.z` URL (or `tailscale serve --bg 8765` for a private HTTPS address).
  No public port at all.
- **Your own nginx / WireGuard** — point it at `127.0.0.1:8765`.

### Android app

`android/` builds a thin WebView wrapper (`Pi 远控`) with the Android SDK
directly — no Gradle, no third-party libraries:

```bash
bash android/build.sh      # -> android/pi-remote.apk
adb install android/pi-remote.apk
```

The APK needs `ANDROID_SDK_ROOT` (or `ANDROID_HOME`), a JDK and `aapt2` /
`d8` / `apksigner` from build-tools. On first launch it asks for the server
address; paste the full URL including `?token=...` and it is remembered.
Cleartext HTTP is allowed so LAN addresses work too. `?live=<id>` reopens a
hosted session, which is handy when the phone reloads the page.

### Security

- Every `/api/*` call needs the token from
  `%LOCALAPPDATA%\pi-workspaces\remote.json` (Linux:
  `$XDG_DATA_HOME/pi-workspaces/remote.json`). Delete the file or pass
  `--token <new>` to rotate it.
- The page itself contains no data; only `/api/*` is authenticated.
- Delete the token file and any tunnel before lending the computer; the tunnel
  URL is public knowledge even though the token is not.
- The server is only listening while you run `remote.py` or toggle it on in the
  launcher; closing the launcher shuts it down.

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
No. There are no analytics or update checks. It reads local session JSONL files
and launches local processes. The optional phone server (`remote.py`) only
listens while you run it, and `--tunnel` is the only thing that makes an outbound
connection (to Cloudflare, to publish the port).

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
