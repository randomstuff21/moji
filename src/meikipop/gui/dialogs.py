# meikipop/gui/dialogs.py
"""Small questions and messages in Moji's own style."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from meikipop.config.config import APP_NAME, config
from meikipop.gui.ui_theme import settings_stylesheet
from meikipop.utils.paths import paths


def build(title: str, text: str, yes: str, no: str = "", parent=None, take_focus=True) -> QDialog:
    """`no` is the default button, so pressing Enter or Esc by accident never agrees to anything.

    Use take_focus=False for a message that appears on its own. The user may be typing somewhere else,
    and a space or Enter would close it before they could read it.
    """
    dialog = QDialog(parent)
    dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not take_focus)
    dialog.setWindowTitle(APP_NAME)
    dialog.setWindowIcon(QIcon(paths.get_resource_path("icon.ico")))
    dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)  # it may be asked while a game is in front
    dialog.setStyleSheet(settings_stylesheet(config.app_theme))
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 20, 24, 18)
    layout.setSpacing(12)
    heading = QLabel(title)
    heading.setStyleSheet("font-size: 17px; font-weight: 600;")
    heading.setWordWrap(True)
    body = QLabel(text)
    body.setTextFormat(Qt.TextFormat.PlainText)
    body.setWordWrap(True)
    body.setFixedWidth(440)
    layout.addWidget(heading)
    layout.addWidget(body)
    row = QHBoxLayout()
    row.addStretch()
    if no:
        no_button = QPushButton(no)
        no_button.setDefault(True)
        no_button.clicked.connect(dialog.reject)
        row.addWidget(no_button)
    yes_button = QPushButton(yes)
    yes_button.setObjectName("primary")
    yes_button.setAutoDefault(not no)
    yes_button.clicked.connect(dialog.accept)
    row.addWidget(yes_button)
    layout.addLayout(row)
    return dialog


def ask(title: str, text: str, yes: str, no: str, parent=None, take_focus=True) -> bool:
    return build(title, text, yes, no, parent, take_focus).exec() == QDialog.DialogCode.Accepted


def tell(title: str, text: str, parent=None, take_focus=True):
    build(title, text, "OK", parent=parent, take_focus=take_focus).exec()
