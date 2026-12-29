# meikipop/gui/presets.py
"""Ready-made settings for a game, subtitles, manga and reading. One click sets everything that suits that use."""
import logging
import sys
from typing import NamedTuple

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from meikipop.config.config import Config, config
from meikipop.gui import dialogs
from meikipop.gui.translate_overlay import screen_number_at
from meikipop.gui.ui_theme import resolve_theme
from meikipop.translate.offline import MODELS, offline_translator
from meikipop.utils.followed_window import followed_window

logger = logging.getLogger(__name__)


class Preset(NamedTuple):
    what: str        # shown below its name
    area: str        # "screen", "region", "game" for the window of the game, or "" if it doesn't translate
    settings: dict   # the same ones for every preset. Everything else, such as languages, always stays
    model: str = ""  # of the offline translator, see _choose_model


def _settings(style, interval, popup, hover=False):
    return dict(translate_display="inplace", translate_hide_when_empty=True, translate_style=style, translate_interval_seconds=interval,
                popup_position_mode=popup, auto_scan_mode=hover, auto_scan_mode_lookups_without_hotkey=True)


PRESETS = {
    # A game needs its power itself, and a dictionary popup that comes up while playing would be in the way
    "Game": Preset("Translates the window of your game. Uses Lightweight, so the game keeps the graphics card.", "game",
                   _settings("blend", 0.5, "visual_novel_mode"), "lightweight"),
    "Subtitles": Preset("Translates a box that you draw, as fast as possible.", "region", _settings("blend", 0.2, "visual_novel_mode"), "balanced"),
    # A solid box can be read on any drawing. Pages stand still, and the text is vertical, so the popup goes beside it
    "Manga": Preset("Translates pages, in boxes that are easy to read.", "screen", _settings("solid", 1.0, "flip_horizontally"), "balanced"),
    "Reading": Preset("Point at a Japanese word to see its meaning.", "", _settings("blend", 0.7, "flip_vertically", True), "balanced"),
}
# What the question about own changes calls them, as in Settings
NAMES = {
    "translate_display": ("Show Translations", {"inplace": "On Top of the Text", "box": "In a Box Below"}),
    "translate_style": ("Translation Style", {"blend": "Blend In", "solid": "Solid Box"}),
    "translate_hide_when_empty": ("Hide When Text Is Gone", {}),
    "translate_interval_seconds": ("Look for New Text Every", {}),
    "popup_position_mode": ("Popup Position", {"visual_novel_mode": "Above or Below the Text", "flip_vertically": "Below Cursor",
                                               "flip_horizontally": "Beside Cursor", "flip_both": "Diagonal to Cursor"}),
    "auto_scan_mode": ("Keep Reading the Screen", {}),
    "auto_scan_mode_lookups_without_hotkey": ("Show Popup Without a Key", {}),
}


def _choose_model(preset) -> str:
    """Which model the offline translator should use, or "" if nothing changes. A game gets the fastest one, because a slow
    translation next to a game is worse than one with a small mistake. Everything else goes back to Balanced, if it is on this PC."""
    now = offline_translator.level()
    if preset.model == "lightweight":
        return "lightweight" if now != "lightweight" else ""
    return "balanced" if preset.model and now == "lightweight" and offline_translator.installed("balanced") else ""


def current():
    """The chosen preset, or None once something of it was changed."""
    preset = PRESETS.get(config.preset)
    return config.preset if preset and all(getattr(config, k) == v for k, v in preset.settings.items()) else None


def own_changes(name) -> list:
    """What the user changed since the last preset (or since the start) and `name` would replace, in plain words."""
    defaults = {k: v for group in Config._SCHEMA.values() for k, v in group.items()}
    last = PRESETS[config.preset].settings if config.preset in PRESETS else {}

    def words(value, known):
        return known.get(value, {True: "on", False: "off"}.get(value, str(value)) if isinstance(value, bool) else str(value))
    return [f"•  {NAMES[k][0]}: {words(getattr(config, k), NAMES[k][1])} → {words(new, NAMES[k][1])}"
            for k, new in PRESETS[name].settings.items() if getattr(config, k) not in (new, last.get(k, defaults[k]))] + \
        [f"•  Translation Model: {MODELS[config.offline_quality].title} → {MODELS[model].title}"
         for model in [_choose_model(PRESETS[name])] if model and config.offline_quality == "best"]


def use(name, controller, parent=None) -> bool:
    """Sets everything and starts. False if the user said no, or drew no box: then nothing was changed."""
    preset = PRESETS[name]
    lost = own_changes(name)
    if lost and not dialogs.ask(f"Use the {name} preset?", "It replaces these settings that you changed yourself:\n\n" + "\n".join(lost),
                                f"Use {name}", "Keep Mine", parent):
        return False
    if preset.area == "region" and not config.translate_region and not controller.select_region():
        return False
    for key, value in preset.settings.items():
        setattr(config, key, value)
    model = _choose_model(preset)
    if model:
        config.offline_quality = model
        if config.offline_download == "yes" and not offline_translator.installed(model):
            config.offline_download = "ask"  # that yes was about another download
    if preset.area == "game" and sys.platform == "win32":
        followed_window.choose_game()
        config.translate_area = "window"
    elif preset.area:
        config.translate_area = "region" if preset.area == "region" else str(screen_number_at(QCursor.pos()))
    config.preset, config.translate_enabled = name, bool(preset.area)
    config.save()
    logger.info(f"Preset: {name}")
    controller.settings_replaced()
    return True


def _draw(painter, name, color):
    """Its picture, 28 x 24."""
    pen = QPen(QColor(color), 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    path = QPainterPath()

    def lines(*points):
        for x0, y0, x1, y1 in points:
            path.moveTo(x0, y0)
            path.lineTo(x1, y1)
    if name == "Game":
        path.addRoundedRect(QRectF(2, 5, 24, 14), 7, 7)
        lines((6.5, 12, 11.5, 12), (9, 9.5, 9, 14.5))
        path.addEllipse(QPointF(18, 13.8), 0.9, 0.9)
        path.addEllipse(QPointF(21, 10.4), 0.9, 0.9)
    elif name == "Subtitles":
        path.addRoundedRect(QRectF(2, 3, 24, 18), 3, 3)
        lines((7, 13.2, 21, 13.2), (10, 17, 18, 17))
    elif name == "Manga":
        path.addRoundedRect(QRectF(4, 2, 20, 20), 2, 2)
        lines((4, 14.5, 24, 14.5), (12.5, 14.5, 10.5, 22))
        path.addEllipse(QRectF(8.5, 5, 11, 6.5))
    else:
        path.addEllipse(QPointF(12.5, 10.5), 7.6, 7.6)
        lines((18.2, 16.2, 23.5, 21.5), (9.5, 9, 15.5, 9), (9.5, 12.2, 13.5, 12.2))
    painter.drawPath(path)


class _Picture(QWidget):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.setFixedSize(QSize(28, 24))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = resolve_theme(self.window().property("theme") or config.app_theme)
        _draw(painter, self.name, theme["accent" if self.parentWidget().isChecked() else "muted"])
        painter.end()


class PresetPicker(QWidget):
    """The four presets next to each other. It only says which one was clicked."""
    picked = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.group, self.buttons = QButtonGroup(self), {}
        for name, preset in PRESETS.items():
            button = self.buttons[name] = QPushButton()
            button.setObjectName("preset")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setAccessibleName(name)
            button.setAccessibleDescription(preset.what)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            button.setMinimumSize(140, 132)
            inside = QVBoxLayout(button)
            inside.setContentsMargins(12, 12, 12, 10)
            inside.setSpacing(5)
            title, what = QLabel(name), QLabel(preset.what)
            title.setObjectName("presetName")
            what.setObjectName("muted")
            what.setWordWrap(True)
            for widget in (_Picture(name), title, what):
                widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                inside.addWidget(widget)
            inside.addStretch()
            button.clicked.connect(lambda _, name=name: self.picked.emit(name))
            self.group.addButton(button)
            row.addWidget(button, 1)
        self.show_chosen(current())

    def show_chosen(self, name):
        self.group.setExclusive(False)  # otherwise one of them always stays chosen
        for other, button in self.buttons.items():
            button.setChecked(other == name)
        self.group.setExclusive(True)

    def chosen(self):
        return next((name for name, button in self.buttons.items() if button.isChecked()), None)
