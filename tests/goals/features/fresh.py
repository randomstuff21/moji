"""Moji's real windows as someone who opens it for the first time gets them: every setting has its default value.
Only the OCR, the translator and the keyboard are pretended. The other files in this folder build on it."""
import tests  # first: a temporary settings folder, and hands off the mouse

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import QPoint, QPointF, QRect, Qt, QEvent
from PyQt6.QtGui import QFont, QFontDatabase, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from meikipop.config import config as config_module
from meikipop.config.config import Config, config
from meikipop.gui.control_bar import ControlBar
from meikipop.gui.region_selector import RegionSelector
from meikipop.gui.translate_overlay import TranslateController
from meikipop.gui.tray import TrayIcon
from meikipop.screenshot import screenmanager
from meikipop.screenshot.screenmanager import ScreenManager
from meikipop.translate.worker import TranslateWorker

ROOT = Path(__file__).parents[3]
DEFAULTS = {name: value for group in Config._SCHEMA.values() for name, value in group.items()}
SCREENS = [{"left": 0, "top": 0, "width": 2000, "height": 1000}] * 2


def write_monitors(folder, monitors):
    """A file that tells Qt which monitors to pretend. Each is (x, y, width, height, scale) with the size as Qt sees it."""
    screens = [dict(name=f"Monitor {i + 1}", x=x, y=y, width=w, height=h, dpr=scale, logicalDpi=96, logicalBaseDpi=96)
               for i, (x, y, w, h, scale) in enumerate(monitors)]
    (Path(folder) / "monitors.json").write_text(json.dumps(dict(screens=screens)), encoding="utf-8")


def _start_qt():
    """Qt's own pretend monitor is only 800 pixels wide, less than the bar needs."""
    if QApplication.instance() or "MOJI_MONITORS" in os.environ:
        return QApplication.instance()
    if "MOJI_DESKTOP" in os.environ:  # the few things that only the real desktop can show
        os.environ["QT_QPA_PLATFORM"] = "windows"
        return QApplication([])
    write_monitors(tests.FOLDER, [(0, 0, 1920, 1080, 1.0)])
    here = os.getcwd()
    os.chdir(tests.FOLDER)  # the path must not contain a colon, because Qt separates its options with it
    with mock.patch.dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=monitors.json"):
        app = QApplication([])
    os.chdir(here)
    return app


_APP = _start_qt()


def _use_the_real_font():
    """Pretend monitors come without fonts, and what Qt takes instead is much wider than what users see."""
    if QApplication.platformName() == "offscreen" and "Segoe UI" not in QFontDatabase.families():
        for file in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
            QFontDatabase.addApplicationFont(os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", file))
        QApplication.setFont(QFont("Segoe UI", 9))


class FreshMoji(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        _use_the_real_font()
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        for name, value in {**DEFAULTS, "is_enabled": True}.items():
            self.patch(mock.patch.object(config, name, value))
        # Really saved, but in a folder of this test
        self.patch(mock.patch.object(config_module, "CONFIG_PATH", os.path.join(self.folder.name, "config.ini")))
        self.patch(mock.patch.dict(sys.modules, {"keyboard": mock.Mock()}))
        self.patch(mock.patch.object(screenmanager, "mss")).mss.return_value.__enter__.return_value.monitors = SCREENS
        self.box = self.patch(mock.patch.object(RegionSelector, "get_region", return_value=QRect(5, 6, 300, 40)))
        self.start()
        self.addCleanup(self.close)

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def start(self):
        """What main.py builds."""
        self.worker = mock.Mock(effective_engine=TranslateWorker.effective_engine)
        self.controller = TranslateController(self.worker, mock.Mock())
        self.screens = ScreenManager(SimpleNamespace(), SimpleNamespace())
        with mock.patch.object(TrayIcon, "prevent_ghost_icon_on_win"):
            self.tray = TrayIcon(self.screens, mock.Mock(available_providers={}), mock.Mock(), mock.Mock(), mock.Mock(),
                                 self.controller)
        self.control = ControlBar(self.controller, self.screens, self.tray)
        self.app.processEvents()

    def close(self):
        if self.control.menu:
            self.control.menu.close()
        self.control.bar.hide()
        self.control.tab.hide()
        self.controller.hide_all()
        self.controller.mode_label.hide()
        self.tray.hide()

    def restart(self):
        """Close Moji and open it again: only what was saved in the settings file is left."""
        self.close()
        for name, value in DEFAULTS.items():
            setattr(config, name, value)
        config._load()
        self.start()

    def click(self, button, double=False):
        self.assertTrue(button.isVisible() and button.isEnabled(), f"{button.accessibleName() or button} can't be clicked")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        if double:
            QTest.mouseDClick(button, Qt.MouseButton.LeftButton)

    def send_mouse(self, widget, kind, at, buttons):
        """`at` is on the desktop, as for a real mouse."""
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        event = QMouseEvent(kind, QPointF(widget.mapFromGlobal(at)), QPointF(at), button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, event)

    def drag(self, widget, grab, to, steps=8, release=True):
        """Press `widget` at `grab` and pull it to `to`, both on the desktop."""
        left = Qt.MouseButton.LeftButton
        self.send_mouse(widget, QEvent.Type.MouseButtonPress, grab, left)
        for i in range(1, steps + 1):
            self.send_mouse(widget, QEvent.Type.MouseMove, grab + (to - grab) * i / steps, left)
        if release:
            self.send_mouse(widget, QEvent.Type.MouseButtonRelease, to, Qt.MouseButton.NoButton)

    def grip(self) -> QPoint:
        """A spot of the bar without a button, on the desktop."""
        body = self.control.area()
        return QPoint(body.left() + 4, body.center().y())


def with_monitors(monitors, test):
    """Runs `test` ("module.Class.test") in a program of its own that has these monitors, each (x, y, width, height, scale)
    with the size as Qt sees it. Returns whether it passed, and what it printed."""
    with tempfile.TemporaryDirectory() as folder:
        write_monitors(folder, monitors)
        code = ("import tests, os, sys, unittest; os.environ['QT_QPA_PLATFORM'] = 'offscreen:configfile=monitors.json'; "
                f"sys.path.insert(0, {str(ROOT)!r}); unittest.main(module=None, argv=['x', {test!r}])")
        done = subprocess.run([sys.executable, "-W", "ignore", "-X", "utf8", "-c", code], cwd=folder, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "src")]),
                                                                  "MOJI_MONITORS": "yes"})
    return done.returncode == 0 and "Ran 1 test" in done.stderr and "skipped" not in done.stderr, done.stderr
