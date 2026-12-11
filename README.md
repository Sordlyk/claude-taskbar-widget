<div align="center">

# Claude Taskbar Widget

**A small widget that lives inside your Windows taskbar and shows how much of your Claude session and week you have used, and what your Claude Code sessions are doing.**

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg?style=flat-square)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%C2%B7%2011-0078d4.svg?style=flat-square)
![Qt: PySide6](https://img.shields.io/badge/Qt-PySide6-41cd52.svg?style=flat-square)

<img src="docs/strip.png" alt="The strip, docked in the taskbar" width="460">

</div>

> **Unofficial.** Not affiliated with, endorsed by or sponsored by Anthropic. "Claude" and "Claude Code" are
> trademarks of Anthropic, PBC.

---

## What it does

Two things you normally have to type `/usage` or look at several terminals to know:

* **How much you have left**: the 5-hour **session** and the **weekly** limit, each with a ring, a tick that
  shows how much of the window has already passed, and a countdown to the reset.
* **What your sessions are doing**: which Claude Code sessions are **working**, which are **waiting for you**
  (a permission request, a question with choices), and which are idle. A popup can warn you the moment
  one needs you, so you can keep working elsewhere.

It sits in the taskbar as a thin strip. **Click it** and the full card opens above it.

<p align="center"><img src="docs/panel.png" alt="The full card: rings and sessions" width="560"></p>

It is meant to **complement** Claude Code, not replace anything: your status line stays as it is.

## Features

| | |
|---|---|
| **Both limits at a glance** | Session and weekly usage as rings, with reset time and countdown. |
| **Pace tick** | A tick on each ring marks how much of the window has passed, so "34 % used, 60 % of the time gone" reads as comfortable. The card says *Plenty left*, *On pace* or *At this pace: full in …*. |
| **Session list** | Working (amber, breathing dot), waiting for you (red), idle (grey), with how long each has been in that state. |
| **Attention popup** | Appears by itself above the strip when a session needs you. On by default. |
| **"Your turn" popup** | Optional: appears when a session finishes its turn. Off by default. |
| **Several monitors** | One monitor, a few, or all; each strip remembers its position, and **Lock position** keeps it from being moved by accident. |
| **Your colours** | Any background (also transparent) and any text colour. |
| **Fits the taskbar** | Centred in the taskbar height, hover highlight like a taskbar button. It is a child window of the taskbar itself, so it stays visible when you open Start or click the taskbar, and it hides while a full-screen window (a VM, a game, a video) covers that monitor. |
| **Private** | No telemetry, no subprocesses; it reads local files. Network only if you turn on the optional usage fetch (off by default). See [Privacy](#privacy). |

<p align="center">
  <img src="docs/popup-attention.png" alt="Attention popup" width="250" valign="top">
  <img src="docs/popup-finished.png" alt="Your-turn popup" width="250" valign="top">
</p>

## Quick start

> Windows 10 or 11, **Python 3.10 or newer**, and Claude Code. Tested with Claude Code 2.1.334 on Windows 11.

### 1. Install Python

If `python --version` in a terminal does not print 3.10 or newer, install Python from
<https://www.python.org/downloads/> (tick **Add python.exe to PATH**) or with
`winget install Python.Python.3.12`.

### 2. Get the code

```powershell
git clone https://github.com/Sordlyk/claude-taskbar-widget.git
cd claude-taskbar-widget
```

No git? Download the repository as a ZIP, unpack it and open a terminal in the folder.

### 3. Install the dependency

```powershell
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

The only dependency is **PySide6** (Qt for Python). It ships prebuilt wheels, so nothing is compiled.

### 4. Run it

```powershell
pythonw claude_widget.py        # no console window
# or: python claude_widget.py   # with a console, to see messages
```

The strip appears in the taskbar of the monitor where your mouse is. The **session list and the popups
already work**. To fill the rings, do step 5.

### 5. Connect your status line (for the rings)

The percentages come from the numbers Claude Code already hands to your *status line* command.
`statusline_feed.py` saves them where the widget reads them. Open `%USERPROFILE%\.claude\settings.json`.

> **First, copy your current `statusLine` block somewhere safe.** If a later change is wrong, or Claude
> Code or Python is updated in a way that breaks it, your status line can stop showing. Pasting the original
> block back restores it.

**A. You already have a status line: keep it exactly as it is.** Wrap it with `--then`: Claude Code's data is
passed on to your command, and what your command prints is what you keep seeing.

```json
{
  "statusLine": {
    "type": "command",
    "command": "C:/path/to/claude-taskbar-widget/.venv/Scripts/python.exe C:/path/to/claude-taskbar-widget/statusline_feed.py --then \"<your current command>\""
  }
}
```

**B. You already have a status line script and don't want an extra process:** add a few lines to it that write the
`rate_limits` object it receives on stdin to `%USERPROFILE%\.claude-widget\limits.json`
(`statusline_feed.py` shows how). Nothing visible changes.

**C. You have no status line:** use the same command without `--then`; the CLI then shows a short
`S 24% | W 43%`.

**What changes for your status line with option A:**

* Each refresh also starts a Python process, so Python must be reachable by the path you wrote.
* If your command writes to *stderr*, that text is dropped, and its exit code is not passed on.
* Option B has none of these effects.

### 6. Check that it works

Send any message in a Claude Code **terminal** session. Within a moment the rings fill in and
`%USERPROFILE%\.claude-widget\limits.json` exists.

Good to know:

* The numbers exist only for **Pro / Max** plans, and only after the first reply of a session.
* In our tests the status line is run by the **Claude Code CLI**, not by the **VS Code extension**. If you only
  use the extension, the rings stay on `--`, but the **session list and the popups still work**.
* The values refresh whenever a session runs the status line, so they are as fresh as your last reply.

### 7. Start with Windows (optional)

Right-click the strip, **Settings**, tick **Start with Windows**.

## Using it

| Action | Result |
|---|---|
| **Click** the strip | Open or close the full card. |
| **Drag** the strip sideways | Move it along the taskbar. The position is saved. Does nothing while **Lock position** is on. |
| **Right-click** the strip | Settings, Refresh, Lock position, Exit. |
| **Hover** | Tooltip with both limits, their resets, and what each waiting session is waiting for. |
| Click a popup | Dismiss it. It also disappears by itself, or as soon as you answer. |

### Settings

Every change applies and is saved at once.

<p align="center"><img src="docs/settings.png" alt="Settings window" width="300"></p>

| Setting | Meaning |
|---|---|
| **Monitors** | One monitor, several, or all. The last one cannot be unticked. |
| **Strip background / text** | Any colour; the background can be transparent. |
| **Popup when Claude needs me** | On by default. Permission requests, questions with choices, dialogs. |
| **Popup when Claude finishes** | Off by default. Fires at the end of **every** turn, including a plain-text question. |
| **Stays for** | How long each popup stays, or until you click it. |
| **Fetch usage from Anthropic** | Off by default. Asks Anthropic for the limits every 3 minutes instead of waiting for the status line. See [the option](#optional-ask-anthropic-directly-off-by-default) before using it. |
| **Start with Windows** | Adds or removes the startup entry. |
| **Lock position** | Stops the strip from being dragged by accident. Same option as in the right-click menu: change one and the other follows. |
| **Move strips back to the left** | Puts each strip at the left edge of its monitor. |

### Command-line flags

| Flag | Effect |
|---|---|
| `--where` | Print where the strips would go, then exit. |
| `--test <folder>` | Read fake data (`limits.json`, `sessions/`) from a folder instead of the real files. |

## How it works

* **Sessions**: Claude Code keeps one small JSON file per running session in `~/.claude/sessions/`
  (status `busy` / `idle` / `waiting`, the folder, what it waits for). The widget polls them every 2 seconds.
* **Limits**: your status line command receives the plan limits on every refresh; `statusline_feed.py` stores them in
  `~/.claude-widget/limits.json`, and the widget reads that file.
* **Popups**: a session that becomes `waiting` triggers the attention popup; `busy` to `idle` triggers the "your
  turn" popup.

### Optional: ask Anthropic directly (off by default)

By default the numbers come only from your status line, as described above. **Settings → Usage data → Fetch usage
from Anthropic** switches on a second source: the widget reads the OAuth login Claude Code keeps in
`~/.claude/.credentials.json` and asks Anthropic's usage endpoint every 3 minutes. Use it if you do not want to touch
your status line, or if you use Claude where there is no local status line (for example only in the cloud): the rings
then stay current.

Read this before you turn it on:

* **It is not an officially supported use.** Anthropic's
  [legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance) restricts how subscription OAuth
  credentials may be used outside Claude Code, and the endpoint is undocumented, so it can change or be blocked at any
  time. Turning it on is your decision and your risk; the widget never does it by itself.
* The token is read from disk at every call, kept only in memory and sent only to `api.anthropic.com`. It is never
  written, refreshed or logged. If it has expired the call is skipped (Claude Code renews it when it runs).
* On any failure (no network, expired token, error from the server) the widget keeps showing `limits.json`.
* Switch it off again and the widget makes no network request at all.

## Privacy

| | |
|---|---|
| **Reads** | `~/.claude/sessions/*.json` (only the state fields: status, folder, session name, what it waits for) and `~/.claude-widget/limits.json`. With the optional usage fetch on, also the token in `~/.claude/.credentials.json`. It does not open your conversation transcripts. |
| **Writes** | `~/.claude-widget/` only: `state.json` (your settings), `limits.json`, `error.log`, two small generated icons. |
| **Network** | **None by default.** No telemetry, no subprocesses. Only if you tick **Fetch usage from Anthropic** (off by default) it makes one request every 3 minutes to `api.anthropic.com`, sending your Claude Code login token. See [the option](#optional-ask-anthropic-directly-off-by-default). |
| **Registry** | Only if you tick **Start with Windows**: one value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. |
| **Your files** | It never edits `settings.json`; the status line change in step 5 is yours to make. |

The session files are **not a documented Claude Code interface**; their format may change in a future release. If
it does, the session list may go quiet until the widget is updated.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The rings show `--` | The status line is not connected (step 5; or use the [optional usage fetch](#optional-ask-anthropic-directly-off-by-default)), or you only use the VS Code extension (it does not run the status line), or you are on a plan without limits. Send a message from a CLI session and check that `%USERPROFILE%\.claude-widget\limits.json` appears. |
| The strip is not visible | On first start it opens on the monitor under your mouse, afterwards on the monitors you chose. Look at your other monitors, or close the widget, delete the `screens` entry from `%USERPROFILE%\.claude-widget\state.json` and start it again with the mouse on the monitor you want. |
| The widget disappeared after Explorer restarted | Windows recreates the taskbar and the widget goes with the old one. Exit the widget and start it again. |
| The right-click menu opens behind the taskbar | Known minor issue: right after you use Start, Windows 11 can draw the menu under the taskbar. The widget itself is not affected. |
| It is not inside the taskbar | It is built for a **bottom** taskbar. With another position it sits at the bottom edge of the screen. Drag it, or use **Move strips back to the left**. |
| The session list is empty | No Claude Code session is open, or a newer Claude Code changed the session files. Open `%USERPROFILE%\.claude\sessions` and check that there are `.json` files. |
| My status line disappeared | Check the `command` you wrote in step 5 (paths, quotes, and that Python runs). Paste your saved original `statusLine` back to restore it. |
| `pip install` fails | Use Windows Python 3.10 or newer, not an older one, and not a Linux Python under WSL. |
| No popup appears | Check **Settings**: the popup must be ticked. The attention popup fires only for permission requests, questions with choices and dialogs. A plain-text question is a finished turn, so it needs the "your turn" popup. |
| Anything else | Look at `%USERPROFILE%\.claude-widget\error.log`. |

### Uninstall

1. Right-click the strip, **Settings**, untick **Start with Windows**, then **Exit**.
2. Restore your original `statusLine` in `%USERPROFILE%\.claude\settings.json`.
3. Delete the project folder and `%USERPROFILE%\.claude-widget`.

## Development

```powershell
pip install -r requirements-dev.txt
pytest                      # logic and offscreen window tests
python demo.py              # 30 s demo with fake data drawn over the real strip
python tools/make_screenshots.py
```

## Credits and licence

MIT, see [LICENSE](LICENSE). The visual design is inspired by **PhoneBox** (Ersin KOÇ, MIT) and the idea of a
widget docked in the taskbar by **claude-code-overlay** (Michael Murra, MIT); no code was copied from either.
Details in [CREDITS.md](CREDITS.md). Built with **PySide6** (Qt for Python, LGPL-3.0), installed unmodified from PyPI.
