"""Goal "follow a window": one window can be chosen. Only it is translated, also after it is moved or resized. Minimized,
covered and closed windows are handled. Choosing uses Moji's real windows, following uses the real worker and overlay on a pretend
screen, and the last part a real window of another program on the real desktop."""
import tests  # first: a temporary settings folder, and hands off the mouse

import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace as N
from unittest import mock

import numpy as np

from meikipop.config.config import config
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.gui.translate_overlay import physical_to_logical
from meikipop.translate import worker as worker_module
from meikipop.translate.worker import get_translate_area
from meikipop.utils import followed_window as module
from meikipop.utils.followed_window import CLOSED, FollowedWindow, MINIMIZED, OPEN, Window, followed_window
from meikipop.utils.open_windows import Window as OnScreen
from tests.goals.features.fresh import ROOT, FreshMoji
from tests.test_overlay_follows import FollowCase, H, SIZE, W

GAME = Window(11, r"C:\Games\Quest.exe", "GameWindow", "クエスト - Level 3")
BROWSER = Window(12, r"C:\Programs\browser.exe", "BrowserWindow", "News & weather - Browser")
NOTES = Window(13, r"C:\Programs\notes.exe", "NotesWindow", "Notes")


class OpenWindows:
    """The pretend windows of a computer: where they are, in front order. A minimized one has no place."""

    def __init__(self, case, **places):
        self.places = {GAME: dict(left=100, top=50, width=800, height=600), BROWSER: dict(left=0, top=0, width=1500, height=900), NOTES: None}
        user = N(IsWindow=lambda handle: any(w.id == handle for w in self.places))
        for name, value in dict(windows=lambda: list(self.places), area_of=lambda handle: self.get(handle)[1], _load=lambda: user, _user=user,
                                belongs_to=lambda handle, owner: handle == owner, LOOK_AGAIN=0).items():
            case.patch(mock.patch.object(module, name, value))
        user.GetClassNameW, user.InternalGetWindowText = "kind", "title"
        case.patch(mock.patch.object(module, "_text", lambda function, handle, size=0: getattr(self.get(handle)[0], function)))
        case.patch(mock.patch.object(module.sys, "platform", "win32"))
        followed_window.__init__()
        case.addCleanup(followed_window.__init__)

    def get(self, handle):
        return next((w, place) for w, place in self.places.items() if w.id == handle)


class TestChoosing(FreshMoji):
    def setUp(self):
        self.desktop = OpenWindows(self)
        super().setUp()

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def choose(self, window):
        """Click Window on the bar, then the title of a window."""
        self.click(self.control.bar.window_button)
        self.app.processEvents()
        titles = [a.text().replace("&&", "&") for a in self.control.menu.actions()]
        self.assertEqual(titles, [w.title for w in self.desktop.places])
        self.control.menu.actions()[titles.index(window.title)].trigger()
        self.control.menu.close()
        self.control._menu_closed = 0

    def test_someone_new_chooses_a_window_and_translates_it(self):
        self.choose(GAME)
        self.click(self.control.bar.translate)
        self.assertTrue(config.translate_enabled)
        self.assertEqual(get_translate_area(), self.desktop.places[GAME])
        self.assertTrue(self.control.bar.window_button.isChecked())
        self.box.assert_not_called()  # nobody had to draw a box
        self.assertIn("クエスト", self.control.bar.window_button.toolTip())
        self.assertIn("クエスト", self.controller.mode_name())

    def test_another_window_while_translating_and_back_to_the_full_screen(self):
        self.click(self.control.bar.translate)
        self.choose(GAME)
        self.assertEqual(get_translate_area(), self.desktop.places[GAME])
        self.choose(BROWSER)
        self.assertEqual(get_translate_area(), self.desktop.places[BROWSER])
        self.click(self.control.bar.full_screen)
        self.assertNotEqual(config.translate_area, "window")
        self.assertTrue(self.control.bar.full_screen.isChecked())

    def test_closing_the_list_changes_nothing(self):
        before = config.translate_area, self.screens.scan_area
        self.click(self.control.bar.window_button)
        self.control.menu.close()
        self.assertEqual((config.translate_area, self.screens.scan_area), before)
        self.assertFalse(self.control.bar.window_button.isChecked())

    def test_lookup_reads_only_that_window_too(self):
        self.choose(GAME)
        self.assertFalse(config.translate_enabled)
        self.assertEqual(self.screens.get_scan_geometry(), (100, 50, 800, 600))
        self.desktop.places[GAME] = dict(left=300, top=70, width=800, height=600)
        self.assertEqual(self.screens.get_scan_geometry(), (300, 70, 800, 600))
        self.desktop.places[GAME] = None
        self.assertIsNone(self.screens.area_now())

    def test_it_is_found_again_after_a_restart_also_with_a_new_title(self):
        self.click(self.control.bar.translate)
        self.choose(GAME)
        del self.desktop.places[GAME]
        again = GAME._replace(id=99, title="クエスト - Level 4")
        self.desktop.places[again] = dict(left=5, top=5, width=640, height=480)
        followed_window.__init__()
        self.restart()
        self.assertEqual(config.translate_area, "window")
        self.assertTrue(self.control.bar.window_button.isChecked())
        self.assertEqual(get_translate_area(), self.desktop.places[again])

    def test_another_window_of_the_same_program_is_not_taken_instead(self):
        self.click(self.control.bar.translate)
        self.choose(BROWSER)
        del self.desktop.places[BROWSER]
        self.desktop.places[BROWSER._replace(id=98, title="My bank account")] = dict(left=0, top=0, width=900, height=900)
        self.assertIsNone(get_translate_area())
        self.assertEqual(followed_window.state, CLOSED)

    def test_the_tray_menu_has_it_and_settings_keep_it(self):
        self.tray.window_menu.aboutToShow.emit()
        action = next(a for a in self.tray.window_menu.actions() if a.text() == GAME.title)
        action.trigger()
        self.assertEqual(config.translate_area, "window")
        dialog = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                translate_controller=self.controller)
        self.addCleanup(dialog.deleteLater)
        self.assertIn("クエスト", dialog.translate_area_combo.currentText())
        dialog.save_and_accept()
        self.assertEqual(config.translate_area, "window")
        self.assertEqual(get_translate_area(), self.desktop.places[GAME])


class TestFollowing(FollowCase):
    """What is on the pretend screen is what the window shows. It is W x H large."""

    def setUp(self):
        super().setUp()
        self.desktop = OpenWindows(self)
        self.patch(mock.patch.object(config, "translate_enabled", True))
        self.patch(mock.patch.object(config, "is_enabled", True))
        self.patch(mock.patch.object(config, "translate_window", ""))
        followed_window.choose(GAME)
        config.translate_area = "window"  # restored by FollowCase
        self.pictures, self.notices, self.hidden = [], [], 0
        self.worker.signals.notice.connect(self.notices.append)
        self.place(100, 50)

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def place(self, left, top, *in_front):
        self.desktop.places[GAME] = dict(left=left, top=top, width=W, height=H)
        self.windows = [OnScreen(20 + i, rect, "Other") for i, rect in enumerate(in_front)] + [
            OnScreen(GAME.id, (left, top - 30, left + W, top + H), GAME.title), OnScreen(1, (0, 0, 4000, 4000), "Behind")]

    def scan(self, image):
        self.pictures.append(np.asarray(image))
        return super().scan(image)

    def show(self, area, blocks):
        if blocks:
            super().show(area, blocks)
        else:
            self.shown, self.hidden = [], self.hidden + 1
            self.overlay.hide()

    def look(self, times=1, every=0.1):
        """As in TranslateWorker.run."""
        for _ in range(times):
            with mock.patch.object(worker_module.mss, "mss") as mss, mock.patch.object(worker_module.time, "perf_counter", lambda: self.now):
                self.grab = mss.return_value.__enter__.return_value.grab
                self.grab.return_value = self.screen.shot()
                area = get_translate_area()
                self.worker._tick(area) if area else self.worker._nothing_there()
            self.now += every

    def drawn(self):
        return {b.original: tuple(b.spot.rect) for b in self.shown}

    def test_the_translations_move_with_the_window_and_stay_the_same(self):
        self.start()
        drawn, reads = self.drawn(), self.reads
        for i in range(1, 12):
            self.place(100 + 25 * i, 50 + 10 * i)
            self.look(every=0.02)
            self.assertEqual(self.overlay.geometry().topLeft(), physical_to_logical(self.desktop.places[GAME]).topLeft())
            self.assertTrue(self.overlay.isVisible())
        self.look(10)
        self.assertEqual(self.hidden, 0)
        self.assertEqual(self.drawn(), drawn)
        self.assertEqual((self.reads, self.asked), (reads, []))  # not read or translated again

    def test_new_text_after_moving_is_translated_in_the_new_place(self):
        self.start()
        self.place(400, 90)
        self.look(3)
        self.screen.texts.append(("新しい敵が現れた", 200, 300))
        self.look(8)
        self.assertIn("新しい敵が現れた", self.texts())
        self.assertEqual(self.overlay.geometry().topLeft(), physical_to_logical(self.desktop.places[GAME]).topLeft())

    def test_after_resizing_it_is_read_again(self):
        self.start()
        self.desktop.places[GAME] = dict(left=100, top=50, width=W - 40, height=H)
        self.look()
        self.assertEqual(self.texts(), set())  # the text may be anywhere now
        self.place(100, 50)
        self.screen.texts = [(t, x + 60, y + 40) for t, x, y in self.screen.texts]
        self.look(8)
        self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})

    def test_minimized_everything_goes_at_once_and_comes_back(self):
        self.start()
        self.desktop.places[GAME] = None
        self.look()
        self.assertEqual((self.texts(), followed_window.state), (set(), MINIMIZED))
        reads = self.reads
        self.look(5)
        self.assertEqual((self.reads, self.hidden, self.notices), (reads, 1, []))
        self.place(100, 50)
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})

    def test_closed_says_so_once_and_goes_on_when_it_is_open_again(self):
        self.start()
        del self.desktop.places[GAME]
        self.look(5)
        self.assertEqual((self.texts(), followed_window.state, len(self.notices)), (set(), CLOSED, 1))
        self.desktop.places[GAME._replace(id=77)] = dict(left=30, top=40, width=W, height=H)
        self.windows = [OnScreen(77, (30, 10, 30 + W, 40 + H), GAME.title)]
        self.look(6)
        self.assertEqual((self.texts(), followed_window.state), ({t for t, _, _ in self.screen.texts}, OPEN))

    def test_what_covers_it_is_neither_read_nor_drawn_over(self):
        self.start()
        self.screen.texts.append(("秘密のメモ", 420, 420))  # in a window in front of it
        note = 100 + 410, 50 + 410, 100 + 420 + 6 * SIZE, 50 + 420 + 2 * SIZE
        self.place(100, 50, note)
        self.look(10)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})
        self.assertNotIn("秘密のメモ", self.asked)
        inside = self.pictures[-1][420:420 + SIZE, 420:420 + SIZE]
        self.assertTrue((inside == 128).all(), "the OCR got to see another window")

    def test_a_window_over_a_text_hides_only_that_one(self):
        self.start()
        self.screen.front = [((90, 190, 500, 260), (90, 20, 20))]
        self.place(100, 50, (190, 240, 600, 310))
        self.look(6)
        self.assertEqual(self.texts(), {"設定を変更する"})
        self.screen.front = []
        self.place(100, 50)
        self.look(6)
        self.assertEqual(self.texts(), {"設定を変更する", "装備を強化する"})


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestARealWindow(unittest.TestCase):
    """A small window of another program for two seconds, on the real desktop. It takes no focus."""

    def setUp(self):
        self.title = f"追跡テスト {os.getpid()}"
        self.program = subprocess.Popen(
            [sys.executable, "-W", "ignore", "-X", "utf8", "-c",
             "import os, sys\nos.environ['QT_QPA_PLATFORM'] = 'windows'\n"
             "from PyQt6.QtCore import Qt, QTimer\nfrom PyQt6.QtWidgets import QApplication, QWidget\n"
             "import threading\napp = QApplication([])\nw = QWidget()\n"
             "w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)\n"
             f"w.setWindowTitle({self.title!r})\n"
             "s = app.primaryScreen().availableGeometry()\nw.setGeometry(s.left() + 60, s.top() + 90, 300, 150)\nw.show()\n"
             "orders = []\nthreading.Thread(target=lambda: [orders.append(line) for line in sys.stdin], daemon=True).start()\n"
             "def work():\n"
             "    while orders:\n"
             "        eval(orders.pop(0))\n"
             "        app.processEvents()\n"
             "        r = w.devicePixelRatioF()\n"
             "        print(round(w.width() * r), round(w.height() * r), flush=True)\n"
             "t = QTimer()\nt.timeout.connect(work)\nt.start(10)\napp.exec()\n"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(self.program.wait)
        self.addCleanup(self.program.kill)
        patcher = mock.patch.object(config, "translate_window", "")
        patcher.start()
        self.addCleanup(patcher.stop)

    def order(self, code):
        self.program.stdin.write(code + "\n")
        self.program.stdin.flush()
        size = tuple(int(n) for n in self.program.stdout.readline().split())
        time.sleep(0.3)  # Windows shows it first
        return size

    def test_moving_resizing_minimizing_and_closing(self):
        size = self.order("None")
        window = next((w for w in module.windows() if w.title == self.title), None)
        self.assertIsNotNone(window, "it isn't in the list")
        self.assertTrue(window.program.lower().endswith(".exe"))
        follow = FollowedWindow()
        follow.choose(window)
        first = follow.area()
        self.assertEqual((first["width"], first["height"]), size)
        self.order("w.move(w.x() + 100, w.y() + 40)")
        moved = follow.area()
        self.assertGreater(moved["left"], first["left"] + 90)
        self.assertGreater(moved["top"], first["top"] + 30)
        self.assertEqual((moved["width"], moved["height"]), size)
        size = self.order("w.resize(360, 200)")
        self.assertEqual(tuple(follow.area()[k] for k in ("width", "height")), size)
        self.order("w.showMinimized()")
        self.assertIsNone(follow.area())
        self.assertEqual(follow.state, MINIMIZED)
        self.assertIn(self.title, [w.title for w in module.windows()])  # it can still be chosen
        self.order("w.showNormal()")
        self.assertEqual(tuple(follow.area()[k] for k in ("width", "height")), size)
        self.program.kill()
        self.program.wait()
        time.sleep(0.2)
        self.assertIsNone(follow.area())
        self.assertEqual(follow.state, CLOSED)


if __name__ == "__main__":
    unittest.main()
