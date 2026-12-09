"""Demo of the strip and the attention popup with FAKE data (touches neither real sessions nor your settings).
The demo strip is drawn exactly over the real one for ~30 s, then closes."""
import json, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_widget as widget
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
tmp = Path(tempfile.mkdtemp(prefix="cw_demo_"))
(tmp / "sessions").mkdir()
real = {}
try:
    real = json.loads(widget.STATE.read_text(encoding="utf-8"))
except (OSError, ValueError):
    pass
widget.STATE = tmp / "state.json"                     # demo never writes the real settings
state = {k: real[k] for k in ("screens", "x", "bg") if k in real}
state.update({"popup": True, "popup_secs": 6})

PID = os.getpid()
def sess(i, name, status, wf=None, age=20):
    d = {"pid": PID, "cwd": "c:/demo/" + name, "name": name, "status": status,
         "statusUpdatedAt": (time.time() - age) * 1000}
    if wf:
        d["waitingFor"] = wf
    (tmp / "sessions" / f"{i}.json").write_text(json.dumps(d), encoding="utf-8")
def limits(five, week):
    now = time.time()
    (tmp / "limits.json").write_text(json.dumps({"rate_limits": {
        "five_hour": {"used_percentage": five, "resets_at": now + 2.5 * 3600},
        "seven_day": {"used_percentage": week, "resets_at": now + 3.2 * 86400}}}), encoding="utf-8")

limits(34, 52)
sess(1, "docs-site", "busy"); sess(2, "api-gateway", "busy", age=240); sess(3, "infra", "idle", age=900)
model = widget.Model(tmp); model.read()
panel = widget.Panel(model)
mgr = widget.Manager(model, panel)
mgr.state = state
mgr.apply()
for st in mgr.each():
    st.raise_()
mgr.tick()

timer = QTimer(); timer.timeout.connect(mgr.tick); timer.start(1000)
anim = QTimer(); anim.timeout.connect(lambda: [s.update() for s in mgr.each()]); anim.start(60)
top = QTimer(); top.timeout.connect(lambda: [widget.keepOnTop(s) for s in mgr.each()]); top.start(500)

steps = [
    (7,  lambda: sess(1, "docs-site", "waiting", "input needed", age=1)),                         # popup, 1 session
    (15, lambda: (sess(2, "api-gateway", "waiting", "dialog open", age=1), limits(93, 52))),      # popup, 2 sessions + red ring
    (22, lambda: (sess(1, "docs-site", "busy"), sess(2, "api-gateway", "busy"))),                 # answered: popup gone
    (28, lambda: app.quit()),
]
for sec, fn in steps:
    QTimer.singleShot(sec * 1000, fn)
app.exec()
