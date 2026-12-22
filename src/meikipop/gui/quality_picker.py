# meikipop/gui/quality_picker.py
"""Settings > Translate: choose and download a model for the offline translator."""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout, QWidget

from meikipop.translate.offline import MODELS, offline_translator, recommended
from meikipop.utils.downloads import readable_size

# What the level is for, and the details behind its (i) icon
TEXTS = {
    "lightweight": (
        "Quick and easy to run. Best for menus and demanding games. May be less accurate.",
        "Uses Gemma 4 E2B by Google.\n\n"
        "Good for menus, items and short lines. Long conversations and slang are more often wrong.\n\n"
        "Also the better choice for a PC without a gaming graphics card. It then runs on the processor and is slower."),
    "balanced": (
        "Good accuracy with moderate graphics card use. Best for most games and everyday use.",
        "Uses Gemma 4 E4B by Google.\n\n"
        "The most accurate level, also for visual novels, shows and reading. In our own test of 110 lines it made "
        "far fewer mistakes than Lightweight.\n\n"
        "Graphics cards with 10 GB or more have room for it next to a demanding game. With 8 GB it fits next to "
        "lighter games."),
    "original": (
        "The model you already have. It keeps working, but is the least accurate.",
        "Uses Hy-MT3 1.8B by Tencent, the only model in earlier versions of Moji.\n\n"
        "You can keep it, or download one of the others and then remove this one in Settings > Downloads."),
}


class LevelCard(QFrame):
    """One level. Clicking anywhere on the card selects it."""

    def __init__(self, level):
        super().__init__()
        self.setObjectName("levelCard")
        model, (description, details) = MODELS[level], TEXTS[level]
        self.radio = QRadioButton(model.title)
        self.radio.setAccessibleDescription(description)
        self.radio.toggled.connect(self._show_selected)
        info = QLabel("i")
        info.setObjectName("info")
        info.setFixedSize(16, 16)
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info.setToolTip(details)
        info.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.badge = QLabel("Recommended for this PC")
        self.badge.setObjectName("recommended")
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.radio)
        top.addWidget(info)
        top.addWidget(self.badge)
        top.addStretch()

        text = QLabel(description)
        text.setWordWrap(True)
        facts = QLabel(f"Download: {readable_size(model.size)}   •   Graphics memory: {model.memory}")
        facts.setObjectName("muted")
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.button = QPushButton("Download")
        self.button.setAutoDefault(False)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(text)
        layout.addWidget(facts)
        layout.addLayout(bottom)

    def _show_selected(self, selected):
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        self.radio.setChecked(True)


class QualityPicker(QWidget):
    download = pyqtSignal(str)  # the user agreed to download this level

    def __init__(self, translator=offline_translator):
        super().__init__()
        self.translator = translator
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Translation Quality:"))
        self.group = QButtonGroup(self)
        self.cards = {}
        best = recommended()
        for level in MODELS:
            card = self.cards[level] = LevelCard(level)
            card.badge.setVisible(level == best)
            card.button.clicked.connect(lambda _, picked=level: self._download(picked))
            self.group.addButton(card.radio)
            layout.addWidget(card)
        self.reset()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def reset(self):
        """Show what Moji uses now, for example after a model was removed."""
        self.saved = self.translator.level()
        self.cards[self.saved].radio.setChecked(True)
        self.refresh()

    def level(self) -> str:
        return next(level for level, card in self.cards.items() if card.radio.isChecked())

    def _download(self, level):
        self.cards[level].radio.setChecked(True)
        self.download.emit(level)
        self.saved = self.translator.level()
        self.refresh()

    def refresh(self):
        for level, card in self.cards.items():
            state, message = self.translator.state(level)
            card.status.setText(message)
            card.button.setText("Try Again" if state == "failed" else "Download")
            card.button.setVisible(state in ("missing", "failed"))
            card.button.setEnabled(not self.translator.is_busy())
        # Only for people who have it from an earlier version, or are still downloading it
        self.cards["original"].setVisible(
            self.translator.installed("original") or "original" in (self.saved, self.level()))
