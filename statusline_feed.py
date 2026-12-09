#!/usr/bin/env python3
"""Status line command for Claude Code that feeds the widget (standard library only).

Claude Code runs the status line command and passes a JSON document on stdin. When the account has
plan limits it contains `rate_limits.five_hour` and `rate_limits.seven_day` (`used_percentage`,
`resets_at`). This script saves them where the widget reads them, and then either

  * prints a short line of its own ("S 24% | W 43%"), or
  * with `--then "<your command>"`, hands the same JSON to your existing status line command and prints
    what that prints, so your status line stays exactly as it is.

    "statusLine": {"type": "command",
                   "command": "python /path/to/statusline_feed.py --then \"pwsh -File ~/.claude/my-statusline.ps1\""}
"""
import json
import os
import subprocess
import sys
from pathlib import Path

TARGET = Path.home() / ".claude-widget" / "limits.json"


def save(limits) -> None:
    if not limits:
        return
    try:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        tmp = TARGET.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rate_limits": limits}), encoding="utf-8")
        os.replace(tmp, TARGET)
    except OSError:
        pass


def own_line(limits) -> str:
    parts = []
    for key, label in (("five_hour", "S"), ("seven_day", "W")):
        used = ((limits or {}).get(key) or {}).get("used_percentage")
        if used is not None:
            parts.append(f"{label} {used:.0f}%")
    return " | ".join(parts)


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    raw = sys.stdin.read()
    try:
        limits = (json.loads(raw or "{}") or {}).get("rate_limits")
    except ValueError:
        limits = None
    save(limits)
    if "--then" in argv and argv.index("--then") + 1 < len(argv):
        command = argv[argv.index("--then") + 1]
        done = subprocess.run(command, input=raw, capture_output=True, text=True, shell=True)
        sys.stdout.write(done.stdout)
        return
    print(own_line(limits))


if __name__ == "__main__":
    main()
