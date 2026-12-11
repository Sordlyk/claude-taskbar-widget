"""Offscreen smoke tests of the windows and of the popup rules."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QMenu  # noqa: E402

import claude_widget as cw  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setQuitOnLastWindowClosed(False)
    return a


@pytest.fixture()
def env(app, tmp_path, monkeypatch):
    monkeypatch.setattr(cw, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(cw, "LIMITS", tmp_path / "limits.json")
    (tmp_path / "sessions").mkdir()
    (tmp_path / "limits.json").write_text(json.dumps({"rate_limits": {}}), encoding="utf-8")
    model = cw.Model(tmp_path)
    panel = cw.Panel(model)
    mgr = cw.Manager(model, panel)
    mgr.state = {"screens": [QGuiApplication.primaryScreen().name()], "popup": True, "popup_secs": 0,
                 "done_popup": True, "done_secs": 0}
    mgr.apply()

    def sess(name, status, wf=None):
        d = {"pid": os.getpid(), "cwd": "/x/" + name, "name": name, "status": status,
             "statusUpdatedAt": time.time() * 1000}
        if wf:
            d["waitingFor"] = wf
        (tmp_path / "sessions" / "1.json").write_text(json.dumps(d), encoding="utf-8")
    return mgr, sess


def shown(d):
    return any(p.isVisible() for p in d.values())


def test_attention_popup_only_on_new_waiting(env):
    mgr, sess = env
    sess("a", "waiting", "input needed")
    mgr.tick()
    assert not shown(mgr.popups)                 # already waiting at start: no popup
    sess("a", "busy")
    mgr.tick()
    sess("a", "waiting", "dialog open")
    mgr.tick()
    assert shown(mgr.popups)
    sess("a", "busy")
    mgr.tick()
    assert not shown(mgr.popups)                 # answered: gone


def test_finished_popup_follows_setting(env):
    mgr, sess = env
    mgr.state["done_popup"] = False
    sess("a", "busy")
    mgr.tick()
    sess("a", "idle")
    mgr.tick()
    assert not shown(mgr.donePopups)
    mgr.state["done_popup"] = True
    sess("a", "busy")
    mgr.tick()
    sess("a", "idle")
    mgr.tick()
    assert shown(mgr.donePopups)


def test_settings_window_applies_changes(env):
    mgr, _ = env
    w = cw.SettingsWindow(mgr)
    boxes = w.findChildren(QCheckBox)
    combos = w.findChildren(QComboBox)
    next(b for b in boxes if b.text().startswith("Popup when Claude needs")).setChecked(False)
    assert mgr.popupOn() is False
    combos[0].setCurrentIndex(2)
    assert mgr.popupSecs() == 15
    w.clearColour()
    assert "bg" not in mgr.state


def test_lock_position_same_in_menu_and_settings(env):
    mgr, _ = env
    mgr.settings = w = cw.SettingsWindow(mgr)
    box = next(b for b in w.findChildren(QCheckBox) if b.text() == "Lock position")
    assert not box.isChecked() and w.reset.isEnabled()
    mgr.setLocked(True)                      # as the right-click menu does
    assert box.isChecked() and not w.reset.isEnabled()
    box.setChecked(False)                    # as the Settings window does
    assert mgr.locked() is False and w.reset.isEnabled()
    mgr.setLocked(True)
    st = next(iter(mgr.each()))
    x0 = st.x()
    st.press = QPointF(0, 0)
    st.start_x = x0
    st.mouseMoveEvent(None)
    assert st.x() == x0 and not st.moved


def test_strip_and_panel_paint(env):
    mgr, sess = env
    sess("a", "busy")
    mgr.tick()
    strip = mgr.each()[0]
    assert not strip.grab().isNull()
    mgr.panel.show()
    assert not mgr.panel.grab().isNull()


def test_menu_api(app):
    m = QMenu()
    hit = []
    m.addAction("x", lambda: hit.append(1))
    assert len(m.actions()) == 1
