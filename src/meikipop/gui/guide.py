# meikipop/gui/guide.py
"""The guide that opens by itself the first time Moji starts: what to use it for, the languages, and how it works.
Until its last step nothing is changed, so it can be skipped at any time. Settings can open it again."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from meikipop.config.config import APP_NAME, config
from meikipop.gui import presets
from meikipop.gui.ui_theme import settings_stylesheet
from meikipop.translate.engines import SOURCE_LANGUAGES, TARGET_LANGUAGES
from meikipop.utils.paths import paths

_open = None  # kept, or it would disappear


def current():
    return _open


def show_on_first_start(controller):
    """Only once, also if it is closed or skipped, and never for someone who used Moji before there was a guide."""
    if config.guide_seen:
        return None
    config.guide_seen = True
    config.save()
    return show(controller)


def show(controller):
    global _open
    if _open:
        _open.close()
    _open = Guide(controller)
    _open.show()
    return _open


def _hotkey(combo):
    return "+".join(part.strip().title() for part in combo.split("+"))


class Guide(QDialog):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setWindowIcon(QIcon(paths.get_resource_path("icon.ico")))
        self.setProperty("hideWhileDrawing", True)  # see RegionSelector.get_region
        self.setStyleSheet(settings_stylesheet(config.app_theme))
        self.setFixedWidth(720)

        self.presets = presets.PresetPicker()
        self.presets.show_chosen(presets.current() or "Game")
        self.source, self.target = QComboBox(), QComboBox()
        for box, languages, code in ((self.source, SOURCE_LANGUAGES, config.translate_source_lang),
                                     (self.target, TARGET_LANGUAGES, config.translate_target_lang)):
            box.addItems(languages)
            box.setCurrentText(next((name for name, c in languages.items() if c == code), box.itemText(0)))
        self.stack = QStackedWidget()
        self.stack.addWidget(self._page(f"What do you want to use {APP_NAME} for?",
                                        "It reads the text on your screen. You can change this later in Settings.",
                                        self.presets))
        self.stack.addWidget(self._page("Which languages?", f"{APP_NAME} understands Japanese, Chinese and Korean.", self._languages()))
        self.stack.addWidget(self._page("That's all you need to know", "", self._tips()))
        self.stack.currentChanged.connect(self._show_step)

        self.skip_button, self.back_button, self.next_button = QPushButton("Skip"), QPushButton("Back"), QPushButton("Next")
        self.next_button.setObjectName("primary")
        self.next_button.setDefault(True)
        self.next_button.setMinimumWidth(110)
        self.skip_button.clicked.connect(self.close)
        self.back_button.clicked.connect(lambda: self.stack.setCurrentIndex(self.stack.currentIndex() - 1))
        self.next_button.clicked.connect(self._go_on)
        self.step = QLabel()
        self.step.setObjectName("muted")
        row = QHBoxLayout()
        row.addWidget(self.skip_button)
        row.addStretch()
        row.addWidget(self.step)
        row.addStretch()
        row.addWidget(self.back_button)
        row.addWidget(self.next_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(18)
        layout.addWidget(self.stack, 1)
        layout.addLayout(row)
        self._show_step(0)

    @staticmethod
    def _page(title, text, content):
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        heading.setIndent(0)
        layout.addWidget(heading)
        if text:
            line = QLabel(text)
            line.setWordWrap(True)
            layout.addWidget(line)
        layout.addSpacing(6)
        layout.addWidget(content)
        layout.addStretch()
        return page

    def _languages(self):
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(12)
        grid.setHorizontalSpacing(16)
        grid.setColumnStretch(1, 1)
        for row, (text, box) in enumerate((("The text on my screen is in", self.source), ("Translate it into", self.target))):
            grid.addWidget(QLabel(text), row, 0)
            grid.addWidget(box, row, 1)
        return content

    def _tips(self):
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.tips = []
        for title, text in (
                ("The bar on your screen", "Switches everything on and off. Drag it anywhere."),
                (_hotkey(config.translate_toggle_hotkey), "Turns translating on or off, also inside a game."),
                *([(f"Hold {_hotkey(config.peek_key)}", "Shows the original text. Point at a Japanese word to see its meaning.")]
                  if config.peek_key else []),
                (f"Hold {_hotkey(config.hotkey)}", "When translating is off: point at a Japanese word to see its meaning.")):
            card = QFrame()
            card.setObjectName("levelCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 11, 14, 11)
            name, what = QLabel(title), QLabel(text)
            name.setStyleSheet("font-weight: 600;")
            name.setFixedWidth(170)
            what.setWordWrap(True)
            row.addWidget(name)
            row.addWidget(what, 1)
            layout.addWidget(card)
        self.ending = QLabel()
        self.ending.setObjectName("muted")
        self.ending.setWordWrap(True)
        layout.addWidget(self.ending)
        return content

    def _show_step(self, index):
        last = index == self.stack.count() - 1
        self.step.setText(f"Step {index + 1} of {self.stack.count()}")
        self.back_button.setVisible(index > 0)
        self.next_button.setText("Start" if last else "Next")
        self.ending.setText({"region": "Press Start and draw a box around the subtitles.",
                             "": "Press Start, then point at any Japanese word."}.get(
            presets.PRESETS[self.presets.chosen()].area, "Press Start, then open what you want to have translated."))
        self.next_button.setFocus()

    def _go_on(self):
        if self.stack.currentIndex() < self.stack.count() - 1:
            self.stack.setCurrentIndex(self.stack.currentIndex() + 1)
            return
        before = config.translate_source_lang, config.translate_target_lang
        config.translate_source_lang = SOURCE_LANGUAGES[self.source.currentText()]
        config.translate_target_lang = TARGET_LANGUAGES[self.target.currentText()]
        if presets.use(self.presets.chosen(), self.controller, self):  # also saves the languages
            self.close()
        else:  # no box was drawn: they can try again, or skip
            config.translate_source_lang, config.translate_target_lang = before

    def closeEvent(self, event):
        global _open
        if _open is self:
            _open = None
        super().closeEvent(event)
