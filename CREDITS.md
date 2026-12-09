# Credits

This project is an independent, from-scratch implementation. **No source code was copied from
the projects below**; they are credited because they shaped the idea and the look.

## PhoneBox — Ersin KOÇ (MIT)
https://github.com/ersinkoc/phonebox

* The **visual language** of the usage card and the session list: dark glass cards, thick rings
  with a round cap and a soft glow, a tick on the ring that marks how much of the window has
  already passed ("pace"), the "Plenty left / On pace / At this pace: full in …" wording idea,
  and coloured status pills for working / waiting / idle sessions.
* The idea of surfacing "this session needs your attention" as a separate, prominent state.

Only the public screenshots were looked at for the visual design. How PhoneBox itself reads the
quota (a call to an undocumented Anthropic endpoint with the Claude Code OAuth token) is
**deliberately not used here**; see the README.

## claude-code-overlay — Michael Murra (MIT)
https://github.com/Murra/claude-code-overlay

* The idea of a small **always-on-top widget docked in the Windows taskbar** that shows session
  and weekly usage with reset countdowns.
* The documented gotcha that `SetWindowPos` through `ctypes` needs explicit `argtypes` on 64-bit
  Windows, and that a topmost window has to be re-asserted because the taskbar steals the top
  position when clicked.

## Qt for Python (PySide6) — The Qt Company (LGPL-3.0)
https://doc.qt.io/qtforpython-6/ — used unmodified, installed from PyPI.

## Trademarks
"Claude" and "Claude Code" are trademarks of Anthropic, PBC. This project is not affiliated with,
endorsed by or sponsored by Anthropic.
