"""Goal "icon": 文 inside four corner brackets, everywhere, clear at 16 pixels, and with a paused version."""
import tests  # first: a temporary settings folder, and hands off the mouse

import colorsys
import os
import re
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QSystemTrayIcon

from meikipop.gui import dialogs, guide
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.scripts import draw_icons
from meikipop.utils.paths import paths
from tests.goals.features.fresh import ROOT, FreshMoji

FILES = {"working": "icon.ico", "paused": "icon.inactive.ico"}
TASKBARS = {"light": (243, 243, 243), "dark": (31, 31, 31)}
FONT = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "YuGothB.ttc")


def picture(state, size):
    icon = Image.open(paths.get_resource_path(FILES[state]))
    icon.size = (size, size)  # the one that was made for this size
    return np.asarray(icon.convert("RGBA")).astype(float)


def on(pixels, color):
    alpha = pixels[..., 3:] / 255
    return pixels[..., :3] * alpha + np.array(color) * (1 - alpha)


def light(color):
    c = np.asarray(color, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c @ (0.2126, 0.7152, 0.0722)


def contrast(a, b):
    a, b = light(a), light(b)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def of_qt(image):
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    data = image.constBits().asarray(image.sizeInBytes())
    return np.array(data, np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(float)


class TestDesign(unittest.TestCase):
    def test_every_size_that_windows_uses_has_its_own_drawing(self):
        for file in FILES.values():
            sizes = Image.open(paths.get_resource_path(file)).info["sizes"]
            self.assertLessEqual({(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 256)}, sizes)

    def lines(self, size=256):
        """What is white in it, as shares from 0 to 1."""
        return (picture("working", size)[..., :3].min(axis=2) > 200) & (picture("working", size)[..., 3] > 200)

    def test_four_corner_brackets(self):
        white, n = self.lines(), 256
        ys, xs = np.nonzero(white)
        self.assertTrue(abs(xs.min() - (n - 1 - xs.max())) <= 1 and abs(ys.min() - (n - 1 - ys.max())) <= 1)  # in the middle
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        arm, thick = round(n * 0.15), round(n * 0.04)
        for flip_x in (False, True):
            for flip_y in (False, True):
                corner = white[y0:y1, x0:x1][::-1 if flip_y else 1, ::-1 if flip_x else 1]
                self.assertTrue(corner[:thick, :arm].all() and corner[:arm, :thick].all(), "no bracket")
                self.assertFalse(corner[thick * 2:round(thick * 2.6), thick * 2:round(thick * 2.6)].any(), "the inside of the bracket isn't free")
        middle = slice(int(n * 0.4), int(n * 0.6))
        for side in (white[y0:y0 + thick, middle], white[y1 - thick:y1, middle], white[middle, x0:x0 + thick], white[middle, x1 - thick:x1]):
            self.assertFalse(side.any(), "a closed frame instead of four corners")

    @unittest.skipUnless(os.path.exists(FONT), "needs a Japanese font")
    def test_the_character_is_文(self):
        ys, xs = np.nonzero(self.lines())
        inner = self.lines()[52:204, 52:204].copy()

        def shape(mask):
            ys, xs = np.nonzero(mask)
            cut = Image.fromarray((mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8)).resize((48, 48))
            return np.asarray(cut).astype(float) - np.asarray(cut).mean()

        def alike(a, b):
            return (a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum())

        def printed(char):
            page = Image.new("L", (300, 300))
            ImageDraw.Draw(page).text((40, 20), char, 255, ImageFont.truetype(FONT, 200))
            return shape(np.asarray(page) > 128)
        ours = shape(inner)
        scores = {c: alike(ours, printed(c)) for c in "文宙字訳本大人父交六又丈A木天夫夂夊亠"}
        self.assertEqual(max(scores, key=scores.get), "文", scores)
        self.assertGreater(scores["文"], 0.45)

    def test_clear_at_16_pixels_on_light_and_dark(self):
        for state in FILES:
            pixels = picture(state, 16)
            sign = pixels[8, 2, :3]  # the tile, between two brackets
            for name, taskbar in TASKBARS.items():
                with self.subTest(state=state, taskbar=name):
                    shown = on(pixels, taskbar)
                    whitest = np.sort(shown.reshape(-1, 3).min(axis=1))[-24:]  # the straight lines aren't washed out
                    self.assertGreater(whitest.min(), 235)
                    self.assertGreater(contrast((255, 255, 255), sign), 4.5)
                    self.assertGreater(max(contrast(sign, taskbar), contrast((255, 255, 255), taskbar)), 3)
                    self.assertGreater(contrast(sign, taskbar), 2.5)

    def test_paused_looks_different_at_a_glance(self):
        for size in (16, 24, 32, 256):
            a, b = picture("working", size), picture("paused", size)
            seen = a[..., 3] > 128
            self.assertGreater(np.abs(a - b)[seen][:, :3].max(axis=1).mean(), 40)
            r, g, blue = b[size // 2, max(1, round(size * 0.06)), :3] / 255
            self.assertLess(colorsys.rgb_to_hsv(r, g, blue)[1], 0.12)  # gray

    def test_not_like_google_translate(self):
        """Google's is blue and white with a G next to the character."""
        pixels = picture("working", 256)
        body = pixels[(pixels[..., 3] > 200) & (pixels[..., :3].min(axis=1 + 1) < 150)][:, :3] / 255
        hues = np.array([colorsys.rgb_to_hsv(*p)[0] * 360 for p in body[::97]])
        self.assertFalse(((hues > 170) & (hues < 280)).any(), "blue")
        self.assertGreater(((hues < 25) | (hues > 335)).mean(), 0.95)

    def test_the_files_are_what_the_script_draws(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            draw_icons.main(folder)
            for file in FILES.values():
                new, old = Image.open(os.path.join(folder, file)), Image.open(paths.get_resource_path(file))
                self.assertEqual(new.info["sizes"], old.info["sizes"])
                self.assertLess(np.abs(np.asarray(new.convert("RGBA")).astype(int) - np.asarray(old.convert("RGBA"))).max(), 3)


class TestEverywhere(FreshMoji):
    def same(self, icon, state="working", size=32):
        shown = of_qt(icon.pixmap(QSize(size, size)).toImage())
        self.assertEqual(shown.shape, (size, size, 4))
        self.assertLess(np.abs(on(shown, (0, 0, 0)) - on(picture(state, size), (0, 0, 0))).mean(), 3)

    def test_the_taskbar_corner_also_when_paused(self):
        self.same(QSystemTrayIcon.icon(self.tray), size=16)
        self.tray.toggle_enabled_state()
        self.same(QSystemTrayIcon.icon(self.tray), "paused", 16)
        self.tray.toggle_enabled_state()
        self.same(QSystemTrayIcon.icon(self.tray), size=16)

    def test_the_bar(self):
        shown = of_qt(self.control.bar.logo.pixmap().toImage())
        self.assertLess(np.abs(on(shown, (0, 0, 0)) - on(picture("working", 16), (0, 0, 0))).mean(), 3)

    def test_every_window(self):
        settings = SettingsDialog(mock.MagicMock(available_providers={}), mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), self.tray,
                                  translate_controller=self.controller)
        first = guide.Guide(self.controller)
        for window in (settings, first, dialogs.build("a", "b", "c")):
            self.addCleanup(window.deleteLater)
            self.same(window.windowIcon())

    def test_the_program_file(self):
        spec = (ROOT / "meikipop.win.x64.spec").read_text(encoding="utf-8")
        self.assertRegex(spec, r"icon='src\\\\meikipop\\\\resources\\\\icon\.ico'")
        for path in (ROOT / "src").rglob("*.py"):  # no other picture, and no path that only works in one folder
            self.assertIsNone(re.search(r"QIcon\([\"']", path.read_text(encoding="utf-8")), path)


if __name__ == "__main__":
    unittest.main()
