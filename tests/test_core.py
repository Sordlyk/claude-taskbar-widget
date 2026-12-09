"""Pure-logic tests (no window is shown)."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import claude_widget as cw  # noqa: E402


def test_fmt_delta():
    assert cw.fmtDelta(0) == "<1 min"
    assert cw.fmtDelta(59 * 60) == "59 min"
    assert cw.fmtDelta(2 * 3600 + 36 * 60) == "2 h 36 min"
    assert cw.fmtDelta(3 * 86400 + 4 * 3600) == "3 d 4 h"


def test_fmt_short():
    assert cw.fmtShort(10) == "now"
    assert cw.fmtShort(5 * 60) == "5m"
    assert cw.fmtShort(3600 + 120) == "1h 2m"
    assert cw.fmtShort(2 * 86400 + 3 * 3600) == "2d 3h"


def test_pace_wording():
    now = time.time()
    five = cw.FIVE_H
    assert cw.pace(100, now + 3600, five, now)[0] == "Limit reached"
    assert cw.pace(5, now + five * 0.5, five, now)[0] == "Plenty left"      # 5 % used, half the window gone
    assert cw.pace(50, now + five * 0.5, five, now)[0] == "On pace"
    assert cw.pace(90, now + five * 0.5, five, now)[0].startswith("At this pace: full in")


def test_model_reads_limits_and_sessions(tmp_path):
    now = time.time()
    (tmp_path / "sessions").mkdir()
    (tmp_path / "limits.json").write_text(json.dumps({"rate_limits": {
        "five_hour": {"used_percentage": 34, "resets_at": now + 9000},
        "seven_day": {"used_percentage": 52, "resets_at": now + 300000}}}), encoding="utf-8")
    (tmp_path / "sessions" / "1.json").write_text(json.dumps({
        "pid": os.getpid(), "cwd": "/x/demo", "name": "demo", "status": "waiting",
        "waitingFor": "input needed", "statusUpdatedAt": (now - 5) * 1000}), encoding="utf-8")
    (tmp_path / "sessions" / "2.json").write_text("not json", encoding="utf-8")          # must be ignored
    (tmp_path / "sessions" / "3.json").write_text(json.dumps({
        "pid": 1, "cwd": "/x/dead", "status": "busy"}), encoding="utf-8")                # dead pid: ignored
    m = cw.Model(tmp_path)
    m.read()
    win = {label: used for label, used, _, _ in m.windows()}
    assert win == {"5-hour session": 34.0, "Weekly": 52.0}
    assert [r["name"] for r in m.sessions] == ["demo"]
    assert m.sessions[0]["waitingFor"] == "input needed"
    assert m.counts() == (0, 1, 0)


def test_model_without_files(tmp_path):
    m = cw.Model(tmp_path)
    m.read()
    assert all(used is None for _, used, _, _ in m.windows())
    assert m.sessions == []


def test_status_line_feed(tmp_path, monkeypatch, capsys):
    import io
    import statusline_feed as feed
    monkeypatch.setattr(feed, "TARGET", tmp_path / "limits.json")
    doc = {"rate_limits": {"five_hour": {"used_percentage": 12.4, "resets_at": 1}}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(doc)))
    feed.main([])
    assert json.loads((tmp_path / "limits.json").read_text())["rate_limits"] == doc["rate_limits"]
    assert capsys.readouterr().out.strip() == "S 12%"


def test_status_line_wrapper_keeps_your_status_line(tmp_path, monkeypatch, capsys):
    import io
    import statusline_feed as feed
    mine = tmp_path / "mine.py"
    mine.write_text("import sys\nprint('MY-LINE', 'got-json' if sys.stdin.read().strip().startswith('{') else 'no-json')\n")
    monkeypatch.setattr(feed, "TARGET", tmp_path / "limits.json")
    doc = {"rate_limits": {"five_hour": {"used_percentage": 12.4, "resets_at": 1}}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(doc)))
    feed.main(["--then", f'"{sys.executable}" "{mine}"'])
    assert capsys.readouterr().out.strip() == "MY-LINE got-json"       # your line, untouched
    assert (tmp_path / "limits.json").exists()                          # and the widget still gets its data
