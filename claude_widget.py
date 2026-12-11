"""Claude Taskbar Widget: session / weekly usage rings and Claude Code sessions, docked in the taskbar.

Reads only local files, no subprocess:
  ~/.claude-widget/limits.json   written by statusline_feed.py (the status line's rate_limits)
  ~/.claude/sessions/<pid>.json  written by Claude Code (status busy/idle/waiting, cwd, name)
The only network use is the optional "Fetch usage from Anthropic" setting (UsageProbe), OFF by default.

Flags: --where (print where the strips would go, then exit)  --test <dir> (read fake data from <dir>)
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
import json
import math
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QImage, QCursor, QColor, QFont, QFontMetrics, QFontMetricsF, QGuiApplication, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QIcon)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QHBoxLayout, QLabel, QMenu,
                             QPushButton, QVBoxLayout, QWidget)

HOME = Path.home()
LIMITS = HOME / ".claude-widget" / "limits.json"
SESSIONS = HOME / ".claude" / "sessions"
STATE = HOME / ".claude-widget" / "state.json"
LOG = HOME / ".claude-widget" / "error.log"
FIVE_H, SEVEN_D = 5 * 3600, 7 * 86400

ACCENT = QColor("#df7b5a")
GREEN, AMBER, RED = QColor("#7ed9a0"), QColor("#f0b429"), QColor("#f0707a")
TXT, DIM = QColor("#f1f2f4"), QColor("#8b909a")
TRACK = QColor(255, 255, 255, 22)


def pidAlive(pid: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


def fmtDelta(sec: float) -> str:
    sec = max(0, int(sec))
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    if d:
        return f"{d} d {h} h"
    if h:
        return f"{h} h {m} min"
    return f"{m} min" if m else "<1 min"


def fmtShort(sec: float) -> str:
    sec = max(0, int(sec))
    if sec < 60:
        return "now"
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec // 3600}h {sec % 3600 // 60}m"
    return f"{sec // 86400}d {sec % 86400 // 3600}h"


def pace(used: float, resets: float, length: int, now: float):
    """-> (text, color). Compares usage with the share of the window already elapsed."""
    left = resets - now
    elapsed = length - left
    if used >= 100:
        return "Limit reached", RED
    if elapsed <= 0 or used <= 0:
        return "Plenty left", GREEN
    share = elapsed / length * 100
    if used < share - 10:
        return "Plenty left", GREEN
    full_in = (100 - used) / (used / elapsed)
    if full_in < left:
        return f"At this pace: full in {fmtDelta(full_in)}", RED
    return "On pace", DIM



CREDS = HOME / ".claude" / ".credentials.json"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
PROBE_EVERY = 180   # seconds between checks


class UsageProbe(threading.Thread):
    """OPTIONAL, off by default: asks Anthropic for the plan usage and writes it into limits.json
    (same format as the status line, so the rest of the widget does not change).

    Works when Claude Code is not running here (for example when you only use Claude in the cloud).
    The Claude Code OAuth token is read from disk at every call, kept only in memory, sent only to
    api.anthropic.com, never refreshed or logged; if it is expired the call is skipped (Claude Code
    renews it when it runs). The endpoint is not documented and may change: on any failure the widget
    keeps showing limits.json.
    """

    def __init__(self, target: Path, enabled):
        super().__init__(daemon=True)
        self.target, self.enabled = target, enabled
        self.wait = PROBE_EVERY
        self.kick = threading.Event()      # set when the option is switched on: check now

    @staticmethod
    def epoch(iso: str) -> float:
        return datetime.fromisoformat(iso).timestamp()

    def fetch(self) -> dict | None:
        o = json.loads(CREDS.read_text(encoding="utf-8")).get("claudeAiOauth") or {}
        tok = o.get("accessToken")
        if not tok or float(o.get("expiresAt", 0)) / 1000 < time.time():
            return None
        req = urllib.request.Request(USAGE_URL, headers={
            "Authorization": "Bearer " + tok, "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "claude-taskbar-widget", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
        out = {}
        for key in ("five_hour", "seven_day"):
            w = d.get(key)
            if w and w.get("resets_at") is not None:
                used = w.get("utilization_precise", w.get("utilization"))
                if used is not None:
                    out[key] = {"used_percentage": float(used), "resets_at": self.epoch(w["resets_at"])}
        return out or None

    def once(self):
        rl = self.fetch()
        if rl:
            tmp = self.target.with_suffix(".tmp")
            self.target.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"rate_limits": rl}), encoding="utf-8")
            os.replace(tmp, self.target)
        self.wait = PROBE_EVERY

    def run(self):
        while True:
            try:
                if self.enabled():
                    self.once()
            except urllib.error.HTTPError as e:   # 429 etc.: honour Retry-After, otherwise back off
                try:
                    self.wait = max(PROBE_EVERY, int(e.headers.get("Retry-After", 0)))
                except (TypeError, ValueError):
                    self.wait = min(self.wait * 2, 900)
                logError(type(e), f"usage probe HTTP {e.code}", None)
            except Exception as e:   # network down, bad JSON, missing file...
                self.wait = min(max(self.wait, 60) * 2, 900)
                logError(type(e), f"usage probe: {e}", None)
            self.kick.wait(self.wait)
            self.kick.clear()


class Model:
    """Reads limits + sessions; shared by the strip and the panel."""

    def __init__(self, base: Path | None):
        self.limits_file = (base / "limits.json") if base else LIMITS
        self.sessions_dir = (base / "sessions") if base else SESSIONS
        self.data: dict = {}
        self.ts = 0.0
        self.sessions: list[dict] = []

    def read(self):
        try:
            self.data = json.loads(self.limits_file.read_text(encoding="utf-8"))
            self.ts = self.limits_file.stat().st_mtime
        except (OSError, ValueError):
            self.data, self.ts = {}, 0.0
        rows = []
        now = time.time()
        try:
            files = list(self.sessions_dir.glob("*.json"))
        except OSError:
            files = []
        for f in files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if not pidAlive(int(d["pid"])):
                    continue
            except (OSError, ValueError, KeyError):
                continue
            st = str(d.get("status", "idle")).lower()
            since = d.get("statusUpdatedAt") or d.get("updatedAt") or 0
            name = d.get("name") or Path(d.get("cwd", "?")).name
            rows.append({"name": str(name), "project": Path(d.get("cwd", "")).name, "status": st,
                         "age": now - since / 1000, "pid": int(d["pid"]), "since": since,
                         "waitingFor": str(d.get("waitingFor") or "")})
        order = {"waiting": 0, "busy": 1}
        rows.sort(key=lambda r: (order.get(r["status"], 2), r["age"]))
        self.sessions = rows

    def windows(self):
        """-> list of (label, used%, resets, length); used/resets None when unknown."""
        rl = self.data.get("rate_limits", self.data)
        out = []
        for key, label, length in (("five_hour", "5-hour session", FIVE_H), ("seven_day", "Weekly", SEVEN_D)):
            w = rl.get(key) if isinstance(rl, dict) else None
            try:
                used, resets = float(w["used_percentage"]), float(w["resets_at"])
            except (TypeError, KeyError, ValueError):
                out.append((label, None, None, length))
                continue
            out.append((label, used, resets, length))
        return out

    def counts(self):
        busy = sum(1 for s in self.sessions if s["status"] == "busy")
        wait = sum(1 for s in self.sessions if s["status"] == "waiting")
        return busy, wait, len(self.sessions) - busy - wait


def belowTaskbar(hwnd) -> bool:
    """True when a taskbar window sits above ours in the z-order."""
    user32 = ctypes.windll.user32
    user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetWindow.restype = wintypes.HWND
    buf = ctypes.create_unicode_buffer(64)
    cur = user32.GetWindow(hwnd, 3)                       # GW_HWNDPREV: the window just above
    for _ in range(200):
        if not cur:
            return False
        user32.GetClassNameW(cur, buf, 64)
        if buf.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return True
        cur = user32.GetWindow(cur, 3)
    return False


def keepOnTop(widget: QWidget):
    """Windows drops a topmost window below the taskbar when the taskbar or Start is clicked: re-assert."""
    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    hwnd = wintypes.HWND(int(widget.winId()))
    flags = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
    if getattr(widget, 'embedded', False):                # child of the taskbar: just stay on top of its siblings
        user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
        user32.GetWindow.restype = wintypes.HWND
        if user32.GetWindow(hwnd, 3):                     # GW_HWNDPREV: something is above us
            user32.SetWindowPos(hwnd, wintypes.HWND(0), 0, 0, 0, 0, flags)    # HWND_TOP
        return
    if belowTaskbar(hwnd):                                # a plain TOPMOST call is not always enough
        user32.SetWindowPos(hwnd, wintypes.HWND(-2), 0, 0, 0, 0, flags)   # HWND_NOTOPMOST
    user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, flags)       # HWND_TOPMOST


def trayWindows() -> list:
    """(hwnd, left, top, right, bottom) of every taskbar window, physical pixels."""
    user32 = ctypes.windll.user32
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, buf, 64)
        if buf.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append((int(hwnd), r.left, r.top, r.right, r.bottom))
        return True
    user32.EnumWindows(each, 0)
    return out


class Base(QWidget):
    def __init__(self, model: Model):
        super().__init__()
        self.model = model
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Claude usage")

    # ---- painting ----------------------------------------------------------
    def card(self, p: QPainter, r: QRectF, glow: QColor | None = None):
        path = QPainterPath()
        path.addRoundedRect(r, 22, 22)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(30, 27, 31, 245))
        g.setColorAt(1, QColor(17, 18, 20, 248))
        p.fillPath(path, g)
        if glow:
            rg = QRadialGradient(r.topLeft() + QPointF(60, 20), 260)
            c = QColor(glow)
            c.setAlpha(34)
            rg.setColorAt(0, c)
            c.setAlpha(0)
            rg.setColorAt(1, c)
            p.fillPath(path, rg)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawPath(path)

    def text(self, p, x, y, s, size, color=TXT, bold=False, align=Qt.AlignmentFlag.AlignLeft, w=300):
        f = QFont("Segoe UI", size)
        f.setBold(bold)
        f.setPixelSize(size)
        p.setFont(f)
        p.setPen(color)
        rect = QRectF(x, y, w, size + 8)
        if align == Qt.AlignmentFlag.AlignHCenter:
            rect = QRectF(x - w / 2, y, w, size + 8)
        elif align == Qt.AlignmentFlag.AlignRight:
            rect = QRectF(x - w, y, w, size + 8)
        p.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, s)

    def ring(self, p, cx, cy, rad, used, tick, color):
        pen = QPen(TRACK, 11)
        p.setPen(pen)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
        if used and used > 0:
            span = -int(min(used, 100) / 100 * 360 * 16)
            for width, alpha in ((17, 28), (11, 255)):
                c = QColor(color)
                c.setAlpha(alpha)
                pen = QPen(c, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(box, 90 * 16, span)
        if tick is not None:  # elapsed share of the window
            a = math.radians(90 - tick * 360)
            x1, y1 = cx + (rad - 11) * math.cos(a), cy - (rad - 11) * math.sin(a)
            x2, y2 = cx + (rad + 11) * math.cos(a), cy - (rad + 11) * math.sin(a)
            p.setPen(QPen(QColor(255, 255, 255, 200), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def paintClaude(self, p, r: QRectF):
        now = time.time()
        self.text(p, r.x() + 44, r.y() + 20, "Claude", 22, bold=True)
        self.text(p, r.x() + 20, r.y() + 20, "✳", 22, ACCENT)
        age = "no data yet" if not self.model.ts else f"{fmtShort(now - self.model.ts)} ago" if now - self.model.ts >= 60 else "just now"
        self.text(p, r.right() - 22, r.y() + 24, age, 14, DIM, align=Qt.AlignmentFlag.AlignRight)
        slot = r.width() / 2
        for i, (label, used, resets, length) in enumerate(self.model.windows()):
            cx, cy = r.x() + slot * i + slot / 2, r.y() + 128
            valid = used is not None and resets is not None and resets > now
            u = used if valid else None
            tick = (length - (resets - now)) / length if valid else None
            self.ring(p, cx, cy, 62, u, tick, ACCENT if (u or 0) < 90 else RED)
            num = f"{u:.0f}" if valid else "--"
            nf = QFont("Segoe UI")
            nf.setBold(True)
            nf.setPixelSize(40)
            nw = QFontMetrics(nf).horizontalAdvance(num)
            pw = 14 if valid else 0
            left = cx - (nw + pw) / 2
            self.text(p, left, cy - 22, num, 40, bold=True, w=nw + 4)
            if valid:
                self.text(p, left + nw + 1, cy - 11, "%", 16, DIM, w=20)
            self.text(p, cx, cy + 80, label, 17, bold=True, align=Qt.AlignmentFlag.AlignHCenter, w=190)
            if valid:
                when = time.strftime("%a %H:%M" if length > FIVE_H else "%H:%M", time.localtime(resets))
                self.text(p, cx, cy + 102, f"{when} · in {fmtDelta(resets - now)}", 13, DIM,
                          align=Qt.AlignmentFlag.AlignHCenter, w=190)
                s, c = pace(used, resets, length, now)
                self.text(p, cx, cy + 122, s, 13, c, align=Qt.AlignmentFlag.AlignHCenter, w=190)
            else:
                self.text(p, cx, cy + 102, "waiting for data" if not self.model.ts else "window reset", 13, DIM,
                          align=Qt.AlignmentFlag.AlignHCenter, w=190)

    DOT = {"busy": AMBER, "waiting": RED, "idle": QColor("#4a4f5a")}

    def paintSessions(self, p, r: QRectF):
        n = {k: sum(1 for s in self.model.sessions if s["status"] == k) for k in ("busy", "waiting")}
        idle = len(self.model.sessions) - n["busy"] - n["waiting"]
        self.text(p, r.x() + 20, r.y() + 16, "SESSIONS", 15, ACCENT, bold=True)
        self.text(p, r.x() + 108, r.y() + 17, f"{n['busy']} working · {n['waiting']} waiting · {idle} idle",
                  12, DIM, w=170)
        y = r.y() + 52
        if not self.model.sessions:
            self.text(p, r.x() + 20, y + 10, "No Claude Code session open", 13, DIM)
        for s in self.model.sessions[:5]:
            row = QRectF(r.x() + 14, y, r.width() - 28, 38)
            path = QPainterPath()
            path.addRoundedRect(row, 11, 11)
            hot = s["status"] == "waiting"
            p.fillPath(path, QColor(120, 40, 45, 70) if hot else QColor(255, 255, 255, 12))
            if hot:
                p.setPen(QPen(QColor(200, 70, 80, 150), 1))
                p.drawPath(path)
            col = self.DOT.get(s["status"], DIM)
            glow = QColor(col)
            glow.setAlpha(60)
            halo = 9.0
            if s["status"] == "busy":          # working: halo breathing, same as the strip
                k = (math.sin(time.time() * 5.2) + 1) / 2
                halo = 8.0 + 4.0 * k
                glow.setAlpha(int(120 - 80 * k))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(row.x() + 17, row.center().y()), halo, halo)
            p.setBrush(col)
            p.drawEllipse(QPointF(row.x() + 17, row.center().y()), 5, 5)
            dim = s["status"] == "idle"
            self.text(p, row.x() + 34, row.y() + 7, s["name"], 15, DIM if dim else TXT, bold=True, w=140)
            label = fmtShort(s["age"]) if not hot else f"waiting · {fmtShort(s['age'])}"
            self.text(p, row.right() - 10, row.y() + 8, label, 13, col if not dim else DIM,
                      align=Qt.AlignmentFlag.AlignRight, w=100)
            y += 44
        if len(self.model.sessions) > 5:
            self.text(p, r.x() + 20, y, f"+{len(self.model.sessions) - 5} more", 12, DIM)



class Panel(Base):
    """Full card: rings + sessions. Popup: closes on any click outside."""
    W, H = 700, 300

    def __init__(self, model):
        super().__init__(model)
        # Not a Qt Popup: a popup grabs the mouse and the taskbar stays unusable until you click elsewhere.
        # A plain tool window is closed by watching the mouse instead (checkOutside).
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(self.W, self.H)
        self.closed_at = 0.0
        self.armed = False
        self.watch = QTimer(self)
        self.watch.setInterval(30)
        self.watch.timeout.connect(self.checkOutside)

    def showEvent(self, e):
        self.armed = False                      # wait until the mouse button that opened us is released
        self.watch.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.watch.stop()
        self.closed_at = time.time()
        super().hideEvent(e)

    def checkOutside(self):
        user32 = ctypes.windll.user32
        down = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))    # left, right, middle
        if not down:
            self.armed = True
        elif self.armed and not self.geometry().contains(QCursor.pos()):
            self.hide()                          # clicked outside: close, the click itself goes on to what is under it

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.card(p, QRectF(2, 2, 400, self.H - 4), glow=ACCENT)
        self.paintClaude(p, QRectF(2, 2, 400, self.H - 4))
        self.card(p, QRectF(412, 2, 286, self.H - 4))
        self.paintSessions(p, QRectF(412, 2, 286, self.H - 4))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.hide()

    def showAbove(self, strip: QWidget):
        scr = strip.scr.geometry()
        x = min(max(strip.x(), scr.left() + 8), scr.right() - self.W - 8)
        y = strip.y() - self.H - 10
        self.move(x, max(scr.top() + 8, y))
        self.show()
        self.raise_()
        keepOnTop(self)


class AttentionPopup(Base):
    """Small card that appears by itself above the strip when a session needs the user."""
    W = 340

    KINDS = {"attention": ("Claude needs you", RED), "done": ("Claude finished", GREEN)}

    def __init__(self, model, mgr, kind="attention"):
        super().__init__(model)
        self.mgr = mgr
        self.kind = kind
        self.rows: list[dict] = []
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def present(self, strip: QWidget, rows: list[dict], seconds: int, above: QWidget | None = None):
        self.rows = rows[:4]
        self.setFixedSize(self.W, 54 + 46 * len(self.rows) + 8)
        scr = strip.scr.geometry()
        x = min(max(strip.x(), scr.left() + 8), scr.right() - self.W - 8)
        bottom = strip.y() - 10
        if above is not None and above.isVisible():     # stack over the other popup
            bottom = above.y() - 8
        self.move(x, max(scr.top() + 8, bottom - self.height()))
        self.show()
        keepOnTop(self)
        self.update()
        if seconds > 0:
            self.timer.start(seconds * 1000)
        else:
            self.timer.stop()   # 0 = stays until answered or clicked

    def mousePressEvent(self, e):
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        title, col = self.KINDS[self.kind]
        self.card(p, r, glow=col)
        edge = QColor(col)
        edge.setAlpha(150)
        p.setPen(QPen(edge, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.addRoundedRect(r, 22, 22)
        p.drawPath(path)
        self.text(p, 20, 14, title, 16, col, bold=True, w=220)
        n = len(self.rows)
        self.text(p, self.width() - 20, 17, f"{n} session" + ("s" if n != 1 else ""), 12, DIM,
                  align=Qt.AlignmentFlag.AlignRight, w=90)
        y = 48
        for row in self.rows:
            box = QRectF(14, y, self.width() - 28, 40)
            bp = QPainterPath()
            bp.addRoundedRect(box, 11, 11)
            tint = QColor(col)
            tint.setAlpha(38)
            p.fillPath(bp, tint)
            p.setPen(Qt.PenStyle.NoPen)
            g = QColor(col)
            g.setAlpha(70)
            p.setBrush(g)
            p.drawEllipse(QPointF(box.x() + 18, box.center().y()), 9, 9)
            p.setBrush(col)
            p.drawEllipse(QPointF(box.x() + 18, box.center().y()), 5, 5)
            self.text(p, box.x() + 36, box.y() + 3, row["name"], 14, TXT, bold=True, w=170)
            sub = (row["waitingFor"] or "needs your attention") if self.kind == "attention" else "your turn"
            self.text(p, box.x() + 36, box.y() + 21, sub, 11, DIM, w=190)
            self.text(p, box.right() - 10, box.y() + 11, fmtShort(row["age"]), 12, col,
                      align=Qt.AlignmentFlag.AlignRight, w=60)
            y += 46


QSS = """
QWidget { background: #17181a; color: #f1f2f4; font-family: 'Segoe UI'; font-size: 13px; }
QLabel#section { color: #df7b5a; font-weight: 700; font-size: 11px; letter-spacing: 1px; padding-top: 10px; }
QLabel#hint { color: #8b909a; font-size: 11px; }
QCheckBox { spacing: 10px; padding: 3px 0; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px; border: 1px solid #4a4f5a; background: #202226; }
QCheckBox::indicator:checked { background: #df7b5a; border: 1px solid #df7b5a; image: url(%CHECK%); }
QCheckBox::indicator:disabled { background: #2a2c30; border: 1px solid #34373d; }
QCheckBox:disabled { color: #6b7079; }
QComboBox, QPushButton { background: #24262a; border: 1px solid #3a3d44; border-radius: 7px; padding: 4px 10px; min-height: 20px; }
QComboBox:hover, QPushButton:hover { border: 1px solid #df7b5a; }
QComboBox { padding-right: 6px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none;
                       border-left: 1px solid #34373d; border-top-right-radius: 7px; border-bottom-right-radius: 7px; }
QComboBox::down-arrow { image: url(%ARROW%); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #24262a; selection-background-color: #df7b5a; border: 1px solid #3a3d44; }
QFrame#line { background: #2a2c30; max-height: 1px; }
"""

def arrowIcon() -> str:
    """Chevron for the combo boxes, drawn once into ~/.claude-widget/arrow.png."""
    path = LIMITS.parent / "arrow.png"
    if not path.exists():
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(QPen(QColor("#c9ccd3"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        q.drawPolyline([QPointF(6, 9), QPointF(12, 15), QPointF(18, 9)])
        q.end()
        path.parent.mkdir(parents=True, exist_ok=True)
        pm.save(str(path))
    return str(path).replace("\\", "/")


def iconPixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(0.5, 0.5, size - 1, size - 1)
    path = QPainterPath()
    path.addRoundedRect(r, size * 0.24, size * 0.24)
    bg = QLinearGradient(r.topLeft(), r.bottomRight())
    bg.setColorAt(0, QColor("#2e2528"))
    bg.setColorAt(1, QColor("#141517"))
    q.fillPath(path, bg)
    q.setPen(QPen(QColor(255, 255, 255, 38), max(1.0, size / 128)))
    q.drawPath(path)
    w = max(2.2, size * 0.115)
    box = QRectF(size * 0.2, size * 0.2, size * 0.6, size * 0.6)
    q.setPen(QPen(QColor(255, 255, 255, 36), w))
    q.drawEllipse(box)
    span = -int(0.72 * 360 * 16)
    if size >= 32:                       # soft glow under the arc
        q.setPen(QPen(QColor(223, 123, 90, 60), w * 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        q.drawArc(box, 90 * 16, span)
    q.setPen(QPen(ACCENT, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    q.drawArc(box, 90 * 16, span)
    if size >= 48:                       # Claude-style spark in the middle
        c = size / 2
        ray = size * 0.13
        q.setPen(QPen(QColor("#f3b08f"), max(2.0, size * 0.035), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for k in range(4):
            ang = math.radians(k * 45)
            dx, dy = ray * math.cos(ang), ray * math.sin(ang)
            q.drawLine(QPointF(c - dx, c - dy), QPointF(c + dx, c + dy))
    q.end()
    return pm


def appIcon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(iconPixmap(size))
    return icon


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ClaudeWidget"
OLD_LNK = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Claude Widget.lnk"


def startupEnabled() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return OLD_LNK.exists()


def setStartup(on: bool):
    """Start with Windows through the per-user Run registry key (no admin); also removes an older startup shortcut."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            exe = Path(sys.executable).with_name("pythonw.exe")
            cmd = f'"{exe if exe.exists() else sys.executable}" "{Path(__file__).resolve()}"'
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    try:
        OLD_LNK.unlink()
    except OSError:
        pass


def checkIcon() -> str:
    """White tick drawn once into ~/.claude-widget/check.png (Qt style sheets need an image file)."""
    path = LIMITS.parent / "check.png"
    if not path.exists():
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        q.drawPolyline([QPointF(3.8, 8.4), QPointF(6.7, 11.3), QPointF(12.2, 4.9)])
        q.end()
        path.parent.mkdir(parents=True, exist_ok=True)
        pm.save(str(path))
    return str(path).replace("\\", "/")


DUR_ATTENTION = ((5, "5 seconds"), (10, "10 seconds"), (15, "15 seconds"), (30, "30 seconds"),
                 (60, "1 minute"), (0, "Until I answer or click"))
DUR_DONE = ((3, "3 seconds"), (6, "6 seconds"), (10, "10 seconds"), (30, "30 seconds"), (0, "Until I click"))


class SettingsWindow(QWidget):
    """All options in one place; every change is applied and saved at once."""

    def __init__(self, mgr):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle("Claude widget - Settings")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet(QSS.replace("%CHECK%", checkIcon()).replace("%ARROW%", arrowIcon()))
        self.setFixedWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 14, 22, 18)
        lay.setSpacing(2)

        # --- monitors
        lay.addWidget(self.section("MONITORS"))
        self.allBox = self.check("All monitors", mgr.showAll(), self.onAll)
        lay.addWidget(self.allBox)
        self.screenBoxes = {}
        for sc in QGuiApplication.screens():
            g = sc.geometry()
            name = sc.name().strip("\\.")
            box = self.check(f"{name}   ({g.width()} x {g.height()})", mgr.showAll() or sc.name() in mgr.names(),
                             lambda on, n=sc.name(): self.onScreen(n))
            box.setEnabled(not mgr.showAll())
            box.setContentsMargins(22, 0, 0, 0)
            self.screenBoxes[sc.name()] = box
            lay.addWidget(box)

        # --- appearance
        lay.addWidget(self.section("APPEARANCE"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Strip background"))
        row.addStretch()
        self.swatch = QPushButton()
        self.swatch.setFixedSize(54, 26)
        self.swatch.clicked.connect(self.pickColour)
        row.addWidget(self.swatch)
        clear = QPushButton("Transparent")
        clear.setFixedWidth(104)
        clear.clicked.connect(self.clearColour)
        row.addWidget(clear)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Strip text"))
        row.addStretch()
        self.fgSwatch = QPushButton()
        self.fgSwatch.setFixedSize(54, 26)
        self.fgSwatch.clicked.connect(self.pickText)
        row.addWidget(self.fgSwatch)
        default = QPushButton("White")
        default.setFixedWidth(104)
        default.clicked.connect(self.clearText)
        row.addWidget(default)
        lay.addLayout(row)
        self.paintSwatch()

        # --- popups
        lay.addWidget(self.section("POPUPS"))
        lay.addWidget(self.check("Popup when Claude needs me", mgr.popupOn(), mgr.setPopup))
        lay.addLayout(self.durationRow("Stays for", DUR_ATTENTION, mgr.popupSecs(), mgr.setPopupSecs))
        lay.addWidget(self.hint("Permission requests, questions with choices, dialogs."))
        lay.addWidget(self.check("Popup when Claude finishes (your turn)", mgr.doneOn(), mgr.setDone))
        lay.addLayout(self.durationRow("Stays for", DUR_DONE, mgr.doneSecs(), mgr.setDoneSecs))
        lay.addWidget(self.hint("Every time a session ends its turn, including plain-text questions."))

        # --- usage data
        lay.addWidget(self.section("USAGE DATA"))
        lay.addWidget(self.check("Fetch usage from Anthropic (every 3 min)", mgr.oauthOn(), mgr.setOauth))
        lay.addWidget(self.hint("Uses your Claude Code login to ask Anthropic directly. Not an officially supported "
                                "use: read the README before turning it on."))

        # --- startup
        lay.addWidget(self.section("STARTUP"))
        lay.addWidget(self.check("Start with Windows", startupEnabled(), self.onStartup))

        # --- position
        lay.addWidget(self.section("POSITION"))
        self.lockBox = self.check("Lock position", mgr.locked(), mgr.setLocked)
        lay.addWidget(self.lockBox)
        row = QHBoxLayout()
        self.reset = QPushButton("Move strips back to the left")
        self.reset.setEnabled(not mgr.locked())
        self.reset.clicked.connect(mgr.resetPositions)
        row.addWidget(self.reset)
        row.addStretch()
        lay.addLayout(row)
        self.adjustSize()
        self.setMinimumHeight(lay.totalHeightForWidth(self.width()))      # wrapped hints need their full height
        scr = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).geometry()
        self.move(scr.center().x() - self.width() // 2, scr.center().y() - self.height() // 2)

    # ---- builders
    def section(self, text):
        label = QLabel(text)
        label.setObjectName("section")
        return label

    def hint(self, text):
        label = QLabel(text)
        label.setObjectName("hint")
        label.setWordWrap(True)
        label.setContentsMargins(26, 0, 0, 4)
        return label

    def check(self, text, on, slot):
        box = QCheckBox(text)
        box.setChecked(bool(on))
        box.toggled.connect(slot)
        return box

    def durationRow(self, label, options, current, setter):
        row = QHBoxLayout()
        row.setContentsMargins(26, 0, 0, 0)
        row.addWidget(QLabel(label))
        combo = QComboBox()
        for secs, text in options:
            combo.addItem(text, secs)
        i = combo.findData(current)
        combo.setCurrentIndex(i if i >= 0 else 0)
        combo.currentIndexChanged.connect(lambda _=0: setter(combo.currentData()))
        row.addWidget(combo)
        row.addStretch()
        return row

    # ---- slots
    def onStartup(self, on):
        try:
            setStartup(on)
        except OSError as e:
            logError(type(e), f"startup: {e}", None)

    def syncLock(self):
        on = self.mgr.locked()
        self.lockBox.blockSignals(True)
        self.lockBox.setChecked(on)
        self.lockBox.blockSignals(False)
        self.reset.setEnabled(not on)

    def onAll(self, on):
        mgr = self.mgr
        if on:
            mgr.setScreens("all")
        else:   # keep what is shown now, but selectable one by one
            mgr.setScreens([sc.name() for sc in QGuiApplication.screens()])
        for name, box in self.screenBoxes.items():
            box.blockSignals(True)
            box.setChecked(True)
            box.blockSignals(False)
            box.setEnabled(not on)

    def onScreen(self, name):
        self.mgr.toggleScreen(name)
        shown = {sc.name() for sc in self.mgr.wanted()}
        for n, box in self.screenBoxes.items():     # the last monitor cannot be unchecked
            box.blockSignals(True)
            box.setChecked(n in shown)
            box.blockSignals(False)

    def paintSwatch(self):
        c = self.mgr.bgColor()
        css = (f"background: rgba({c.red()},{c.green()},{c.blue()},{c.alpha()});" if c.alpha()
               else "background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #2a2c30, stop:0.5 #2a2c30, stop:0.5 #17181a, stop:1 #17181a);")
        self.swatch.setStyleSheet(f"QPushButton {{ {css} border: 1px solid #5a5f6a; border-radius: 7px; }}")
        f = self.mgr.fgColor()
        self.fgSwatch.setStyleSheet(f"QPushButton {{ background: {f.name()}; border: 1px solid #5a5f6a; border-radius: 7px; }}")

    def pickColour(self):
        self.mgr.chooseBackground(self)
        self.paintSwatch()

    def pickText(self):
        self.mgr.chooseForeground(self)
        self.paintSwatch()

    def clearText(self):
        self.mgr.setForeground(None)
        self.paintSwatch()

    def clearColour(self):
        self.mgr.setBackground(None)
        self.paintSwatch()


class Strip(Base):
    """Compact, sits inside the taskbar. Click opens the panel; drag moves it along the taskbar."""
    H = 40

    def __init__(self, model, panel: Panel, mgr, screen):
        super().__init__(model)
        self.panel = panel
        self.mgr = mgr
        self.hover = False
        self.press: QPointF | None = None
        self.moved = False
        self.gx = self.gy = None
        self.embedded = False
        self.embedFailed = False
        self.selected = True
        self.dirty = True
        self.tray = None
        self.lastPush = 0.0
        self.fullscreenHidden = False
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(336, self.H)
        self.scr = screen
        self.place()

    # taskbar geometry: the strip between the full screen and the available area
    def taskbarRect(self):
        scr = self.scr
        full, avail = scr.geometry(), scr.availableGeometry()
        if full.bottom() > avail.bottom():       # bottom taskbar
            return full.left(), avail.bottom() + 1, full.width(), full.bottom() - avail.bottom()
        return None

    def place(self, x=None):
        scr = self.scr.geometry()
        tb = self.taskbarRect()
        if x is None:
            try:
                x = int(self.mgr.state.get("x", {}).get(self.scr.name()))
            except (ValueError, TypeError):
                x = scr.left() + 12
            if not (scr.left() <= x <= scr.right() - self.width()):
                x = scr.left() + 12
        if tb:
            tx, ty, tw, th = tb
            y = ty + (th - self.H) // 2
        else:                                    # auto-hide / side taskbar: bottom edge of the screen
            tx, tw = scr.left(), scr.width()
            y = scr.bottom() - self.H - 4
        x = max(tx, min(x, tx + tw - self.width()))
        self.move(x, y)

    # ---- embedding: the strip is a CHILD window of the taskbar, so it follows the taskbar's own
    # z-order (it stays visible when Start opens, exactly like TrafficMonitor). If that fails it falls
    # back to a plain topmost window.
    def x(self):
        return self.gx if self.gx is not None else super().x()

    def y(self):
        return self.gy if self.gy is not None else super().y()

    def move(self, *a):
        pt = a[0] if len(a) == 1 else None
        self.gx, self.gy = (pt.x(), pt.y()) if pt is not None else (a[0], a[1])
        if self.embedded:
            self.nativePlace()
        else:
            super().move(self.gx, self.gy)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.embedded and not self.embedFailed:
            QTimer.singleShot(0, self.embed)

    def setSelected(self, on: bool):
        self.selected = on
        if self.embedded:
            ctypes.windll.user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            ctypes.windll.user32.ShowWindow(wintypes.HWND(int(self.winId())), 8 if on and not self.fullscreenHidden else 0)
        else:                                  # fallback window (not inside the taskbar)
            self.setVisible(on)
        self.dirty = True

    def trayFor(self):
        g, dpr = self.scr.geometry(), self.scr.devicePixelRatio()
        for hwnd, left, top, right, bottom in trayWindows():
            if abs(left - g.left()) <= 3 and abs(right - (g.left() + g.width() * dpr)) <= 3:
                return hwnd
        return None

    def embed(self):
        try:
            tb = self.taskbarRect()
            tray = self.trayFor() if tb else None          # no bottom taskbar: stay a plain window
            if not tray:
                self.embedFailed = True
                if not self.selected:
                    self.hide()
                return
            user32 = ctypes.windll.user32
            user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
            hwnd = wintypes.HWND(int(self.winId()))
            style = user32.GetWindowLongPtrW(hwnd, -16)
            style = (style & ~0x80000000) | 0x40000000 | 0x10000000    # -WS_POPUP +WS_CHILD +WS_VISIBLE
            user32.SetWindowLongPtrW(hwnd, -16, style)
            if not user32.SetParent(hwnd, wintypes.HWND(tray)) and ctypes.get_last_error():
                raise OSError("SetParent failed")
            self.tray = tray
            self.embedded = True
            self.nativePlace()
            self.dirty = True
            if not self.selected:
                user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
                user32.ShowWindow(hwnd, 0)
            self.pushFrame()
        except Exception:
            self.embedFailed = True
            logError(*sys.exc_info())

    # Qt's own repaint of a translucent window stops reaching the screen once the window is a child of the
    # taskbar, so an embedded strip pushes its frames itself with UpdateLayeredWindow.
    def update(self, *a):
        super().update(*a)
        self.dirty = True

    def pushFrame(self):
        if not self.embedded or not self.selected or self.fullscreenHidden or not self.isVisible():
            return
        if not self.dirty and time.time() - self.lastPush < 1.0:      # Windows redraws the taskbar and wipes the
            return                                                     # layered surface: resend at least once a second
        self.dirty = False
        self.lastPush = time.time()
        dpr = self.scr.devicePixelRatio()
        w, h = round(self.width() * dpr), round(self.height() * dpr)
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        img.setDevicePixelRatio(dpr)
        self.render(img)
        gdi, user32 = ctypes.windll.gdi32, ctypes.windll.user32
        for fn, res, args in (
                (gdi.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
                (gdi.CreateDIBSection, wintypes.HBITMAP, [wintypes.HDC, ctypes.c_void_p, ctypes.c_uint,
                                                          ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]),
                (gdi.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
                (gdi.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]),
                (gdi.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
                (user32.GetDC, wintypes.HDC, [wintypes.HWND]),
                (user32.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
                (user32.UpdateLayeredWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
                                                             wintypes.HDC, ctypes.c_void_p, wintypes.DWORD,
                                                             ctypes.c_void_p, wintypes.DWORD])):
            fn.restype, fn.argtypes = res, args

        class BitmapInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("width", ctypes.c_long), ("height", ctypes.c_long),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                        ("imageSize", wintypes.DWORD), ("xppm", ctypes.c_long), ("yppm", ctypes.c_long),
                        ("used", wintypes.DWORD), ("important", wintypes.DWORD)]

        class Blend(ctypes.Structure):
            _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]

        class Pt(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class Sz(ctypes.Structure):
            _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

        hwnd = wintypes.HWND(int(self.winId()))
        screen = user32.GetDC(None)
        mem = gdi.CreateCompatibleDC(screen)
        bmi = BitmapInfo(ctypes.sizeof(BitmapInfo), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)    # top-down 32-bit
        bits = ctypes.c_void_p()
        bmp = gdi.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        try:
            data = img.constBits()
            raw = data.asstring(w * h * 4) if hasattr(data, 'asstring') else bytes(data)    # PyQt voidptr / PySide memoryview
            ctypes.memmove(bits, raw, w * h * 4)
            old = gdi.SelectObject(mem, bmp)
            size, src, blend = Sz(w, h), Pt(0, 0), Blend(0, 0, 255, 1)        # AC_SRC_OVER, 255, AC_SRC_ALPHA
            ok = user32.UpdateLayeredWindow(hwnd, screen, None, ctypes.byref(size), mem, ctypes.byref(src), 0,
                                            ctypes.byref(blend), 2)           # ULW_ALPHA
            self.ulwResult = (ok, ctypes.GetLastError() if not ok else 0)
            gdi.SelectObject(mem, old)
        finally:
            gdi.DeleteObject(bmp)
            gdi.DeleteDC(mem)
            user32.ReleaseDC(None, screen)

    def foregroundWindow(self):
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        return user32.GetForegroundWindow()

    def coveredByFullscreen(self) -> bool:
        """True when the foreground window of another program covers this whole monitor (a game, a VM...)."""
        user32 = ctypes.windll.user32
        fg = self.foregroundWindow()
        if not fg:
            return False
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(fg, buf, 64)
        if buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"):
            return False
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        if pid.value == os.getpid():
            return False
        r = wintypes.RECT()
        user32.GetWindowRect(fg, ctypes.byref(r))
        g, dpr = self.scr.geometry(), self.scr.devicePixelRatio()
        left, top = g.left(), g.top()
        right, bottom = left + g.width() * dpr, top + g.height() * dpr
        return r.left <= left + 2 and r.top <= top + 2 and r.right >= right - 2 and r.bottom >= bottom - 2

    def checkFullscreen(self):
        """Hide the strip while a full-screen window covers its monitor, show it again afterwards."""
        if not self.embedded:
            return
        covered = self.coveredByFullscreen()
        if covered != self.fullscreenHidden:
            self.fullscreenHidden = covered
            user32 = ctypes.windll.user32
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow(wintypes.HWND(int(self.winId())), 0 if covered or not self.selected else 8)    # SW_HIDE / SW_SHOWNA
            self.dirty = True

    def nativePlace(self):
        tb = self.taskbarRect()
        if not tb or self.gx is None:
            return
        tx, ty = tb[0], tb[1]
        dpr = self.scr.devicePixelRatio()
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 5
        user32.SetWindowPos(wintypes.HWND(int(self.winId())), wintypes.HWND(0),        # HWND_TOP: above the taskbar's XAML layer
                            round((self.gx - tx) * dpr), round((self.gy - ty) * dpr),
                            round(self.width() * dpr), round(self.height() * dpr), 0x0010 | 0x0040)

    def saveX(self):
        self.mgr.state.setdefault("x", {})[self.scr.name()] = self.x()
        self.mgr.save()

    # ---- input ----
    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.press = QPointF(QCursor.pos())
            self.start_x = self.x()
            self.moved = False

    def mouseMoveEvent(self, e):
        if self.press is None or self.mgr.locked():
            return
        dx = QCursor.pos().x() - self.press.x()
        if abs(dx) > 5:
            self.moved = True
        if self.moved:
            self.place(int(self.start_x + dx))

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or self.press is None:
            return
        self.press = None
        if self.moved:
            self.saveX()
        elif self.panel.isVisible():
            self.panel.hide()
        elif time.time() - self.panel.closed_at > 0.25:   # the click that closed the panel must not reopen it
            self.panel.showAbove(self)

    def contextMenuEvent(self, e):
        m = QMenu()                      # no parent: a child of the taskbar would draw under it
        m.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        QTimer.singleShot(0, lambda: keepOnTop(m))
        m.addAction("Settings...", self.mgr.openSettings)
        m.addAction("Refresh", lambda: (self.model.read(), self.update()))
        lock = m.addAction("Lock position")
        lock.setCheckable(True)
        lock.setChecked(self.mgr.locked())
        lock.toggled.connect(self.mgr.setLocked)
        m.addSeparator()
        m.addAction("Exit", QApplication.quit)
        m.exec(QCursor.pos())

    # ---- painting: transparent, taskbar-button look ----
    def refresh(self):
        now = time.time()
        lines = []
        for label, used, resets, length in self.model.windows():
            if used is not None and resets and resets > now:
                lines.append(f"{label}: {used:.0f}%  (reset in {fmtDelta(resets - now)})")
            else:
                lines.append(f"{label}: --")
        b, w, i = self.model.counts()
        lines.append(f"Sessions: {b} working, {w} waiting, {i} idle")
        for r in self.model.sessions:
            if r["status"] == "waiting":
                lines.append(f"  ! {r['name']}: {r['waitingFor'] or 'needs your attention'}")
        self.setToolTip("\n".join(lines))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        # a (nearly) invisible fill keeps the whole strip clickable; hover = taskbar-button highlight
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 8, 8)
        p.fillPath(path, self.mgr.bgColor())          # custom background (default: invisible)
        p.fillPath(path, QColor(255, 255, 255, 22 if self.hover else 1))   # hover highlight / keeps it clickable
        p.setPen(QPen(QColor(255, 255, 255, 90 if self.hover else 60), 1))   # 1 px border
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        now = time.time()
        fg = self.mgr.fgColor()
        x = 10
        for label, used, resets, length in self.model.windows():
            valid = used is not None and resets is not None and resets > now
            col = ACCENT if valid and used < 90 else RED if valid else DIM
            tick = (length - (resets - now)) / length if valid else None
            cy = self.height() / 2
            self.miniRing(p, x + 18, cy, 15.5, used if valid else None, tick, col)
            soft = QColor(col)
            soft.setAlpha(170)
            self.ringLabel(p, x + 18, cy, f"{used:.0f}" if valid else "--", valid, fg)
            self.text(p, x + 42, 3, fmtShort(resets - now) if valid else "--", 13, fg, bold=True, w=60)
            self.text(p, x + 42, 21, "5h Session" if length == FIVE_H else "Weekly", 10, fg, w=64)
            x += 108
        # separator + sessions
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawLine(x - 4, 9, x - 4, self.height() - 9)
        b, w, i = self.model.counts()
        cx = x + 9
        shown = False
        idle = QColor("#4a4f5a")
        for n, col in ((b, AMBER), (w, RED), (i, idle)):      # working, waiting, idle: all shown together
            if n:
                shown = True
                self.dot(p, cx, self.height() / 2, col, pulse=(col is AMBER))
                self.textMid(p, cx + 9, self.height() / 2, str(n), 15, fg)
                cx += 32
        if not shown:
            self.dot(p, cx, self.height() / 2, idle)
            self.textMid(p, cx + 9, self.height() / 2, "–", 15, fg)

    def textMid(self, p, x, cy, s, px, color):
        """Bold text whose digits are centred vertically on cy (same line as the dot)."""
        f = QFont("Segoe UI")
        f.setBold(True)
        f.setPixelSize(px)
        p.setFont(f)
        p.setPen(color)
        p.drawText(QPointF(x, cy + QFontMetricsF(f).capHeight() / 2), s)

    def ringLabel(self, p, cx, cy, num, withPercent, color=TXT):
        """Number + '%' centred in the ring, horizontally and vertically (same baseline)."""
        npx = 12 if len(num) < 3 else 10
        nf = QFont("Segoe UI")
        nf.setBold(True)
        nf.setPixelSize(npx)
        pf = QFont("Segoe UI")
        pf.setBold(True)
        pf.setPixelSize(8)
        nm, pm = QFontMetricsF(nf), QFontMetricsF(pf)
        wn = nm.horizontalAdvance(num)
        wp = pm.horizontalAdvance("%") + 0.5 if withPercent else 0
        left = cx - (wn + wp) / 2
        base = cy + nm.capHeight() / 2
        p.setFont(nf)
        p.setPen(color)
        p.drawText(QPointF(left, base), num)
        if withPercent:
            p.setFont(pf)
            soft = QColor(color)
            p.setPen(color)
            p.drawText(QPointF(left + wn + 0.5, base), "%")

    def miniRing(self, p, cx, cy, rad, used, tick, col):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(TRACK, 3.5))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        if used:
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            p.setPen(QPen(col, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(box, 90 * 16, -int(min(used, 100) / 100 * 360 * 16))
        if tick is not None:
            a = math.radians(90 - tick * 360)
            p.setPen(QPen(QColor(255, 255, 255, 190), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx + (rad - 3.5) * math.cos(a), cy - (rad - 3.5) * math.sin(a)),
                       QPointF(cx + (rad + 2.5) * math.cos(a), cy - (rad + 2.5) * math.sin(a)))

    def dot(self, p, cx, cy, col, pulse=False):
        g = QColor(col)
        r = 7.0
        g.setAlpha(60)
        if pulse:   # working: halo breathing ~1.2 s
            k = (math.sin(time.time() * 5.2) + 1) / 2
            r = 6.5 + 3.5 * k
            g.setAlpha(int(110 - 70 * k))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy), 4, 4)


class Manager:
    """One strip per chosen monitor; the choice is saved in state.json."""

    def __init__(self, model, panel):
        self.model, self.panel = model, panel
        self.state = self.load()
        self.pool: dict[str, Strip] = {}      # one strip per monitor, created once at start-up
        self.popups: dict[str, AttentionPopup] = {}
        self.donePopups: dict[str, AttentionPopup] = {}
        self.prevStatus = None
        self.doneRows: dict[int, dict] = {}
        self.prevWaiting = None
        QGuiApplication.instance().screenAdded.connect(lambda _: self.apply())
        QGuiApplication.instance().screenRemoved.connect(lambda _: self.apply())

    @staticmethod
    def load() -> dict:
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save(self):
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(self.state), encoding="utf-8")
        except OSError:
            pass

    def bgColor(self) -> QColor:
        v = self.state.get("bg")
        c = QColor(v) if v else QColor(0, 0, 0, 0)
        return c if c.isValid() else QColor(0, 0, 0, 0)

    def fgColor(self) -> QColor:
        c = QColor(self.state.get("fg") or "")
        return c if c.isValid() else QColor(TXT)

    def setForeground(self, c: QColor | None):
        if c is None:
            self.state.pop("fg", None)
        else:
            self.state["fg"] = c.name()
        self.save()
        for st in self.each():
            st.update()

    def chooseForeground(self, parent=None):
        c = QColorDialog.getColor(self.fgColor(), parent, "Strip text colour")
        if c.isValid():
            self.setForeground(c)

    def setBackground(self, c: QColor | None):
        if c is None:
            self.state.pop("bg", None)
        else:
            self.state["bg"] = c.name(QColor.NameFormat.HexArgb)
        self.save()
        for st in self.each():
            st.update()

    def chooseBackground(self, parent=None):
        cur = self.bgColor()
        c = QColorDialog.getColor(cur if cur.alpha() else QColor("#1f2124"), parent, "Strip background colour",
                                  QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if c.isValid():
            self.setBackground(c)

    def oauthOn(self) -> bool:
        return bool(self.state.get("oauth", False))          # off by default: opt-in

    def setOauth(self, on: bool):
        self.state["oauth"] = bool(on)
        self.save()
        probe = getattr(self, "probe", None)
        if on and probe is not None:
            probe.kick.set()                                  # first check now, not in 3 minutes

    def locked(self) -> bool:
        return bool(self.state.get("locked", False))

    def setLocked(self, on: bool):
        on = bool(on)
        if on == self.locked():
            return
        self.state["locked"] = on
        self.save()
        win = getattr(self, "settings", None)       # keep the Settings checkbox in step with the menu
        if win is not None:
            win.syncLock()

    def popupOn(self) -> bool:
        return bool(self.state.get("popup", True))

    def popupSecs(self) -> int:
        try:
            return max(0, int(self.state.get("popup_secs", 10)))
        except (TypeError, ValueError):
            return 10

    def setPopup(self, on: bool):
        self.state["popup"] = bool(on)
        self.save()
        if not on:
            for pu in self.popups.values():
                pu.hide()

    def doneOn(self) -> bool:
        return bool(self.state.get("done_popup", False))      # off by default

    def doneSecs(self) -> int:
        try:
            return max(0, int(self.state.get("done_secs", 6)))
        except (TypeError, ValueError):
            return 6

    def setDone(self, on: bool):
        self.state["done_popup"] = bool(on)
        self.save()
        if not on:
            for pu in self.donePopups.values():
                pu.hide()

    def setDoneSecs(self, n: int):
        self.state["done_secs"] = int(n)
        self.save()

    def setPopupSecs(self, n: int):
        self.state["popup_secs"] = int(n)
        self.save()

    def tick(self):
        """Every 2 s: refresh data and pop the attention card when a session starts waiting."""
        self.model.read()
        for st in self.each():
            st.refresh()
        if self.panel.isVisible():
            self.panel.update()
        self.checkFinished()
        waiting = [r for r in self.model.sessions if r["status"] == "waiting"]
        keys = {(r["pid"], r["since"]) for r in waiting}
        fresh = keys - self.prevWaiting if self.prevWaiting is not None else set()
        self.prevWaiting = keys
        if not waiting:
            for pu in self.popups.values():
                pu.hide()
            return
        if self.popupOn() and fresh:
            for name, st in self.strips.items():
                pu = self.popups.setdefault(name, AttentionPopup(self.model, self))
                pu.present(st, waiting, self.popupSecs())
        else:
            for pu in self.popups.values():
                if pu.isVisible():
                    pu.rows = waiting[:4]
                    pu.update()

    def checkFinished(self):
        """busy -> idle = the session finished its turn and is waiting for the user."""
        cur = {r["pid"]: r for r in self.model.sessions}
        prev, self.prevStatus = self.prevStatus, {p: r["status"] for p, r in cur.items()}
        if prev is None:
            return
        for pid in [p for p, r in self.doneRows.items() if cur.get(p, {}).get("status") != "idle"]:
            self.doneRows.pop(pid)                     # working again or closed: no longer "finished"
        if not any(pu.isVisible() for pu in self.donePopups.values()):
            self.doneRows.clear()
        newly = [r for pid, r in cur.items() if prev.get(pid) == "busy" and r["status"] == "idle"]
        if not (newly and self.doneOn()):
            return
        for r in newly:
            self.doneRows[r["pid"]] = r
        for name, st in self.strips.items():
            pu = self.donePopups.setdefault(name, AttentionPopup(self.model, self, "done"))
            pu.present(st, list(self.doneRows.values()), self.doneSecs(), above=self.popups.get(name))

    def openSettings(self):
        if getattr(self, "settings", None) is None or not self.settings.isVisible():
            self.settings = SettingsWindow(self)
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def resetPositions(self):
        self.state.pop("x", None)
        self.save()
        for st in self.each():
            st.place(st.scr.geometry().left() + 12)

    def showAll(self) -> bool:
        return self.state.get("screens") == "all"

    def names(self) -> list:
        v = self.state.get("screens")
        return v if isinstance(v, list) else []

    def wanted(self):
        screens = QGuiApplication.screens()
        if self.showAll():
            return screens
        chosen = [sc for sc in screens if sc.name() in self.names()]
        if not chosen:   # first run, or the saved monitor is gone: the one under the mouse
            chosen = [QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()]
        return chosen

    def setScreens(self, value):
        self.state["screens"] = value
        self.save()
        self.apply()

    def toggleScreen(self, name: str):
        cur = [sc.name() for sc in self.wanted()]
        cur = [n for n in cur if n != name] if name in cur else cur + [name]
        if cur:   # never leave the widget with no monitor
            self.setScreens(cur)

    def apply(self):
        """A strip window created while the widget is running does not show up, one created at start-up does:
        so every monitor gets its strip at start and the selection only shows or hides it."""
        want = {sc.name(): sc for sc in self.wanted()}
        for sc in QGuiApplication.screens():
            st = self.pool.get(sc.name())
            if st is None:
                st = Strip(self.model, self.panel, self, sc)
                st.selected = sc.name() in want
                self.pool[sc.name()] = st
                st.refresh()
                st.show()
            else:
                st.setSelected(sc.name() in want)
        for name in [n for n in self.pool if n not in {sc.name() for sc in QGuiApplication.screens()}]:
            self.pool.pop(name).close()               # monitor unplugged

    @property
    def strips(self) -> dict:
        return {n: st for n, st in self.pool.items() if st.selected}

    def each(self):
        return list(self.strips.values())


def logError(kind, value, tb):
    import traceback
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(kind, value, tb)) + "\n")
    except OSError:
        pass


def main():
    args = sys.argv[1:]
    base = Path(args[args.index("--test") + 1]) if "--test" in args else None
    try:   # own taskbar identity: no "Python" group/icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ClaudeWidget.Usage")
    except (AttributeError, OSError):
        pass
    app = QApplication(sys.argv)
    app.setWindowIcon(appIcon())
    app.setApplicationName("Claude widget")
    app.setQuitOnLastWindowClosed(False)   # strips are Tool windows: closing a dialog must not quit the app
    sys.excepthook = logError              # pythonw has no console; PyQt aborts on an unhandled slot error
    model = Model(base)
    model.read()
    panel = Panel(model)
    mgr = Manager(model, panel)
    mgr.apply()
    if base is None:                       # --test reads fake data: no network, no writes to the real file
        mgr.probe = UsageProbe(LIMITS, mgr.oauthOn)
        mgr.probe.start()

    tick = mgr.tick
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(2000)
    anim = QTimer()
    def animate():
        if model.counts()[0]:
            for st in mgr.each():
                st.update()
            if panel.isVisible():
                panel.update()
    anim.timeout.connect(animate)
    anim.start(60)
    top = QTimer()
    top.timeout.connect(lambda: [keepOnTop(st) for st in mgr.each()] if QApplication.activePopupWidget() is None else None)
    top.start(150)
    frames = QTimer()
    frames.timeout.connect(lambda: [st.pushFrame() for st in mgr.each()])
    frames.start(40)
    cover = QTimer()
    cover.timeout.connect(lambda: [st.checkFullscreen() for st in mgr.each()])
    cover.start(500)
    if "--where" in args:
        for st in mgr.each():
            print("screen", st.scr.name(), "strip", st.x(), st.y(), st.width(), st.height(), "taskbar", st.taskbarRect())
        return
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
