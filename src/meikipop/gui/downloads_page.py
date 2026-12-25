# meikipop/gui/downloads_page.py
"""Settings > Downloads: see what Moji downloaded, remove parts of it, or remove everything."""
import logging
import os
import subprocess
import sys

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QCheckBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from meikipop.config.config import config
from meikipop.gui import dialogs
from meikipop.ocr.ocr import DEFAULT_PROVIDER, FALLBACK_PROVIDER
from meikipop.translate.offline import offline_translator
from meikipop.translate.remembered import remembered_translations
from meikipop.utils.downloads import InUse, moji_files, readable_size

logger = logging.getLogger(__name__)

OCR_ENGINES = {"screen_ai": DEFAULT_PROVIDER, "meiki": FALLBACK_PROVIDER, "mida": "mida + VOCR6 (local)"}


class DownloadsPage(QWidget):
    removed = pyqtSignal()

    def __init__(self, ocr_processor, translate_controller=None, files=None):
        super().__init__()
        self.ocr_processor = ocr_processor
        self.translate_controller = translate_controller
        self.files = files or moji_files()
        self.checks = {}  # key -> (checkbox, Download)

        layout = QVBoxLayout(self)
        group = QGroupBox("Remove Downloaded Files")
        inner = QVBoxLayout(group)
        intro = QLabel("Frees disk space. Your settings and API keys are kept.")
        intro.setObjectName("muted")
        inner.addWidget(intro)
        self.rows = QVBoxLayout()
        inner.addLayout(self.rows)
        self.remove_button = QPushButton("Remove Selected...")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self.remove_selected)
        inner.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(group)

        saved = QGroupBox("Saved Translations")
        saved_inner = QVBoxLayout(saved)
        saved_text = QLabel("Moji keeps short translations, such as menus, so they appear at once the next time. They stay on this PC.")
        saved_text.setObjectName("muted")
        saved_text.setWordWrap(True)
        saved_inner.addWidget(saved_text)
        saved_row = QHBoxLayout()
        self.saved_count = QLabel()
        self.clear_button = QPushButton("Clear")
        self.clear_button.setAutoDefault(False)
        self.clear_button.clicked.connect(self.clear_saved)
        saved_row.addWidget(self.saved_count, 1)
        saved_row.addWidget(self.clear_button)
        saved_inner.addLayout(saved_row)
        layout.addWidget(saved)

        uninstall = QGroupBox("Uninstall Moji")
        uninstall_inner = QVBoxLayout(uninstall)
        text = QLabel("Removes every download, and also your settings and saved API keys. Use this before "
                      "deleting Moji from this PC.")
        text.setObjectName("muted")
        text.setWordWrap(True)
        uninstall_inner.addWidget(text)
        self.everything_button = QPushButton("Remove Everything...")
        self.everything_button.setAutoDefault(False)
        self.everything_button.clicked.connect(self.remove_everything)
        uninstall_inner.addWidget(self.everything_button, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(uninstall)
        layout.addStretch()
        self.refresh()

    def refresh(self):
        while self.rows.count():
            self.rows.takeAt(0).widget().deleteLater()
        self.checks = {}
        waiting = config.remove_at_next_start.split(",")
        for item in self.files.list():
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 4, 0, 4)
            check = QCheckBox()
            check.setObjectName("tick")
            check.toggled.connect(self._update_button)
            note = "Will be removed the next time Moji starts." if item.key in waiting else item.purpose
            label = QLabel(f"{item.name}<br><span style='font-size:11px;'>{note}</span>")
            label.setBuddy(check)
            row_layout.addWidget(check)
            row_layout.addWidget(label, 1)
            row_layout.addWidget(QLabel(readable_size(item.size)))
            self.rows.addWidget(row)
            self.checks[item.key] = (check, item)
        if not self.checks:
            self.rows.addWidget(QLabel("Nothing is downloaded right now."))
        self._update_button()
        count = remembered_translations.count()
        self.saved_count.setText(f"{count:,} saved" if count else "Nothing is saved yet.")
        self.clear_button.setEnabled(count > 0)

    def clear_saved(self):
        remembered_translations.clear()
        if self.translate_controller:
            self.translate_controller.worker.forget_translations()
        self.refresh()

    def _update_button(self):
        self.remove_button.setEnabled(any(check.isChecked() for check, _ in self.checks.values()))

    def _question(self, items):
        lines = ["This will be deleted from this PC:", ""]
        lines += [f"•  {item.name} ({readable_size(item.size)})" for item in items]
        lines += ["", "Your settings and API keys are kept."]
        for item in items:
            if item.key == "dictionary":
                if self.files.dictionary_may_be_users():
                    lines += ["", "⚠ Your dictionary may contain dictionaries you imported or built yourself. "
                                  "Moji can't download those again."]
                lines += ["", "Moji needs a dictionary, so it downloads the standard one the next time it starts."]
            elif OCR_ENGINES.get(item.key) == config.ocr_provider:
                lines += ["", f"{item.name} is your current Text Reader, so Moji may download it again the next time "
                              f"it starts. To prevent that, first choose another engine in Settings > General."]
            elif item.key.startswith("offline_"):
                lines += ["", f"Moji will ask before downloading \"{item.name}\" again."]
        return "\n".join(lines)

    def remove_selected(self):
        items = [item for check, item in self.checks.values() if check.isChecked()]
        if not items or not dialogs.ask("Remove these files?", self._question(items), "Remove", "Cancel", self):
            return
        in_use = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for item in items:
                if not self._remove(item.key):
                    in_use.append(item)
        finally:
            QApplication.restoreOverrideCursor()
        if in_use and dialogs.ask(
                "Some files are in use",
                "These can't be removed while Moji or another program is using them:\n\n"
                + "\n".join(f"•  {item.name}" for item in in_use)
                + "\n\nMoji can remove them the next time it starts, before it uses them.",
                "Remove at Next Start", "Keep Them", self):
            waiting = [key for key in config.remove_at_next_start.split(",") if key]
            config.remove_at_next_start = ",".join(dict.fromkeys(waiting + [item.key for item in in_use]))
        config.save()
        self.refresh()
        self.removed.emit()

    def _remove(self, key) -> bool:
        """Stop whatever uses these files, then delete them. False if they're still in use."""
        offline = key.startswith("offline_")
        if offline:
            last = sum(other.startswith("offline_") for other in (d.key for d in self.files.list())) <= 1
            if self.translate_controller and last:  # another model can take over
                self.translate_controller.stop_offline_translation()
            offline_translator.block()
        stopped_ocr = key in OCR_ENGINES and self.ocr_processor.release(OCR_ENGINES[key])
        removed = False
        try:
            self.files.remove(key)
            removed = True
            waiting = config.remove_at_next_start.split(",")
            config.remove_at_next_start = ",".join(k for k in waiting if k and k != key)
        except InUse as e:
            logger.warning(f"{self.files.name(key)} is in use: {e}")
        finally:
            if offline:
                offline_translator.unblock(removed)
            if stopped_ocr and removed:
                self.ocr_processor.signals.status.emit(
                    "Text recognition is off. Restart Moji or choose another Text Reader in Settings.", False)
            elif stopped_ocr:
                self.ocr_processor.start_loading()  # the files are still there, so keep working
        return removed

    def remove_everything(self):
        if not dialogs.ask(
                "Remove everything?",
                "Use this if you're uninstalling Moji. It deletes:\n\n"
                "•  everything Moji downloaded\n"
                "•  your dictionary, including dictionaries you imported\n"
                "•  your settings and saved API keys\n\n"
                "This can't be undone. Moji will close, and a message will tell you when it's done.",
                "Remove Everything", "Cancel", self):
            return
        command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "meikipop.main"]
        # The new copy must unpack its own files instead of using this one's, which are about to go away
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        try:
            subprocess.Popen(command + ["remove-everything", "--wait-for", str(os.getpid())], env=env)
        except OSError as e:
            logger.error(f"Could not start the removal: {e}")
            dialogs.tell("Nothing was removed", "Moji couldn't start the removal. Please try again.", self)
            return
        self.window().close()
        QTimer.singleShot(0, QApplication.quit)
