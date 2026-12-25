"""Goal "bar_drag": the bar can be dragged anywhere on any monitor, and it is still there after a restart."""
import tests  # first: a temporary settings folder, and hands off the mouse

import ctypes
import os
import subprocess
import sys
import unittest

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest

from meikipop.config.config import config
from tests.goals.features.fresh import ROOT, FreshMoji, with_monitors

GAP = 10  # between the bar and an edge that it snapped to


class TestDragging(FreshMoji):
    def setUp(self):
        super().setUp()
        self.screen = self.app.primaryScreen().availableGeometry()

    def test_goes_where_it_is_dragged_and_is_there_after_a_restart(self):
        start = self.control.area()
        wanted = start.translated(-200, 260)
        self.drag(self.control.bar, self.grip(), self.grip() + QPoint(-200, 260))
        self.assertEqual(self.control.area(), wanted)
        self.restart()
        self.assertEqual(self.control.area(), wanted)

    def test_can_be_grabbed_by_a_button_without_clicking_it(self):
        button, start = self.control.bar.translate, self.control.area()
        at = button.mapToGlobal(button.rect().center())
        self.drag(button, at, at + QPoint(-150, 200))
        self.assertEqual(self.control.area(), start.translated(-150, 200))
        self.assertFalse(config.translate_enabled)
        self.box.assert_not_called()
        self.click(self.control.bar.translate)  # and a click still works
        self.assertTrue(config.translate_enabled)
        self.assertEqual(self.control.area().topLeft(), start.translated(-150, 200).topLeft())

    def test_a_shaky_click_is_still_a_click(self):
        button, start = self.control.bar.translate, self.control.area()
        at = button.mapToGlobal(button.rect().center())
        self.drag(button, at, at + QPoint(3, 2))
        self.assertTrue(config.translate_enabled)
        self.assertEqual(self.control.area().top(), start.top())

    def test_snaps_gently_to_edges_and_the_middle(self):
        size = self.control.area().size()
        free = QPoint(self.screen.left() + 60, self.screen.top() + 200)
        for name, near, expected in (
                ("left", QPoint(self.screen.left() + GAP + 7, 200), lambda r: r.left() - self.screen.left()),
                ("right", QPoint(self.screen.right() - size.width() - GAP - 6, 200), lambda r: self.screen.right() - r.right()),
                ("top", QPoint(free.x(), self.screen.top() + GAP + 8), lambda r: r.top() - self.screen.top()),
                ("bottom", QPoint(free.x(), self.screen.bottom() - size.height() - GAP - 5), lambda r: self.screen.bottom() - r.bottom())):
            with self.subTest(edge=name):
                self.move_to(near)
                self.assertEqual(expected(self.control.area()), GAP)
        middle = self.screen.center().x() - size.width() // 2
        self.move_to(QPoint(middle + 9, 300))
        self.assertLessEqual(abs(self.control.area().center().x() - self.screen.center().x()), 1)
        self.move_to(QPoint(self.screen.left() + 45, 300))  # not near enough: it stays exactly there
        self.assertEqual(self.control.area().topLeft(), QPoint(self.screen.left() + 45, 300))

    def move_to(self, corner):
        self.drag(self.control.bar, self.grip(), self.grip() + corner - self.control.area().topLeft())

    def test_never_leaves_the_screen(self):
        for x in (-5000, 0, 5000):
            for y in (-5000, 0, 5000):
                self.drag(self.control.bar, self.grip(), self.grip() + QPoint(x, y))
                self.assertTrue(self.screen.contains(self.control.area()), (x, y, self.control.area()))
        self.move_to(QPoint(self.screen.right() - self.control.area().width() - GAP, 300))
        config.translate_enabled = True  # wider, because the languages have longer names
        config.translate_source_lang, config.translate_target_lang = "zh", "pt"
        self.control.refresh()
        self.assertTrue(self.screen.contains(self.control.area()))

    def test_a_double_click_on_its_icon_puts_it_back(self):
        start = self.control.area()
        self.drag(self.control.bar, self.grip(), self.grip() + QPoint(-150, 300))
        QTest.mouseDClick(self.control.bar.logo, Qt.MouseButton.LeftButton)
        self.assertEqual(self.control.area(), start)
        self.restart()
        self.assertEqual(self.control.area(), start)

    def test_hidden_its_tab_is_at_the_nearest_edge(self):
        size, s = self.control.area().size(), self.screen
        for edge, corner in (("top", QPoint(s.left() + 80, s.top() + 60)), ("left", QPoint(s.left() + 20, s.center().y())),
                             ("right", QPoint(s.right() - size.width() - 20, s.center().y())),
                             ("bottom", QPoint(s.left() + 80, s.bottom() - 90))):
            with self.subTest(edge=edge):
                self.move_to(corner)
                bar = self.control.area()
                self.click(self.control.bar.hide_button)
                tab = self.control.area()
                self.assertTrue(self.control.tab.isVisible() and not self.control.bar.isVisible())
                self.assertEqual(getattr(tab, edge)(), getattr(s, edge)())
                self.assertTrue(s.contains(tab))
                along = "x" if edge in ("top", "bottom") else "y"
                self.assertLessEqual(abs(getattr(tab.center(), along)() - getattr(bar.center(), along)()), 1)
                self.click(self.control.tab.button)
                self.assertEqual(self.control.area(), bar)


# (x, y, width, height, scale) of each monitor, with the size as Qt sees it
DESKS = {
    "one monitor at 125%": [(0, 0, 2048, 1152, 1.25)],
    "one monitor at 150%": [(0, 0, 1707, 960, 1.5)],
    "100% and 150%": [(0, 0, 2560, 1440, 1.0), (-1920, 0, 1280, 720, 1.5)],
    "125% and 100%": [(0, 0, 2048, 1152, 1.25), (2560, 100, 1920, 1080, 1.0)],
    "150% and 125%": [(0, 0, 1707, 960, 1.5), (0, 1440, 1536, 864, 1.25)],
}


class TestMonitors(unittest.TestCase):
    def run_on(self, desks, test):
        for name in desks:
            with self.subTest(monitors=name):
                passed, output = with_monitors(DESKS[name], f"tests.goals.features.bar_drag.OnTheseMonitors.{test}")
                self.assertTrue(passed, output[-1500:])

    def test_every_monitor_and_scaling(self):
        self.run_on(DESKS, "test_dragged_to_each_monitor")

    def test_a_monitor_that_is_gone(self):
        self.run_on([d for d in DESKS if len(DESKS[d]) > 1], "test_its_monitor_is_gone")


if "MOJI_MONITORS" in os.environ:  # started by TestMonitors
    class OnTheseMonitors(FreshMoji):
        def test_dragged_to_each_monitor(self):
            for screen in self.app.screens():
                s = screen.availableGeometry()
                corner = QPoint(s.left() + 26, s.center().y() + 60)  # the bar is almost as wide as the smallest one
                self.drag(self.control.bar, self.grip(), self.grip() + corner - self.control.area().topLeft())
                area = self.control.area()
                self.assertEqual(area.topLeft(), corner)
                self.assertTrue(s.contains(area))
                self.restart()
                self.assertEqual(self.control.area(), area)
                self.assertIs(self.app.screenAt(self.control.area().center()), screen)
                self.control.toggle_hidden()
                tab = self.control.area()
                self.assertTrue(s.contains(tab), tab)
                self.assertIn(True, [tab.left() == s.left(), tab.top() == s.top(), tab.right() == s.right(), tab.bottom() == s.bottom()])
                self.control.toggle_hidden()

        def test_its_monitor_is_gone(self):
            from unittest import mock
            from PyQt6.QtGui import QGuiApplication
            start = self.control.area()
            main, other = self.app.primaryScreen(), next(s for s in self.app.screens() if s is not self.app.primaryScreen())
            corner = other.availableGeometry().topLeft() + QPoint(90, 200)
            self.drag(self.control.bar, self.grip(), self.grip() + corner - self.control.area().topLeft())
            there = self.control.area()
            self.assertTrue(other.availableGeometry().contains(there))
            with mock.patch.object(QGuiApplication, "screens", lambda *_: [main]):
                self.control.refresh()
                self.assertEqual(self.control.area(), start)  # where everybody finds it
                self.restart()
                self.assertEqual(self.control.area(), start)
            self.control.refresh()  # plugged in again
            self.assertEqual(self.control.area(), there)


@unittest.skipUnless(sys.platform == "win32", "asks Windows")
class TestOnTheRealScreen(unittest.TestCase):
    def test_takes_no_focus_and_is_not_in_screenshots(self):
        """The real bar on the real desktop for two seconds. The offscreen windows of the other tests can't show this."""
        done = subprocess.run([sys.executable, "-W", "ignore", "-X", "utf8", "-m", "tests.goals.features.bar_drag", "OnTheDesktop"], cwd=ROOT,
                              env={**os.environ, "MOJI_DESKTOP": "yes"}, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertIn("Ran 1 test", done.stderr)
        self.assertNotIn("skipped", done.stderr)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if "MOJI_DESKTOP" in os.environ:  # started by TestOnTheRealScreen
    class OnTheDesktop(FreshMoji):
        def test_focus_and_screenshots(self):
            import mss
            from meikipop.utils import open_windows
            user = ctypes.windll.user32
            user.GetForegroundWindow.restype = user.GetAncestor.restype = user.SendMessageW.restype = ctypes.c_ssize_t
            user.GetAncestor.argtypes = [ctypes.c_ssize_t, ctypes.c_uint]
            user.SendMessageW.argtypes = [ctypes.c_ssize_t, ctypes.c_uint, ctypes.c_ssize_t, ctypes.c_ssize_t]
            user.GetWindowDisplayAffinity.argtypes = [ctypes.c_ssize_t, ctypes.c_void_p]
            self.assertEqual(self.app.platformName(), "windows")
            before = user.GetForegroundWindow()
            for screen in self.app.screens():
                s = screen.availableGeometry()
                corner = QPoint(s.left() + 70, s.center().y())
                self.drag(self.control.bar, self.grip(), self.grip() + corner - self.control.area().topLeft())
                for window in (self.control.bar, self.control.tab):
                    QTest.qWait(300)
                    handle = int(window.winId())
                    self.assertTrue(window.isVisible())
                    self.assertNotEqual(user.GetForegroundWindow(), handle)
                    # Windows asks this at every click on a window that isn't active. 3: leave the other one active
                    self.assertEqual(user.SendMessageW(handle, 0x0021, user.GetAncestor(handle, 2), 0x02010001), 3)
                    affinity = ctypes.c_uint32()
                    user.GetWindowDisplayAffinity(handle, ctypes.byref(affinity))
                    self.assertEqual(affinity.value, 0x11)  # left out of screenshots
                    self.assertNotIn(handle, [w.id for w in open_windows.open_windows()])  # and covers no text
                    self.assertFalse(self.is_in_a_screenshot(mss, window))
                    self.control.toggle_hidden()
            if user.GetForegroundWindow() != before:
                self.assertNotIn(user.GetForegroundWindow(), [int(self.control.bar.winId()), int(self.control.tab.winId())])

        def is_in_a_screenshot(self, mss, window):
            """Take pictures with the window in a color that nothing else has."""
            import numpy as np
            from unittest import mock
            with mock.patch.dict(window.theme, surface="#FF00C8"):
                window.update()
                QTest.qWait(150)
                with mss.mss() as grabber:
                    pixels = np.asarray(grabber.grab(grabber.monitors[0]))[..., :3]
            window.update()
            return bool((np.abs(pixels.astype(int) - (0xC8, 0, 0xFF)).max(axis=2) < 4).sum() > 200)


if __name__ == "__main__":
    unittest.main()
