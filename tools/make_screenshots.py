"""Regenerates docs/*.png with FAKE data (needs a real display; run it on your desktop)."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["QT_QPA_PLATFORM"] = "windows"
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"   # 1:1 pixels, whatever the display scaling

import claude_widget as cw  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
tmp = Path(tempfile.mkdtemp())
cw.STATE = tmp / "state.json"
(tmp / "sessions").mkdir()
now = time.time()
(tmp / "limits.json").write_text(json.dumps({"rate_limits": {
    "five_hour": {"used_percentage": 34, "resets_at": now + 2.5 * 3600},
    "seven_day": {"used_percentage": 52, "resets_at": now + 3.2 * 86400}}}), encoding="utf-8")


def session(i, name, status, wf=None, age=60):
    d = {"pid": os.getpid(), "cwd": "/demo/" + name, "name": name, "status": status,
         "statusUpdatedAt": (now - age) * 1000}
    if wf:
        d["waitingFor"] = wf
    (tmp / "sessions" / f"{i}.json").write_text(json.dumps(d), encoding="utf-8")


session(1, "docs-site", "waiting", "input needed", 120)
session(2, "api-gateway", "busy", age=240)
session(3, "mobile-app", "busy", age=660)
session(4, "infra", "idle", age=60)
session(5, "blog-engine", "idle", age=2280)
model = cw.Model(tmp)
model.read()
panel = cw.Panel(model)
mgr = cw.Manager(model, panel)
mgr.state = {"screens": [QGuiApplication.primaryScreen().name()]}
mgr.apply()
strip = mgr.each()[0]
strip.refresh()


def save(pixmap, name, background=None):
    if background:
        bg = QPixmap(pixmap.size())
        bg.fill(QColor(background))
        q = QPainter(bg)
        q.drawPixmap(0, 0, pixmap)
        q.end()
        pixmap = bg
    pixmap.save(str(ROOT / "docs" / name))


# strip: repainted (not upscaled) at 4x so text and rings stay sharp, on a transparent image with a dark
# rounded background of its own, so the corners are transparent
SCALE = 4
mgr.state["bg"] = "#1f2124"


def saveHd(widget, name):
    img = QImage(widget.width() * SCALE, widget.height() * SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)                                  # transparent: the rounded corners stay see-through
    q = QPainter(img)
    q.scale(SCALE, SCALE)
    widget.render(q, QPoint())
    q.end()
    img.save(str(ROOT / "docs" / name))


saveHd(strip, "strip.png")
mgr.state.pop("bg")
saveHd(panel, "panel.png")
pop = cw.AttentionPopup(model, mgr, "attention")
pop.present(strip, [r for r in model.sessions if r["status"] == "waiting"], 0)
saveHd(pop, "popup-attention.png")
done = cw.AttentionPopup(model, mgr, "done")
done.present(strip, [r for r in model.sessions if r["status"] == "idle"][:2], 0)
saveHd(done, "popup-finished.png")
settings = cw.SettingsWindow(mgr)
settings.show()
# generic monitor names in the picture: do not publish the hardware of the machine it was made on
from PySide6.QtWidgets import QCheckBox  # noqa: E402
generic = iter(("Monitor 1   (1920 x 1080)", "Monitor 2   (2560 x 1440)", "Monitor 3   (1920 x 1080)"))
for box in settings.findChildren(QCheckBox):
    if "(" in box.text() and " x " in box.text():
        box.setText(next(generic))
save(settings.grab(), "settings.png")
print("docs/ updated")
