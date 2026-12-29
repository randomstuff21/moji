# meikipop/gui/settings_dialog.py
import logging
import os

from PyQt6.QtCore import QBuffer, QSize, QStandardPaths, Qt
from PyQt6.QtGui import QColor, QIcon, QFontDatabase
from PyQt6.QtWidgets import (QApplication, QFileDialog, QWidget, QDialog, QFormLayout, QComboBox,
                             QSpinBox, QCheckBox, QPushButton, QColorDialog, QVBoxLayout, QHBoxLayout,
                             QGroupBox, QDialogButtonBox, QLabel, QSlider, QDoubleSpinBox,
                             QTabWidget, QSizePolicy, QFontComboBox, QLineEdit, QListWidget,
                             QStackedWidget, QScrollArea, QFrame)

from meikipop.dictionary.lookup import Lookup
from meikipop.config.config import config, APP_NAME, APP_VERSION, BASED_ON, IS_WINDOWS
from meikipop.gui import dialogs, guide, presets
from meikipop.utils.followed_window import followed_window
from meikipop.utils import problem_report
from meikipop.utils.paths import paths
from meikipop.gui.downloads_page import DownloadsPage
from meikipop.gui.ui_theme import settings_stylesheet, THEME_CHOICES, display_name, resolve_theme
from meikipop.gui.info_icon import LabelIcon
from meikipop.gui.input import PEEK_KEYS, InputLoop
from meikipop.gui.popup import Popup
from meikipop.gui.quality_picker import QualityPicker
from meikipop.gui.symbols import symbol_icon
from meikipop.ocr.ocr import OcrProcessor, FALLBACK_PROVIDER
import mss
from meikipop.translate.engines import ENGINES, DeepL, GoogleCloud, GoogleFree, MicrosoftFree, Offline, LocalAI, SOURCE_LANGUAGES, TARGET_LANGUAGES
from meikipop.translate.offline import offline_translator

logger = logging.getLogger(__name__)

THEMES = {
    "Moji": {
        "color_background": "#16111F", "color_foreground": "#F2EEF9",
        "color_highlight_word": "#C9B0FF", "color_highlight_reading": "#A79DBB",
        "background_opacity": 250,
    },
    "Nazeka": {
        "color_background": "#2E2E2E", "color_foreground": "#F0F0F0",
        "color_highlight_word": "#88D8FF", "color_highlight_reading": "#90EE90",
        "background_opacity": 245,
    },
    "Celestial Indigo": {
        "color_background": "#281E50", "color_foreground": "#EAEFF5",
        "color_highlight_word": "#D4C58A", "color_highlight_reading": "#B5A2D4",
        "background_opacity": 245,
    },
    "Neutral Slate": {
        "color_background": "#5D5C5B", "color_foreground": "#EFEBE8",
        "color_highlight_word": "#A3B8A3", "color_highlight_reading": "#A3B8A3",
        "background_opacity": 245,
    },
    "Academic": {
        "color_background": "#FDFBF7", "color_foreground": "#212121",
        "color_highlight_word": "#8C2121", "color_highlight_reading": "#005A9C",
        "background_opacity": 245,
    },
    "Light": {
        "color_background": "#FFFFFF", "color_foreground": "#1F1F1F",
        "color_highlight_word": "#111111", "color_highlight_reading": "#5A5A5A",
        "background_opacity": 250,
    },
    "Dark": {
        "color_background": "#1E1F22", "color_foreground": "#E3E3E3",
        "color_highlight_word": "#FFFFFF", "color_highlight_reading": "#A8B3C7",
        "background_opacity": 250,
    },
    "OLED Black": {
        "color_background": "#000000", "color_foreground": "#DADADA",
        "color_highlight_word": "#FFFFFF", "color_highlight_reading": "#9AA0A6",
        "background_opacity": 255,
    },
    "High Contrast": {
        "color_background": "#000000", "color_foreground": "#FFFFFF",
        "color_highlight_word": "#FFFF00", "color_highlight_reading": "#00FFFF",
        "background_opacity": 255,
    },
    "Sepia": {
        "color_background": "#F4ECD8", "color_foreground": "#3B2F2F",
        "color_highlight_word": "#2B1D14", "color_highlight_reading": "#7A5C3E",
        "background_opacity": 250,
    },
    "Custom": {}
}

ROW_HEIGHT = 32
LAYOUTS = {"Large Word on Top (Recommended)": "yomitan", "Everything in a Few Lines": "classic"}
# What the themes are called on screen. Their real names are saved in people's settings, so those never change.
THEME_LABELS = {"Nazeka": "Soft Dark", "Celestial Indigo": "Dark Purple", "Neutral Slate": "Gray", "Academic": "Paper",
                "OLED Black": "Black", "Sepia": "Warm Paper", "Custom": "My Own Colors"}


# Clear, plain-English wording. Code keeps its original label names; these replace them on screen. Nobody should have to
# know what OCR, an overlay or an engine is.
LABELS = {
    # General
    "App Theme": "Look of Moji",
    "Show Control Bar": "Show the Bar",
    "Hotkey": "Key to Hold",
    "OCR Provider": "Text Reader",
    "Position Mode": "Popup Position",
    "Compact Mode": "Small Popup",
    # Advanced
    "Enable Auto Scan": "Keep Reading the Screen",
    "Only Scan on Mouse Move": "Only When the Mouse Moves",
    "Scan Interval (Cooldown)": "Pause Between Readings",
    "Show Popup without Hotkey": "Show Popup Without a Key",
    "Google Lens Compression": "Send Google Smaller Pictures",
    "Max Lookup Length": "Longest Word to Find",
    "Magpie Compatibility": "Right Place With Magpie",
    "Enable Local AI Engine": "Use My Own AI App",
    "Local AI Address": "Address of the App",
    "Local AI Model": "Name of the AI Model",
    # Popup content
    "Show All Glosses": "Show All Meanings",
    "Show Deconjugation": "Explain Word Endings",
    "Show Part of Speech": "Show Word Type",
    "Show Tags": "Show Usage Notes",
    "Show Frequency": "Show How Common It Is",
    "Show Kanji Entries": "Show Kanji Meanings",
    "Show Examples": "Show Example Words",
    "Show Components": "Show Kanji Parts",
    # Popup appearance
    "Preset": "Popup Colors",
    "Popup Layout": "Layout",
    "Font Family": "Font",
    "Font Size (Header)": "Size of the Word",
    "Font Size (Definitions)": "Size of the Meanings",
    "Foreground": "Text",
    "Highlight Word": "Word",
    "Highlight Reading": "Pronunciation",
    # Translate
    "Enable Translate Mode": "Translate Now",
    "Engine": "Translator",
    "From": "Translate From",
    "To": "Translate Into",
    "Translate Area": "Part of the Screen",
    "Show Translation": "Show Translations",
    "Hide When No Text": "Hide When Text Is Gone",
    "Font Size": "Text Size",
    "Check Every": "Look for New Text Every",
    "Toggle Hotkey": "Translate On or Off",
    "Select Region Hotkey": "Draw a New Region",
    "Switch Mode Shortcut": "Switch Lookup / Translate",
    "Control Bar Shortcut": "Hide or Show the Bar",
    "Always Show Current Mode": "Always Show What Is On",
}
GROUP_TITLES = {
    "Moji": "How Moji Looks",
    "Core Settings": "The Popup With the Meaning",
    "Auto Scan Mode": "Reading the Screen",
    "Lookup Engine": "Finding Words",
    "Vocab Entry Content": "What It Shows About Words",
    "Kanji Entry Content": "What It Shows About Kanji",
    "Colors": "Your Own Popup Colors",
    "Typography": "Letters in the Popup",
    "Translate Mode": "Translating",
    "Translation Box": "While Translating",
    "Shortcuts": "Keyboard Shortcuts",
    "Local AI Translation": "Your Own AI App",
}

# Help behind the (i) icon, only where a setting isn't self-explanatory. Keyed by the displayed label.
HELP = {
    "Text Reader": "What Moji uses to read the text on your screen.\n\n"
                   "• Chrome Screen AI (recommended): the most accurate, also for fancy game letters, and it reads Korean too. "
                   "Works on this PC. Downloads about 77 MB the first time.\n"
                   "• Meiki OCR: fast, and only for Japanese. Works on this PC.\n"
                   "• Google Lens: very accurate, but pictures of your screen are sent to Google.\n"
                   "• For experts: other programs that read text. You have to install and start them yourself.",
    "Look of Moji": "The colors of Moji's windows, the bar and the menu. System follows light or dark in Windows.",
    "Popup Colors": "The colors of the popup with the meaning of a word, and of translations in a Solid Box.",
    "Show the Bar": "The bar on your screen that switches between looking up and translating, sets the languages, and pauses Moji. "
                    "You can drag it anywhere.\n\n"
                    "When off, its small tab is gone too. You can still do all of this from the Moji icon in "
                    "the taskbar corner and in Settings.",
    "Bar Opacity": "How see-through the bar is while you don't use it. It is always fully visible under the mouse.",
    "Key to Hold": "Hold this key and point at a Japanese word to see its meaning.",
    "Popup Position": "Where the meaning of a word appears.\n\n"
                      "• Above or Below the Text: never covers the line you're reading. Recommended for games "
                      "and visual novels.\n"
                      "• Below, Beside or Diagonal to Cursor: goes along with the mouse.",
    "Small Popup": "Writes the meanings one after another, so the popup covers less. When off, each one gets its own line.",
    "Send Google Smaller Pictures": "Only for Google Lens. Sends smaller pictures. Faster with a slow internet connection, but a little less accurate.",
    "Longest Word to Find": "How many letters after the mouse Moji looks at to find a word. Higher finds longer expressions. "
                    "25 is enough for nearly everything.",
    "Right Place With Magpie": "Magpie is a program that makes small game windows larger. With this on, the popup also appears in the "
                               "right place there. If you don't use Magpie, it changes nothing.",
    "Keep Reading the Screen": "Reads the screen all the time, so a meaning appears instantly. This uses more of your PC's power.\n\n"
                               "When off, Moji only reads while you hold the key. Better for games.",
    "Only When the Mouse Moves": "Needs Keep Reading the Screen. Saves power by not reading while the mouse stands still. New text is "
                                 "then noticed when you move the mouse again.",
    "Pause Between Readings": "Needs Keep Reading the Screen. Shorter reacts faster, longer uses less power.",
    "Show Popup Without a Key": "Needs Keep Reading the Screen. Pointing at a word is enough, without holding a key.",
    "Show All Meanings": "Lists every meaning instead of only the main ones. Only for the layout Everything in a Few Lines.",
    "Explain Word Endings": "Explains the form of a word, such as 食べました: the polite past of 食べる.",
    "Show Word Type": "Shows whether it is a noun, a verb and so on.",
    "Show Usage Notes": "Shows notes such as slang, polite, or only used in writing.",
    "Show How Common It Is": "Shows how often a word is used. 1 is the most common word.",
    "Translator": "All of them are free.\n\n"
                  "• Google Translate: very good, but it stops working for a while after a lot of text. Only for a Region.\n"
                  "• Microsoft Translator: about as good, also for the full screen. Your text is sent to Microsoft.\n"
                  "• Offline: an AI that works on this PC. No limits, and nothing is sent online. "
                  "You choose its quality below. It has to be downloaded once, and Moji asks first.\n"
                  "• DeepL and Google Cloud: for people who have their own key (both are free up to a monthly amount).",
    "DeepL API Key": "A kind of password from DeepL. You get a free one at deepl.com/pro-api, and it ends in ':fx'. It stays on this PC.",
    "Google Cloud API Key": "A kind of password from Google Cloud, with the Cloud Translation API turned on. It stays on this PC.",
    "Use My Own AI App": "Adds “My Own AI App” to the list of translators. It uses an AI in another program on this PC "
                         "(Ollama or LM Studio). It is free, but you have to install that program and an AI model yourself, "
                         "and need a strong graphics card.",
    "Address of the App": "Where Moji finds the other program.\n"
                          "Ollama: http://localhost:11434/v1\nLM Studio: http://localhost:1234/v1",
    "Name of the AI Model": "The name of the model as the other program shows it, such as qwen2.5:7b. Qwen models are good "
                 "with Japanese, Chinese and Korean.",
    "Part of the Screen": "• Region: only a box that you draw. Best for subtitles and dialogue.\n"
                          "• Full Screen: everything on that screen.\n"
                          "• Window: only one window, also when you move it. Choose it with Window on the bar.",
    "Show Translations": "• On Top of the Text: every translation covers its own text.\n"
                         "• In a Box Below: the translation appears below the region, and you still see the original.",
    "Translation Style": "How translations on top of the text look.\n\n"
                         "• Blend In: the same color and size as the original, as if it had always been there.\n"
                         "• Solid Box: always the same box, in your Popup Colors. Easy to read on anything.",
    "Text Size": "For Solid Box and In a Box Below. Blend In uses the size of the original text.",
    "Show Original Text": "Shows the original text above the translation.\n\n"
                          "Only works with In a Box Below, which needs a Region. On Top of the Text covers the original instead.",
    "Look for New Text Every": "Shorter reacts faster, longer uses less of your PC's power. A small region around "
                               "subtitles is always checked as fast as possible.",
    "Hold to See the Original": "While you hold this key, the translations step aside and you see the original text. Point at a "
                                "Japanese word to see its meaning. Let go, and the translations are back.",
    "Switch Lookup / Translate": "From looking up words to translating a region, then to translating the full screen, and back again.",
    "Hide or Show the Bar": "Hides the bar on your screen, or brings it back. While it is hidden, a small "
                            "tab stays at the edge, and clicking that brings it back too.\n\n"
                            "Does nothing while Show the Bar is off.",
    "Always Show What Is On": "Moji shows in the top-right corner what it does now, for a moment after each change. This keeps it there. "
                            "It is never in screenshots or recordings.",
}


def pretty_hotkey(combo: str) -> str:
    """'ctrl+alt+t' -> 'Ctrl+Alt+T' (display only; settings are stored lowercase)."""
    return "+".join(part.strip().capitalize() for part in combo.split("+")) if combo else ""


class SidebarPages(QWidget):
    """Windows 11-style navigation: a list of pages on the left, the page on the right."""

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QWidget()
        side.setObjectName("page")
        side.setFixedWidth(200)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 18, 0, 0)
        side_layout.setSpacing(6)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(20, 0, 0, 8)
        brand_row.setSpacing(10)
        logo, brand = QLabel(), QLabel(APP_NAME)
        logo.setPixmap(QIcon(paths.get_resource_path("icon.ico")).pixmap(QSize(24, 24), self.devicePixelRatioF()))
        brand.setObjectName("brand")
        brand_row.addWidget(logo)
        brand_row.addWidget(brand, 1)
        side_layout.addLayout(brand_row)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sidebar.setIconSize(QSize(20, 20))
        self.symbols = []
        side_layout.addWidget(self.sidebar, 1)
        self.stack = QStackedWidget()
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedWidth(1)
        layout.addWidget(side)
        layout.addWidget(divider)
        layout.addWidget(self.stack, 1)
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)

    def show_theme(self, theme):
        for i, symbol in enumerate(self.symbols):
            self.sidebar.item(i).setIcon(symbol_icon(symbol, theme["muted"], theme["accent_text"]))

    def addTab(self, widget, title, symbol):
        page = QWidget()
        page.setObjectName("page")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(24, 18, 18, 8)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        page_layout.addWidget(heading)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widget.setObjectName("scrollContent")
        if widget.layout():
            widget.layout().setContentsMargins(0, 0, 14, 12)
            widget.layout().setSpacing(4)
        scroll.setWidget(widget)
        page_layout.addWidget(scroll, 1)
        self.stack.addWidget(page)
        self.sidebar.addItem(title)
        self.symbols.append(symbol)
        if self.sidebar.count() == 1:
            self.sidebar.setCurrentRow(0)

    def setCurrentIndex(self, i):
        self.sidebar.setCurrentRow(i)

    def currentIndex(self):
        return self.sidebar.currentRow()


class SettingsDialog(QDialog):
    def __init__(self, ocr_processor: OcrProcessor, popup_window: Popup, input_loop: InputLoop, lookup: Lookup,
                 tray_icon, parent=None, translate_controller=None):
        super().__init__(parent)
        self.translate_controller = translate_controller
        self.ocr_processor = ocr_processor
        self.popup_window = popup_window
        self.input_loop = input_loop
        self.tray_icon = tray_icon
        self.lookup = lookup

        self.setWindowTitle(f"{APP_NAME} Settings")
        self.setWindowIcon(QIcon(paths.get_resource_path("icon.ico")))
        self.setMinimumSize(900, 640)

        # Keep track of all form layouts to unify their spacing later
        self.form_layouts = []

        # Main vertical layout for the Dialog
        main_layout = QVBoxLayout(self)

        # Create the Tab Widget
        self.tabs = SidebarPages()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ==========================================
        # TAB 1: General
        # ==========================================
        self.tab_general = QWidget()
        self.tab_general_layout = QVBoxLayout(self.tab_general)

        preset_group = QGroupBox("Presets")
        preset_layout = QVBoxLayout(preset_group)
        self.presets = presets.PresetPicker()
        self.presets.picked.connect(self._use_preset)
        self.guide_button = QPushButton("Open the Guide")
        self.guide_button.setAutoDefault(False)
        self.guide_button.clicked.connect(self._open_guide)
        preset_text = QLabel("One click sets everything that suits what you are doing, right away.")
        preset_text.setObjectName("muted")
        preset_row = QHBoxLayout()
        preset_row.addWidget(preset_text, 1)
        preset_row.addWidget(self.guide_button)
        preset_layout.setSpacing(10)
        preset_layout.addWidget(self.presets)
        preset_layout.addLayout(preset_row)
        self.tab_general_layout.addWidget(preset_group)

        # --- Group 0: Moji ---
        app_group = QGroupBox("Moji")
        app_layout = QFormLayout()
        self.form_layouts.append(app_layout)
        self.app_theme_combo = QComboBox()
        self.app_theme_combo.addItems(THEME_CHOICES)
        self.app_theme_combo.setCurrentText(config.app_theme)
        self.app_theme_combo.setToolTip("Look of this window and the tray menu. 'System' follows Windows light/dark mode.")
        self.app_theme_combo.currentTextChanged.connect(self._show_theme)
        self._set_expanding(self.app_theme_combo)
        app_layout.addRow("App Theme:", self.app_theme_combo)
        self.control_bar_check = QCheckBox()
        self.control_bar_check.setChecked(config.control_bar_enabled)
        app_layout.addRow("Show Control Bar:", self.control_bar_check)
        self.bar_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.bar_opacity_slider.setAccessibleName("Bar Opacity")
        self.bar_opacity_slider.setRange(10, 100)
        self.bar_opacity_slider.setMinimumHeight(24)
        self.bar_opacity_slider.setValue(config.control_bar_opacity)
        self.bar_opacity_label = QLabel(f"{config.control_bar_opacity}%")
        self.bar_opacity_label.setMinimumWidth(38)
        self.bar_opacity_slider.valueChanged.connect(self._preview_bar_opacity)
        self.control_bar_check.toggled.connect(self.bar_opacity_slider.setEnabled)
        self.bar_opacity_slider.setEnabled(config.control_bar_enabled)
        if translate_controller:
            self.finished.connect(lambda _: translate_controller.bar_opacity_previewed.emit(None))
            translate_controller.bar_opacity_changed.connect(self.bar_opacity_slider.setValue)  # moved on the bar itself
        opacity_row = QWidget()
        opacity_row_layout = QHBoxLayout(opacity_row)
        opacity_row_layout.setContentsMargins(0, 0, 0, 0)
        opacity_row_layout.addWidget(self.bar_opacity_slider, 1)
        opacity_row_layout.addWidget(self.bar_opacity_label)
        app_layout.addRow("Bar Opacity:", opacity_row)
        app_group.setLayout(app_layout)
        self.tab_general_layout.addWidget(app_group)

        # --- Group 1: Core Settings ---
        # Advanced page (built alongside General, shown as its own page)
        self.tab_advanced = QWidget()
        self.tab_advanced_layout = QVBoxLayout(self.tab_advanced)
        adv_group = QGroupBox("Lookup Engine")
        adv_layout = QFormLayout()
        self.form_layouts.append(adv_layout)

        core_group = QGroupBox("Core Settings")
        core_layout = QFormLayout()
        self.form_layouts.append(core_layout)

        self.hotkey_combo = QComboBox()
        for key in ['ctrl', 'shift', 'alt', 'ctrl+shift', 'ctrl+alt', 'shift+alt', 'ctrl+shift+alt']:
            self.hotkey_combo.addItem(pretty_hotkey(key), key)  # shown capitalized, stored lowercase
        self.hotkey_combo.setCurrentIndex(max(self.hotkey_combo.findData(config.hotkey), 0))
        self._set_expanding(self.hotkey_combo)
        core_layout.addRow("Hotkey:", self.hotkey_combo)

        self.max_lookup_spin = QSpinBox()
        self.max_lookup_spin.setRange(5, 100)
        self.max_lookup_spin.setSuffix(" letters")
        self.max_lookup_spin.setValue(config.max_lookup_length)
        adv_layout.addRow("Max Lookup Length:", self.max_lookup_spin)

        if IS_WINDOWS:
            self.magpie_check = QCheckBox()
            self.magpie_check.setChecked(config.magpie_compatibility)
            self.magpie_check.setToolTip("Enable transformations for compatibility with Magpie game scaler.")
            adv_layout.addRow("Magpie Compatibility:", self.magpie_check)

        adv_group.setLayout(adv_layout)

        # --- Group 2: Auto Scan Mode ---
        auto_group = QGroupBox("Auto Scan Mode")
        auto_layout = QFormLayout()
        self.form_layouts.append(auto_layout)

        self.ocr_provider_combo = QComboBox()
        for name in self.ocr_processor.available_providers.keys():
            self.ocr_provider_combo.addItem(display_name(name), name)
        saved_index = self.ocr_provider_combo.findData(config.ocr_provider)
        if saved_index < 0:  # that engine no longer exists: show the one Moji falls back to
            saved_index = max(self.ocr_provider_combo.findData(FALLBACK_PROVIDER), 0)
        self.ocr_provider_combo.setCurrentIndex(saved_index)
        self.ocr_provider_combo.currentIndexChanged.connect(
            lambda _: self._update_glens_state(self.ocr_provider_combo.currentData()))
        self._set_expanding(self.ocr_provider_combo)
        auto_layout.addRow("OCR Provider:", self.ocr_provider_combo)

        # Google Lens specific option
        self.glens_compression_check_label = QLabel("Google Lens Compression:")
        self.glens_compression_check = QCheckBox()
        self.glens_compression_check.setChecked(config.glens_low_bandwidth)
        self.glens_compression_check.setToolTip(
            "Compresses screenshots before sending them to Google Lens\nSignificantly improves ocr latency on slow internet connections, but slightly worsens ocr accuracy and system load"
        )
        self.glens_note = QLabel("Only with Google Lens")
        self.glens_note.setObjectName("muted")
        glens_row = QHBoxLayout()
        glens_row.setSpacing(12)
        glens_row.addWidget(self.glens_compression_check)
        glens_row.addWidget(self.glens_note, 1)
        auto_layout.addRow(self.glens_compression_check_label, glens_row)

        self.auto_scan_check = QCheckBox()
        self.auto_scan_check.setChecked(config.auto_scan_mode)
        self.auto_scan_check.setToolTip(
            "Permanently ocr screen region\nImproves perceived latency, but worsens system load")
        self.auto_scan_check.toggled.connect(self._update_auto_scan_state)
        auto_layout.addRow("Enable Auto Scan:", self.auto_scan_check)

        self.auto_scan_note = self._reason(auto_layout, "Turn on Keep Reading the Screen to change these.")
        self.auto_scan_mouse_move_check_label = QLabel("Only Scan on Mouse Move:")
        self.auto_scan_mouse_move_check = QCheckBox()
        self.auto_scan_mouse_move_check.setChecked(config.auto_scan_on_mouse_move)
        self.auto_scan_mouse_move_check.setToolTip(
            "Prevents auto ocr to occur, if mouse is not moved\nCan reduce system load, but worsen perceived latency")
        auto_layout.addRow(self.auto_scan_mouse_move_check_label, self.auto_scan_mouse_move_check)

        self.auto_scan_interval_spin_label = QLabel("Scan Interval (Cooldown):")
        self.auto_scan_interval_spin = QDoubleSpinBox()
        self.auto_scan_interval_spin.setRange(0.0, 60.0)
        self.auto_scan_interval_spin.setDecimals(1)
        self.auto_scan_interval_spin.setSingleStep(0.1)
        self.auto_scan_interval_spin.setValue(config.auto_scan_interval_seconds)
        self.auto_scan_interval_spin.setSuffix(" s")
        self.auto_scan_interval_spin.setToolTip(
            "Prevents auto ocr to occur with a high frequency\nCan reduce system load, but worsens perceived latency")
        auto_layout.addRow(self.auto_scan_interval_spin_label, self.auto_scan_interval_spin)

        self.auto_scan_no_hotkey_check_label = QLabel("Show Popup without Hotkey:")
        self.auto_scan_no_hotkey_check = QCheckBox()
        self.auto_scan_no_hotkey_check.setChecked(config.auto_scan_mode_lookups_without_hotkey)
        auto_layout.addRow(self.auto_scan_no_hotkey_check_label, self.auto_scan_no_hotkey_check)

        auto_group.setLayout(auto_layout)
        self.tab_advanced_layout.addWidget(auto_group)
        self.tab_advanced_layout.addWidget(adv_group)

        self.popup_position_combo = QComboBox()
        self.popup_mode_map = {
            "Above or Below the Text": "visual_novel_mode",
            "Below Cursor": "flip_vertically",
            "Beside Cursor": "flip_horizontally",
            "Diagonal to Cursor": "flip_both",
        }
        self.popup_position_combo.addItems(list(self.popup_mode_map.keys()))
        current_friendly_name = next(
            (k for k, v in self.popup_mode_map.items() if v == config.popup_position_mode), "Above or Below the Text"
        )
        self.popup_position_combo.setCurrentText(current_friendly_name)
        self._set_expanding(self.popup_position_combo)
        core_layout.addRow("Position Mode:", self.popup_position_combo)

        self.compact_check = QCheckBox()
        self.compact_check.setChecked(config.compact_mode)
        self.tab_general_layout.addStretch()

        # ==========================================
        # Looking up words
        # ==========================================
        self.tab_content = QWidget()
        self.tab_content_layout = QVBoxLayout(self.tab_content)

        self.theme_combo = QComboBox()
        for name in THEMES:
            self.theme_combo.addItem(THEME_LABELS.get(name, name), name)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(config.theme_name if config.theme_name in THEMES else "Custom"))
        self.theme_combo.currentIndexChanged.connect(lambda _: self._apply_theme(self.theme_combo.currentData()))
        self._set_expanding(self.theme_combo)
        core_layout.addRow("Preset:", self.theme_combo)

        self.layout_combo = QComboBox()
        self.layout_combo.addItems(LAYOUTS.keys())
        self.layout_combo.setCurrentText(
            next((k for k, v in LAYOUTS.items() if v == config.popup_layout), next(iter(LAYOUTS))))
        self._set_expanding(self.layout_combo)
        core_layout.addRow("Popup Layout:", self.layout_combo)

        core_layout.addRow("Compact Mode:", self.compact_check)
        core_group.setLayout(core_layout)
        self.tab_content_layout.addWidget(core_group)

        # --- Group 1: Vocab Entry Content ---
        vocab_group = QGroupBox("Vocab Entry Content")
        vocab_layout = QFormLayout()
        self.form_layouts.append(vocab_layout)

        self.show_glosses_check = QCheckBox()
        self.show_glosses_check.setChecked(config.show_all_glosses)
        vocab_layout.addRow("Show All Glosses:", self.show_glosses_check)

        self.show_deconj_check = QCheckBox()
        self.show_deconj_check.setChecked(config.show_deconjugation)
        vocab_layout.addRow("Show Deconjugation:", self.show_deconj_check)

        self.show_pos_check = QCheckBox()
        self.show_pos_check.setChecked(config.show_pos)
        vocab_layout.addRow("Show Part of Speech:", self.show_pos_check)

        self.show_tags_check = QCheckBox()
        self.show_tags_check.setChecked(config.show_tags)
        vocab_layout.addRow("Show Tags:", self.show_tags_check)

        self.show_frequency_check = QCheckBox()
        self.show_frequency_check.setChecked(config.show_frequency)
        vocab_layout.addRow("Show Frequency:", self.show_frequency_check)

        vocab_group.setLayout(vocab_layout)
        self.tab_content_layout.addWidget(vocab_group)

        # --- Group 2: Kanji Entry Content ---
        kanji_group = QGroupBox("Kanji Entry Content")
        kanji_layout = QFormLayout()
        self.form_layouts.append(kanji_layout)

        self.show_kanji_check = QCheckBox()
        self.show_kanji_check.setChecked(config.show_kanji)
        self.show_kanji_check.toggled.connect(self._update_kanji_options_state)
        kanji_layout.addRow("Show Kanji Entries:", self.show_kanji_check)

        self.kanji_note = self._reason(kanji_layout, "Turn on Show Kanji Meanings to change these.")
        self.show_examples_check = QCheckBox()
        self.show_examples_check.setChecked(config.show_examples)
        kanji_layout.addRow("Show Examples:", self.show_examples_check)

        self.show_components_check = QCheckBox()
        self.show_components_check.setChecked(config.show_components)
        kanji_layout.addRow("Show Components:", self.show_components_check)

        kanji_group.setLayout(kanji_layout)
        self.tab_content_layout.addWidget(kanji_group)
        self.tab_content_layout.addStretch()

        self.opacity_slider_container = QWidget()
        opacity_layout = QHBoxLayout(self.opacity_slider_container)
        opacity_layout.setContentsMargins(0, 0, 0, 0)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(50, 255)
        self.opacity_slider.setMinimumHeight(24)
        self.opacity_slider.setValue(config.background_opacity)
        self.opacity_label = QLabel(f"{config.background_opacity / 2.55:.0f}%")
        self.opacity_label.setMinimumWidth(38)
        self.opacity_slider.valueChanged.connect(lambda val: self.opacity_label.setText(f"{val / 2.55:.0f}%"))
        self.opacity_slider.valueChanged.connect(self._mark_as_custom)
        opacity_layout.addWidget(self.opacity_slider)
        opacity_layout.addWidget(self.opacity_label)
        # --- Group 2: Typography ---
        typo_group = QGroupBox("Typography")
        typo_layout = QFormLayout()
        self.form_layouts.append(typo_layout)

        self.font_family_combo = QFontComboBox()
        self.font_family_combo.setWritingSystem(QFontDatabase.WritingSystem.Japanese)
        self._set_expanding(self.font_family_combo)
        default_font_name = self.font().family()
        if self.font_family_combo.findText(default_font_name) == -1:
            self.font_family_combo.insertItem(0, default_font_name)
        target_font_name = config.font_family if config.font_family else default_font_name
        index = self.font_family_combo.findText(target_font_name)
        if index != -1:
            self.font_family_combo.setCurrentIndex(index)
        else:
            self.font_family_combo.setCurrentText(default_font_name)
        typo_layout.addRow("Font Family:", self.font_family_combo)

        self.font_size_header_spin = QSpinBox()
        self.font_size_header_spin.setRange(8, 72)
        self.font_size_header_spin.setValue(config.font_size_header)
        typo_layout.addRow("Font Size (Header):", self.font_size_header_spin)

        self.font_size_def_spin = QSpinBox()
        self.font_size_def_spin.setRange(8, 72)
        self.font_size_def_spin.setValue(config.font_size_definitions)
        typo_layout.addRow("Font Size (Definitions):", self.font_size_def_spin)

        typo_group.setLayout(typo_layout)
        self.tab_advanced_layout.addWidget(typo_group)

        # --- Group 3: Colors ---
        color_group = QGroupBox("Colors")
        color_layout = QFormLayout()
        self.form_layouts.append(color_layout)

        self.color_widgets = {}
        color_settings_map = {"Background": "color_background", "Foreground": "color_foreground",
                              "Highlight Word": "color_highlight_word", "Highlight Reading": "color_highlight_reading"}
        for name, key in color_settings_map.items():
            btn = QPushButton(getattr(config, key))
            btn.clicked.connect(lambda _, k=key, b=btn: self.pick_color(k, b))
            self.color_widgets[key] = btn
            color_layout.addRow(f"{name}:", btn)

        color_layout.addRow("Background Opacity:", self.opacity_slider_container)
        color_group.setLayout(color_layout)
        self.tab_advanced_layout.addWidget(color_group)
        self.tab_advanced_layout.addStretch()

        # ==========================================
        # TAB 4: Translate
        # ==========================================
        self.tab_translate = QWidget()
        tab_translate_layout = QVBoxLayout(self.tab_translate)

        tr_group = QGroupBox("Translate Mode")
        tr_layout = QFormLayout()
        self.form_layouts.append(tr_layout)

        self.translate_enabled_check = QCheckBox()
        self.translate_enabled_check.setChecked(config.translate_enabled)
        self.translate_enabled_check.setToolTip("Translates whatever text appears in the translate region")
        tr_layout.addRow("Enable Translate Mode:", self.translate_enabled_check)

        self.translate_engine_combo = QComboBox()
        for name in ENGINES.keys():
            self.translate_engine_combo.addItem(display_name(name), name)
        idx = self.translate_engine_combo.findData(config.translate_engine)
        if idx == -1:
            idx = max(self.translate_engine_combo.findData(MicrosoftFree.NAME), 0)
        self.translate_engine_combo.setCurrentIndex(idx)
        self.translate_engine_combo.currentIndexChanged.connect(
            lambda _: self._update_translate_key_state(self.translate_engine_combo.currentData()))
        self._set_expanding(self.translate_engine_combo)
        tr_layout.addRow("Engine:", self.translate_engine_combo)

        self.deepl_key_label = QLabel("DeepL API Key:")
        self.deepl_key_edit = QLineEdit(config.deepl_api_key)
        self.deepl_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.deepl_key_edit.setPlaceholderText("Paste your own DeepL key")
        tr_layout.addRow(self.deepl_key_label, self.deepl_key_edit)

        self.gcloud_key_label = QLabel("Google Cloud API Key:")
        self.gcloud_key_edit = QLineEdit(config.google_cloud_api_key)
        self.gcloud_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gcloud_key_edit.setPlaceholderText("Paste your own Google Cloud key")
        tr_layout.addRow(self.gcloud_key_label, self.gcloud_key_edit)

        # The offline translator: big downloads, so they can be started, retried and followed here
        self.quality_picker = QualityPicker()
        self.quality_picker.download.connect(self._download_offline)
        tr_layout.addRow(self.quality_picker)

        # Local AI lives on the Advanced page: it needs extra setup and a capable GPU
        local_group = QGroupBox("Local AI Translation")
        local_layout = QFormLayout()
        self.form_layouts.append(local_layout)
        self.local_ai_enabled_check = QCheckBox()
        self.local_ai_enabled_check.setChecked(config.local_ai_enabled)
        self.local_ai_enabled_check.toggled.connect(self._update_local_ai_state)
        local_layout.addRow("Enable Local AI Engine:", self.local_ai_enabled_check)
        self.local_ai_note = self._reason(local_layout, "Turn on Use My Own AI App to change these.")
        self.local_ai_url_label = QLabel("Local AI Address:")
        self.local_ai_url_edit = QLineEdit(config.local_ai_url)
        self.local_ai_url_edit.setPlaceholderText("http://localhost:11434/v1")
        local_layout.addRow(self.local_ai_url_label, self.local_ai_url_edit)
        self.local_ai_model_label = QLabel("Local AI Model:")
        self.local_ai_model_edit = QLineEdit(config.local_ai_model)
        self.local_ai_model_edit.setPlaceholderText("For example qwen2.5:7b")
        local_layout.addRow(self.local_ai_model_label, self.local_ai_model_edit)
        local_group.setLayout(local_layout)
        self.tab_advanced_layout.insertWidget(self.tab_advanced_layout.count() - 1, local_group)

        self.translate_source_combo = QComboBox()
        self.translate_source_combo.addItems(SOURCE_LANGUAGES.keys())
        self.translate_source_combo.setCurrentText(
            next((k for k, v in SOURCE_LANGUAGES.items() if v == config.translate_source_lang), "Auto-detect"))
        tr_layout.addRow("From:", self.translate_source_combo)

        self.translate_target_combo = QComboBox()
        self.translate_target_combo.addItems(TARGET_LANGUAGES.keys())
        self.translate_target_combo.setCurrentText(
            next((k for k, v in TARGET_LANGUAGES.items() if v == config.translate_target_lang), "English"))
        tr_layout.addRow("To:", self.translate_target_combo)

        self.translate_area_combo = QComboBox()
        self.translate_area_combo.addItem("Region (A Box You Draw)", "region")
        with mss.mss() as sct:
            for i, mon in enumerate(sct.monitors[1:], start=1):
                self.translate_area_combo.addItem(f"Full Screen {i} ({mon['width']}×{mon['height']})", str(i))
        if config.translate_area == "window":  # a window is chosen on the bar or in the tray menu
            self.translate_area_combo.addItem(f"Window: {followed_window.name or 'Your Game'}", "window")
        idx = self.translate_area_combo.findData(config.translate_area)
        self.translate_area_combo.setCurrentIndex(max(idx, 0))
        self.translate_area_combo.currentIndexChanged.connect(self._update_translate_display_state)
        tr_layout.addRow("Translate Area:", self.translate_area_combo)

        self.translate_display_combo = QComboBox()
        self.translate_display_combo.addItem("On Top of the Text", "inplace")
        self.translate_display_combo.addItem("In a Box Below", "box")
        self.translate_display_combo.setCurrentIndex(max(self.translate_display_combo.findData(config.translate_display), 0))
        self.translate_display_label = QLabel("Show Translation:")
        tr_layout.addRow(self.translate_display_label, self.translate_display_combo)
        self.translate_display_combo.currentIndexChanged.connect(self._update_translate_style_state)

        self.translate_style_combo = QComboBox()
        self.translate_style_combo.addItem("Blend In", "blend")
        self.translate_style_combo.addItem("Solid Box", "solid")
        self.translate_style_combo.setCurrentIndex(max(self.translate_style_combo.findData(config.translate_style), 0))
        self.translate_style_combo.currentIndexChanged.connect(self._update_translate_style_state)
        tr_layout.addRow("Translation Style:", self.translate_style_combo)

        tr_group.setLayout(tr_layout)
        tab_translate_layout.addWidget(tr_group)

        tr_box_group = QGroupBox("Translation Box")
        tr_box_layout = QFormLayout()
        self.form_layouts.append(tr_box_layout)

        self.translate_show_original_check = QCheckBox()
        self.translate_show_original_check.setChecked(config.translate_show_original)
        self.translate_show_original_label = QLabel("Show Original Text:")
        self.translate_show_original_note = QLabel("Only with “In a Box Below”")
        self.translate_show_original_note.setObjectName("muted")
        show_original_row = QHBoxLayout()
        show_original_row.setSpacing(12)
        show_original_row.addWidget(self.translate_show_original_check)
        show_original_row.addWidget(self.translate_show_original_note, 1)
        tr_box_layout.addRow(self.translate_show_original_label, show_original_row)

        self.translate_hide_empty_check = QCheckBox()
        self.translate_hide_empty_check.setChecked(config.translate_hide_when_empty)
        self.translate_hide_empty_check.setToolTip("Hide the box when the text disappears, e.g. between subtitles")
        tr_box_layout.addRow("Hide When No Text:", self.translate_hide_empty_check)

        self.translate_font_spin = QSpinBox()
        self.translate_font_spin.setRange(10, 48)
        self.translate_font_spin.setValue(config.translate_font_size)
        self.translate_font_note = QLabel("Blend In uses the size of the original")
        self.translate_font_note.setObjectName("muted")
        font_row = QHBoxLayout()
        font_row.setSpacing(12)
        font_row.addWidget(self.translate_font_spin)
        font_row.addWidget(self.translate_font_note, 1)
        tr_box_layout.addRow("Font Size:", font_row)

        self.translate_interval_spin = QDoubleSpinBox()
        self.translate_interval_spin.setRange(0.2, 5.0)
        self.translate_interval_spin.setSingleStep(0.1)
        self.translate_interval_spin.setSuffix(" s")
        self.translate_interval_spin.setValue(config.translate_interval_seconds)
        self.translate_interval_spin.setToolTip("How often the region is checked for new text")
        tr_box_layout.addRow("Check Every:", self.translate_interval_spin)

        tr_box_group.setLayout(tr_box_layout)
        tab_translate_layout.addWidget(tr_box_group)
        tab_translate_layout.addStretch()

        self.tab_shortcuts = QWidget()
        tab_shortcuts_layout = QVBoxLayout(self.tab_shortcuts)
        tr_box_group = QGroupBox("Shortcuts")
        tr_box_layout = QFormLayout()
        self.form_layouts.append(tr_box_layout)
        self.translate_toggle_hotkey_edit = QLineEdit(pretty_hotkey(config.translate_toggle_hotkey))
        self.translate_toggle_hotkey_edit.setToolTip("e.g. ctrl+alt+t (Windows only)")
        tr_box_layout.addRow("Toggle Hotkey:", self.translate_toggle_hotkey_edit)

        self.peek_key_combo = QComboBox()
        for name, (key, _) in PEEK_KEYS.items():
            self.peek_key_combo.addItem(name, key)
        self.peek_key_combo.setCurrentIndex(max(self.peek_key_combo.findData(config.peek_key), 0))
        tr_box_layout.addRow("Hold to See the Original:", self.peek_key_combo)

        self.translate_region_hotkey_edit = QLineEdit(pretty_hotkey(config.translate_region_hotkey))
        self.translate_region_hotkey_edit.setToolTip("e.g. ctrl+alt+r (Windows only)")
        tr_box_layout.addRow("Select Region Hotkey:", self.translate_region_hotkey_edit)

        self.mode_cycle_hotkey_edit = QLineEdit(pretty_hotkey(config.mode_cycle_hotkey))
        tr_box_layout.addRow("Switch Mode Shortcut:", self.mode_cycle_hotkey_edit)

        self.control_bar_hotkey_edit = QLineEdit(pretty_hotkey(config.control_bar_hotkey))
        tr_box_layout.addRow("Control Bar Shortcut:", self.control_bar_hotkey_edit)

        self.always_show_mode_check = QCheckBox()
        self.always_show_mode_check.setChecked(config.always_show_mode_label)
        tr_box_layout.addRow("Always Show Current Mode:", self.always_show_mode_check)

        tr_box_group.setLayout(tr_box_layout)
        tab_shortcuts_layout.addWidget(tr_box_group)
        tab_shortcuts_layout.addStretch()

        # Add tabs to main layout
        self.tabs.addTab(self.tab_general, "General", "sliders")
        self.tabs.addTab(self.tab_translate, "Translate", "translate")
        self.tabs.addTab(self.tab_content, "Look Up Words", "word")
        self.tabs.addTab(self.tab_shortcuts, "Shortcuts", "keyboard")

        self.tab_downloads = DownloadsPage(ocr_processor, translate_controller)
        self.tab_downloads.removed.connect(self._after_removal)
        self.tabs.addTab(self.tab_downloads, "Downloads", "download")
        self.tabs.addTab(self.tab_advanced, "Advanced", "gear")

        self.tab_about = QWidget()
        about_layout = QVBoxLayout(self.tab_about)
        about_group = QGroupBox(f"{APP_NAME} {APP_VERSION}")
        about_inner = QVBoxLayout()
        self.about_text = about_text = QLabel()
        about_text.setWordWrap(True)
        about_text.setOpenExternalLinks(True)
        about_inner.addWidget(about_text)
        about_group.setLayout(about_inner)
        about_layout.addWidget(about_group)
        about_layout.addWidget(self._report_card())
        about_layout.addStretch()
        self.tabs.addTab(self.tab_about, "About", "info")
        main_layout.addWidget(self.tabs)

        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save_and_accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        button_bar = QWidget()
        button_bar.setObjectName("page")
        button_bar_layout = QHBoxLayout(button_bar)
        button_bar_layout.setContentsMargins(24, 10, 18, 16)
        button_bar_layout.addWidget(buttons)
        main_layout.addWidget(button_bar)
        self._show_theme(config.app_theme)

        # Calculate Layout Alignment
        self._finalize_layout_styling()

        # Initialize UI States
        self._update_color_buttons()
        self._update_auto_scan_state(self.auto_scan_check.isChecked())
        self._update_glens_state(self.ocr_provider_combo.currentData() or "")
        self._update_kanji_options_state(self.show_kanji_check.isChecked())
        self._update_translate_key_state(self.translate_engine_combo.currentData())
        self._update_translate_display_state()
        self._update_translate_style_state()
        self._update_local_ai_state(self.local_ai_enabled_check.isChecked())

    def _show_theme(self, name):
        self.setStyleSheet(settings_stylesheet(name))
        self.tabs.show_theme(resolve_theme(name))
        self.about_text.setText(  # links don't take their color from the style sheet
            f"Shows the meaning of Japanese words on your screen, and translates Japanese, Chinese and Korean.<br><br>"
            f"Based on {BASED_ON} by rtr46 (<a style='color: {resolve_theme(name)['accent_text']}' "
            f"href='https://github.com/rtr46/meikipop'>github.com/rtr46/meikipop</a>).<br>"
            f"Licensed under the GNU General Public License v3.")

    def _report_card(self):
        card = QGroupBox("Something Doesn't Work?")
        inner = QVBoxLayout(card)
        text = QLabel("Moji can save a file that helps to find the problem. It has Moji's messages, your settings without any keys, "
                      "and how long things took. It has no text from your screen, and it is not sent anywhere.")
        text.setObjectName("muted")
        text.setWordWrap(True)
        inner.addWidget(text)
        row = QHBoxLayout()
        self.report_picture_check = QCheckBox()
        self.report_picture_check.setObjectName("tick")
        picture_label = QLabel("Also add a picture of my screen")
        picture_label.setBuddy(self.report_picture_check)
        self.report_picture_check.setAccessibleName(picture_label.text())
        self.report_button = QPushButton("Save Problem Report...")
        self.report_button.setAutoDefault(False)
        self.report_button.clicked.connect(self._save_report)
        row.addWidget(self.report_picture_check)
        row.addWidget(picture_label, 1)
        row.addWidget(self.report_button)
        inner.addLayout(row)
        return card

    def _save_report(self):
        start = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        folder = QFileDialog.getExistingDirectory(self, "Where should the problem report go?", start)
        if not folder:
            return
        picture = b""
        if self.report_picture_check.isChecked():
            data = QBuffer()
            data.open(QBuffer.OpenModeFlag.WriteOnly)
            self.screen().grabWindow(0).save(data, "PNG")
            picture = bytes(data.data())
        monitors = [(round(s.size().width() * s.devicePixelRatio()), round(s.size().height() * s.devicePixelRatio()), s.devicePixelRatio())
                    for s in QApplication.screens()]
        try:
            path = problem_report.save(folder, monitors, picture)
        except OSError as e:
            logger.error(f"Could not save the problem report: {e}")
            dialogs.tell("The report wasn't saved", "Moji can't write to that folder. Please choose another one.", self)
            return
        dialogs.tell("The report is saved", f"{os.path.basename(path)}\n\nYou can open it to see what is in it before you send it to anyone.", self)

    @staticmethod
    def _reason(layout, text):
        """Why the settings below it can't be changed right now."""
        note = QLabel(text)
        note.setObjectName("muted")
        layout.addRow(note)
        return note

    def _update_local_ai_state(self, enabled):
        """Local AI only appears in the Translation Engine list once enabled on the Advanced page."""
        for w in (self.local_ai_url_label, self.local_ai_url_edit, self.local_ai_model_label, self.local_ai_model_edit):
            w.setEnabled(enabled)
        self.local_ai_note.setVisible(not enabled)
        combo = self.translate_engine_combo
        idx = combo.findData(LocalAI.NAME)
        if enabled and idx == -1:
            combo.addItem(display_name(LocalAI.NAME), LocalAI.NAME)
        elif not enabled and idx != -1:
            if combo.currentIndex() == idx:
                combo.setCurrentIndex(combo.findData(Offline.NAME))
            combo.removeItem(idx)

    def _update_translate_display_state(self, *_):
        # Whole-screen translation is always drawn on top of the text
        is_region = self.translate_area_combo.currentData() == "region"
        self.translate_display_combo.setEnabled(is_region)
        if not is_region:
            self.translate_display_combo.setCurrentIndex(0)
        # Free Google can't keep up with a whole screen: grey it out there and use Microsoft instead
        google_idx = self.translate_engine_combo.findData(GoogleFree.NAME)
        item = self.translate_engine_combo.model().item(google_idx)
        if item is not None:
            item.setEnabled(is_region)
            item.setToolTip("" if is_region else "Not available for Whole Screen (Google would block you). "
                                                 "Use Microsoft, Offline, or your own DeepL / Google Cloud key.")
        if not is_region and self.translate_engine_combo.currentData() == GoogleFree.NAME:
            self.translate_engine_combo.setCurrentIndex(self.translate_engine_combo.findData(MicrosoftFree.NAME))

    def _update_translate_style_state(self, *_):
        on_text = self.translate_display_combo.currentData() == "inplace"
        self.translate_style_combo.setEnabled(on_text)
        self.translate_font_spin.setEnabled(not on_text or self.translate_style_combo.currentData() == "solid")
        self.translate_font_note.setVisible(not self.translate_font_spin.isEnabled())
        self.translate_show_original_check.setEnabled(not on_text)
        self.translate_show_original_label.setEnabled(not on_text)
        self.translate_show_original_note.setVisible(on_text)

    def _update_translate_key_state(self, engine_name):
        self.deepl_key_label.setVisible(engine_name == DeepL.NAME)
        self.deepl_key_edit.setVisible(engine_name == DeepL.NAME)
        self.gcloud_key_label.setVisible(engine_name == GoogleCloud.NAME)
        self.gcloud_key_edit.setVisible(engine_name == GoogleCloud.NAME)
        self.quality_picker.setVisible(engine_name == Offline.NAME)

    def _download_offline(self, level):
        if self.translate_controller:
            self.translate_controller.download_offline(level)
        else:
            offline_translator.download(level)

    def _after_removal(self):
        self.translate_enabled_check.setChecked(config.translate_enabled)
        self.quality_picker.reset()

    def _set_expanding(self, widget):
        """Helper to let a widget expand horizontally"""
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _apply_wording(self):
        """Swap in the friendlier labels and group titles."""
        for layout in self.form_layouts:
            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                label = item.widget() if item else None
                if isinstance(label, QLabel):
                    key = label.text().rstrip(":").strip()
                    if key in LABELS:
                        label.setText(LABELS[key] + ":")
        for group in self.findChildren(QGroupBox):
            if group.title() in GROUP_TITLES:
                group.setTitle(GROUP_TITLES[group.title()])

    def _add_info_icons(self):
        self._apply_wording()
        self.info_icons = {}
        for layout in self.form_layouts:
            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                label = item.widget() if item else None
                if not isinstance(label, QLabel):
                    continue
                title = label.text().rstrip(":").strip()
                text = HELP.get(title)
                if not text:
                    continue
                icon = self.info_icons[label] = LabelIcon(label, title, text).icon
                field = layout.itemAt(i, QFormLayout.ItemRole.FieldRole)
                if field:  # the Tab key goes from a setting to its icon
                    self.setTabOrder(field.widget() if field.widget() is not None else field.layout().itemAt(0).widget(), icon)  # an empty list is false

    def _finalize_layout_styling(self):
        """ Sets all label columns to that width to align the controls perfectly"""
        self._add_info_icons()
        # Pass 1: measure the longest label on each page, so every page lines up on its own
        pages = [self.tab_general, self.tab_content, self.tab_translate, self.tab_shortcuts, self.tab_advanced]

        def page_of(layout):
            w = layout.parentWidget()
            return next((p for p in pages if w is p or p.isAncestorOf(w)), None)

        widths = {}
        for layout in self.form_layouts:
            page = page_of(layout)
            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                if item and item.widget():
                    # Room for the (i) icon after the text, plus a little padding
                    has_icon = item.widget() in self.info_icons
                    widths[page] = max(widths.get(page, 0), item.widget().sizeHint().width() + (28 if has_icon else 8))

        # Pass 2: Apply width and standard styling
        for layout in self.form_layouts:
            # Important: AllNonFixedFieldsGrow ensures combo boxes fill the space
            layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            layout.setHorizontalSpacing(15)  # Unified gap size
            layout.setVerticalSpacing(6)

            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                if item and item.widget():
                    item.widget().setMinimumWidth(widths.get(page_of(layout), 0))
                    item.widget().setMinimumHeight(ROW_HEIGHT)  # so switches, lists and sliders stand in even rows
                    field = layout.itemAt(i, QFormLayout.ItemRole.FieldRole)
                    if field and field.widget() is not None:
                        field.widget().setMinimumHeight(ROW_HEIGHT)

    def _update_auto_scan_state(self, is_checked):
        """Grays out auto scan options if the main toggle is off."""
        self.auto_scan_note.setVisible(not is_checked)
        self.auto_scan_interval_spin.setEnabled(is_checked)
        self.auto_scan_no_hotkey_check.setEnabled(is_checked)
        self.auto_scan_mouse_move_check.setEnabled(is_checked)
        self.auto_scan_interval_spin_label.setEnabled(is_checked)
        self.auto_scan_no_hotkey_check_label.setEnabled(is_checked)
        self.auto_scan_mouse_move_check_label.setEnabled(is_checked)

    def _update_glens_state(self, current_provider):
        """Grays out Google Lens options if another provider is selected."""
        is_glens = "Google Lens (remote)" in current_provider
        self.glens_compression_check.setEnabled(is_glens)
        self.glens_compression_check_label.setEnabled(is_glens)
        self.glens_note.setVisible(not is_glens)

    def _update_kanji_options_state(self, is_checked):
        """Enables/Disables kanji specific sub-options."""
        self.kanji_note.setVisible(not is_checked)
        self.show_examples_check.setEnabled(is_checked)
        self.show_components_check.setEnabled(is_checked)
        self.lookup.clear_cache()

    def _mark_as_custom(self):
        self.theme_combo.setCurrentIndex(self.theme_combo.findData("Custom"))

    def _apply_theme(self, theme_name):
        if theme_name in THEMES and theme_name != "Custom":
            theme_data = THEMES[theme_name]
            for key, value in theme_data.items():
                setattr(config, key, value)
            self._update_color_buttons()
            self.opacity_slider.setValue(config.background_opacity)

    def _update_color_buttons(self):
        for key, btn in self.color_widgets.items():
            color_hex = getattr(config, key)
            btn.setText(color_hex)
            q_color = QColor(color_hex)
            text_color = "#000000" if q_color.lightness() > 127 else "#FFFFFF"
            btn.setStyleSheet(f"background-color: {color_hex}; color: {text_color};")

    def pick_color(self, key, btn):
        color = QColorDialog.getColor(QColor(getattr(config, key)), self)
        if color.isValid():
            setattr(config, key, color.name())
            self._update_color_buttons()
            self._mark_as_custom()

    def _use_preset(self, name):
        if self.translate_controller and presets.use(name, self.translate_controller, self):
            self._show_preset_settings()
        self.presets.show_chosen(presets.current())

    def _show_preset_settings(self):
        """The preset is already in use. The rest of this window has to show it too, or Save would undo it."""
        self.translate_enabled_check.setChecked(config.translate_enabled)
        self.translate_area_combo.setCurrentIndex(max(self.translate_area_combo.findData(config.translate_area), 0))
        self.translate_display_combo.setCurrentIndex(max(self.translate_display_combo.findData(config.translate_display), 0))
        self.translate_style_combo.setCurrentIndex(max(self.translate_style_combo.findData(config.translate_style), 0))
        self.translate_hide_empty_check.setChecked(config.translate_hide_when_empty)
        self.translate_interval_spin.setValue(config.translate_interval_seconds)
        self.auto_scan_check.setChecked(config.auto_scan_mode)
        self.auto_scan_no_hotkey_check.setChecked(config.auto_scan_mode_lookups_without_hotkey)
        self.popup_position_combo.setCurrentText(next(k for k, v in self.popup_mode_map.items() if v == config.popup_position_mode))
        self.quality_picker.reset()

    def _open_guide(self):
        self.reject()
        if self.translate_controller:
            guide.show(self.translate_controller)

    def _preview_bar_opacity(self, percent):
        """The real bar shows it at once. It is only kept with Save."""
        self.bar_opacity_label.setText(f"{percent}%")
        if self.translate_controller:
            self.translate_controller.bar_opacity_previewed.emit(percent)

    def save_and_accept(self):
        # Update OCR Provider
        selected_provider = self.ocr_provider_combo.currentData()
        if selected_provider != config.ocr_provider:
            self.ocr_processor.switch_provider(selected_provider)

        # Update all other config values
        config.hotkey = self.hotkey_combo.currentData()
        config.glens_low_bandwidth = self.glens_compression_check.isChecked()
        config.max_lookup_length = self.max_lookup_spin.value()
        config.auto_scan_mode = self.auto_scan_check.isChecked()
        config.auto_scan_interval_seconds = self.auto_scan_interval_spin.value()
        config.auto_scan_mode_lookups_without_hotkey = self.auto_scan_no_hotkey_check.isChecked()
        config.auto_scan_on_mouse_move = self.auto_scan_mouse_move_check.isChecked()

        if IS_WINDOWS:
            config.magpie_compatibility = self.magpie_check.isChecked()
        config.compact_mode = self.compact_check.isChecked()
        config.show_all_glosses = self.show_glosses_check.isChecked()
        config.show_deconjugation = self.show_deconj_check.isChecked()
        config.show_pos = self.show_pos_check.isChecked()
        config.show_tags = self.show_tags_check.isChecked()
        config.show_frequency = self.show_frequency_check.isChecked()
        config.show_kanji = self.show_kanji_check.isChecked()
        config.show_examples = self.show_examples_check.isChecked()
        config.show_components = self.show_components_check.isChecked()

        selected_friendly_name = self.popup_position_combo.currentText()
        config.popup_position_mode = self.popup_mode_map.get(selected_friendly_name, "flip_vertically")
        config.theme_name = self.theme_combo.currentData()
        config.popup_layout = LAYOUTS.get(self.layout_combo.currentText(), "yomitan")
        config.background_opacity = self.opacity_slider.value()
        config.font_family = self.font_family_combo.currentFont().family()
        config.font_size_header = self.font_size_header_spin.value()
        config.font_size_definitions = self.font_size_def_spin.value()

        config.app_theme = self.app_theme_combo.currentText()
        if self.control_bar_check.isChecked() and not config.control_bar_enabled:
            config.control_bar_hidden = False  # someone who turns it on wants to see it
        config.control_bar_enabled = self.control_bar_check.isChecked()
        config.control_bar_opacity = self.bar_opacity_slider.value()
        config.translate_enabled = self.translate_enabled_check.isChecked()
        config.translate_engine = self.translate_engine_combo.currentData()
        if self.quality_picker.level() != offline_translator.level():
            config.offline_quality = self.quality_picker.level()
            if not offline_translator.installed(config.offline_quality):
                config.offline_download = "ask"  # an earlier yes or no was about another download
        config.deepl_api_key = self.deepl_key_edit.text().strip()
        config.google_cloud_api_key = self.gcloud_key_edit.text().strip()
        config.local_ai_enabled = self.local_ai_enabled_check.isChecked()
        config.local_ai_url = self.local_ai_url_edit.text().strip() or "http://localhost:11434/v1"
        config.local_ai_model = self.local_ai_model_edit.text().strip() or "qwen2.5:7b"
        config.translate_source_lang = SOURCE_LANGUAGES.get(self.translate_source_combo.currentText(), "auto")
        config.translate_target_lang = TARGET_LANGUAGES.get(self.translate_target_combo.currentText(), "en")
        new_area = self.translate_area_combo.currentData()
        if new_area == "region" and not config.translate_region and self.translate_controller:
            self.translate_controller.select_region()
        config.translate_area = new_area
        config.translate_display = self.translate_display_combo.currentData()
        config.translate_style = self.translate_style_combo.currentData()
        config.translate_show_original = self.translate_show_original_check.isChecked()
        config.translate_hide_when_empty = self.translate_hide_empty_check.isChecked()
        config.translate_font_size = self.translate_font_spin.value()
        config.translate_interval_seconds = self.translate_interval_spin.value()
        config.translate_toggle_hotkey = self.translate_toggle_hotkey_edit.text().strip().lower()
        config.peek_key = self.peek_key_combo.currentData()
        config.translate_region_hotkey = self.translate_region_hotkey_edit.text().strip().lower()
        config.mode_cycle_hotkey = self.mode_cycle_hotkey_edit.text().strip().lower()
        config.control_bar_hotkey = self.control_bar_hotkey_edit.text().strip().lower()
        config.always_show_mode_label = self.always_show_mode_check.isChecked()
        config.save()

        # Tell the live components to re-apply settings
        self.input_loop.reapply_settings()
        self.popup_window.reapply_settings()
        self.tray_icon.reapply_settings()
        if self.translate_controller:
            self.translate_controller.reapply_settings()
            if hasattr(self.tray_icon, '_refresh_translate_check'):
                self.tray_icon._refresh_translate_check()
        self.ocr_processor.shared_state.screenshot_trigger_event.set()

        self.accept()