"""Goal "icon": a black 文 painted in front of a purple moon, everywhere, clear at 16 pixels, and with a paused version."""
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

    def moon(self, size=256):
        """Where the purple moon can be seen."""
        pixels = picture("working", size)
        return (pixels[..., 2] > 130) & (pixels[..., 3] > 200)

    def ink(self, size=256):
        """The character: what is dark in front of the moon."""
        y, x = np.mgrid[:size, :size]
        ys, xs = np.nonzero(self.moon(size))
        middle_x, middle_y, r = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2, (xs.max() - xs.min()) / 2
        return ~self.moon(size) & (np.hypot(x - middle_x, y - middle_y) < r * 0.97)

    def test_a_purple_moon_on_a_black_tile(self):
        moon, pixels, n = self.moon(), picture("working", 256), 256
        ys, xs = np.nonzero(moon)
        wide, high = xs.max() - xs.min(), ys.max() - ys.min()
        self.assertLess(abs(wide - high), 8)  # round
        self.assertLess(abs(xs.min() + xs.max() - n), 8)  # in the middle
        self.assertTrue(0.6 < wide / n < 0.95)
        for spot in ((n // 2, 6), (n // 2, n - 7), (6, n // 2), (n - 7, n // 2)):
            self.assertGreater(pixels[spot][3], 250)
            self.assertLess(light(pixels[spot][:3]), 0.03)

    @unittest.skipUnless(os.path.exists(FONT), "needs a Japanese font")
    def test_the_character_is_文(self):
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
        ours = shape(self.ink())
        scores = {c: alike(ours, printed(c)) for c in "文宙字訳本大人父交六又丈A木天夫夂夊亠"}
        self.assertEqual(max(scores, key=scores.get), "文", scores)
        self.assertGreater(scores["文"], 0.45)

    def test_clear_at_16_pixels_on_light_and_dark(self):
        for state in FILES:
            pixels = picture(state, 16)
            for name, taskbar in TASKBARS.items():
                with self.subTest(state=state, taskbar=name):
                    shown = on(pixels, taskbar)
                    ink = shown[5, 4:12]  # the long line of the character lies on whole pixels
                    self.assertLess(light(ink).max(), 0.02)
                    moon = np.concatenate([shown[3:7, 2], shown[3:7, 13], shown[14, 7:9]])  # beside the character
                    self.assertGreater(min(contrast(m, ink[0]) for m in moon), 4.5)
                    edge = ink[0] if name == "light" else moon[0]  # the tile on a light taskbar, the moon on a dark one
                    self.assertGreater(contrast(edge, taskbar), 4.5)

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
        self.assertFalse(((hues > 170) & (hues < 250)).any(), "blue")
        self.assertFalse((pixels[..., :3].min(axis=2) > 235).any(), "white")
        bright = np.array([colorsys.rgb_to_hsv(*p)[0] * 360 for p in pixels[self.moon()][::97, :3] / 255])
        self.assertGreater(((bright > 255) & (bright < 285)).mean(), 0.95)  # purple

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
