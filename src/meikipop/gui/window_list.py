# meikipop/gui/window_list.py
"""The menu to choose the one window that Moji should read."""
import os

from PyQt6.QtCore import QFileInfo
from PyQt6.QtWidgets import QFileIconProvider

from meikipop.utils import followed_window as windows
from meikipop.utils.followed_window import followed_window

LONGEST = 60  # letters of a title
MOST = 20     # windows


def name_of(window) -> str:
    title = " ".join(window.title.split())
    title = title if len(title) <= LONGEST else title[:LONGEST - 1].rstrip() + "…"
    return title.replace("&", "&&")  # a single one would underline the next letter


def fill(menu, choose):
    """An entry for each open window, with the picture of its program. `choose` gets the window that was clicked."""
    found = windows.windows()[:MOST]
    if not found:
        menu.addAction("No window is open").setEnabled(False)
    icons = QFileIconProvider()
    for window in found:
        action = menu.addAction(name_of(window))
        if window.program and os.path.exists(window.program):
            action.setIcon(icons.icon(QFileInfo(window.program)))
        action.setCheckable(True)
        action.setChecked(window.id == followed_window.id)
        action.triggered.connect(lambda _, window=window: choose(window))
