"""Takes pictures of Moji's own windows for the "Look" score: the bar, Settings, the guide and the icon, in every theme and at 100%,
125% and 150% scaling. The windows are real but are never shown on the screen. It also looks for text that is cut off
and for colors that are hard to read.

    venv/Scripts/python -m tests.goals.pictures              writes dist/goals/look and look.json"""
import tests  # first: a temporary settings folder, and hands off the mouse

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

OUTPUT = Path(__file__).parents[2] / "dist" / "goals"
SCALES = (1, 1.25, 1.5)


def luminance(color):
    parts = [c / 255 for c in color]
    parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(a, b):
    a, b = (luminance(tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))) for c in (a, b))
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def cut_off(window):
    """Texts in this window that don't fit into their place."""
    from PyQt6.QtGui import QFontMetrics
    from PyQt6.QtWidgets import QCheckBox, QComboBox, QLabel, QPushButton, QRadioButton
    found = []
    for w in window.findChildren((QLabel, QPushButton, QCheckBox, QRadioButton, QComboBox)):
        if not w.isVisibleTo(window):
            continue
        if isinstance(w, QLabel):
            if not w.text() or w.pixmap() and not w.pixmap().isNull():
                continue
            fits = w.heightForWidth(w.width()) <= w.height() + 1 if w.wordWrap() else w.sizeHint().width() <= w.width() + 1
            text = w.text()
        elif isinstance(w, QComboBox):
            text = w.currentText()
            fits = QFontMetrics(w.font()).horizontalAdvance(text) <= w.width() - 24
        else:
            text = w.text()
            fits = QFontMetrics(w.font()).horizontalAdvance(text) <= w.width()
        if not fits:
            found.append(text[:60])
    return found


def take(scale):
    """Runs in a program of its own, because Qt reads the scaling only once."""
    from PyQt6.QtCore import QSize, Qt
    from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
    from PyQt6.QtWidgets import QApplication, QScrollArea, QWidget

    from meikipop.config.config import config
    from meikipop.gui import control_bar, guide, settings_dialog
    from meikipop.gui.translate_overlay import TranslateController
    from meikipop.gui.tray import TrayIcon
    from meikipop.gui.ui_theme import APP_THEMES
    from meikipop.screenshot.screenmanager import ScreenManager
    from meikipop.translate.engines import Offline
    from meikipop.translate.worker import TranslateWorker
    from meikipop.utils.paths import paths
    app = QApplication([])
    app.setStyle("Fusion")
    show = QWidget.setVisible
    folder, found = OUTPUT / "look", []
    config.save = lambda: None

    def unseen(widget, visible=True):
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        show(widget, visible)

    def sheet(pictures, columns, name, back):
        """Several pictures on one page. Text above each of them says what it is."""
        ratio = pictures[0][1].devicePixelRatio()
        sizes = [p.deviceIndependentSize() for _, p in pictures]
        w, h = max(s.width() for s in sizes) + 24, max(s.height() for s in sizes) + 40
        page = QPixmap(round(w * columns * ratio), round(h * -(-len(pictures) // columns) * ratio))
        page.setDevicePixelRatio(ratio)
        page.fill(QColor(back))
        painter = QPainter(page)
        for i, (text, picture) in enumerate(pictures):
            x, y = round(i % columns * w) + 12, round(i // columns * h)
            painter.setPen(QColor("#777777"))
            painter.drawText(x, y + 18, text)
            painter.drawPixmap(x, y + 28, picture)
        painter.end()
        page.save(str(folder / f"{name}-{round(scale * 100)}.png"))

    with mock.patch.dict(sys.modules, {"keyboard": mock.Mock()}), mock.patch.object(TrayIcon, "prevent_ghost_icon_on_win"), \
            mock.patch.object(TrayIcon, "show"), mock.patch.object(control_bar._TopWindow, "show", unseen):
        worker = mock.Mock(effective_engine=TranslateWorker.effective_engine)
        controller = TranslateController(worker, mock.Mock())
        screens = ScreenManager(SimpleNamespace(), SimpleNamespace())
        tray = TrayIcon(screens, mock.Mock(available_providers={}), mock.Mock(), mock.Mock(), mock.Mock(), controller)
        control = control_bar.ControlBar(controller, screens, tray)
        bars = []
        for theme in APP_THEMES:
            config.app_theme = theme
            for state in ("Lookup", "Translate", "Paused", "hidden"):
                config.translate_enabled, config.is_enabled = state == "Translate", state != "Paused"
                config.control_bar_hidden = state == "hidden"
                control.refresh()
                app.processEvents()
                window = control.tab if state == "hidden" else control.bar
                bars.append((f"{theme}: {state}", window.grab()))
                found += [f"bar, {theme}, {scale:.0%}: {t}" for t in cut_off(window)]
        sheet(bars, 2, "bar", "#8a94a6")
        config.is_enabled, config.control_bar_hidden, config.translate_enabled = True, False, False
        config.translate_engine = Offline.NAME
        for theme in APP_THEMES:
            config.app_theme = theme
            from meikipop.ocr.ocr import DEFAULT_PROVIDER, FALLBACK_PROVIDER
            ocr = mock.MagicMock(available_providers={DEFAULT_PROVIDER: None, FALLBACK_PROVIDER: None})
            dialog = settings_dialog.SettingsDialog(ocr, mock.MagicMock(), mock.MagicMock(), mock.MagicMock(), mock.MagicMock())
            dialog.quality_picker.timer.stop()
            dialog.resize(920, 680)
            unseen(dialog)
            pages = []
            for i in range(dialog.tabs.stack.count()):
                dialog.tabs.setCurrentIndex(i)
                app.processEvents()
                name = dialog.tabs.sidebar.item(i).text()
                pages.append((f"{theme}: {name}", dialog.grab()))
                area = dialog.tabs.stack.widget(i).findChild(QScrollArea)
                bar = area.verticalScrollBar()
                if bar.maximum() > 0:  # the rest of a long page
                    bar.setValue(bar.maximum())
                    app.processEvents()
                    pages.append((f"{theme}: {name}, the end", dialog.grab()))
                found += [f"Settings > {name}, {theme}, {scale:.0%}: {t}" for t in cut_off(dialog.tabs.stack.widget(i))]
            sheet(pages, 4, f"settings-{theme.lower().replace(' ', '-')}", "#d0d0d0")
            dialog.hide()
        for theme in APP_THEMES:
            config.app_theme = theme
            first, pages = guide.Guide(controller), []
            unseen(first)
            for i in range(first.stack.count()):
                first.stack.setCurrentIndex(i)
                app.processEvents()
                pages.append((f"{theme}: guide, step {i + 1}", first.grab()))
                found += [f"guide, step {i + 1}, {theme}, {scale:.0%}: {t}" for t in cut_off(first)]
            sheet(pages, 3, f"guide-{theme.lower().replace(' ', '-')}", "#d0d0d0")
            first.hide()
    if scale == 1:  # the icon in the taskbar corner
        page = QPixmap(1180, 340)
        page.fill(QColor("#f3f3f3"))
        painter = QPainter(page)
        painter.fillRect(590, 0, 590, 340, QColor("#1f1f1f"))
        for left in (0, 590):
            for n, file in enumerate(("icon.ico", "icon.inactive.ico")):
                icon, x = QIcon(paths.get_resource_path(file)), left + 20 + n * 290
                for size, y in ((16, 10), (32, 36), (256, 78)):
                    painter.drawPixmap(x, y, icon.pixmap(QSize(size, size)))
        painter.end()
        page.save(str(folder / "icon-on-light-and-dark.png"))
    (folder / f"cut-off-{round(scale * 100)}.json").write_text(json.dumps(sorted(set(found)), ensure_ascii=False), encoding="utf-8")
    sys.stdout.flush()
    os._exit(0)


def main():
    folder = OUTPUT / "look"
    folder.mkdir(parents=True, exist_ok=True)
    for old in (*folder.glob("*.png"), *folder.glob("cut-off-*.json"), OUTPUT / "look.json"):
        old.unlink(missing_ok=True)
    runs = [subprocess.Popen([sys.executable, "-W", "ignore", "-X", "utf8", "-m", "tests.goals.pictures", str(s)],
                             cwd=Path(__file__).parents[2], env={**os.environ, "QT_SCALE_FACTOR": str(s), "QT_QPA_PLATFORM": "windows"})
            for s in SCALES]
    failed = [f"{s:.0%}" for s, r in zip(SCALES, runs) if r.wait(120)]
    from meikipop.gui.ui_theme import APP_THEMES
    hard = [f"{name}: {a} on {b} has a contrast of {contrast(t[a], t[b]):.1f}" for name, t in APP_THEMES.items()
            for a, b in (("text", "bg"), ("text", "surface"), ("text", "field"), ("muted", "bg"), ("muted", "surface"), ("on_accent", "accent"))
            if contrast(t[a], t[b]) < 4.5]
    cut = [t for f in folder.glob("cut-off-*.json") for t in json.loads(f.read_text(encoding="utf-8"))]
    result = dict(failed=failed, cut_off=cut, hard_to_read=hard, pictures=len(list(folder.glob("*.png"))))
    (OUTPUT / "look.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1:
        os.environ["QT_QPA_PLATFORM"] = "windows"  # with the fonts of this PC
        take(float(sys.argv[1]))
    main()
