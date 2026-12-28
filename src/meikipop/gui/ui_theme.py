# meikipop/gui/ui_theme.py
"""Look and feel for Moji's own windows (Settings, tray menu).

Only these windows are styled here; the lookup popup and translate overlays have their
own themes, so nothing here leaks into them.
"""
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QMenu

from meikipop.utils.paths import paths

# The same in every window: Settings, the guide, questions, menus, the bar and the popups
FONT = '"Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif' if sys.platform == "win32" else '"Noto Sans", "Helvetica Neue", sans-serif'
CONTROL_RADIUS = 8   # buttons, lists and other things to click, in pixels
CARD_RADIUS = 12     # what holds them: cards, menus, bubbles and popups

# Each theme: window background, card surface, input field, border, text, muted text, accent and the text on it, and text
# in the accent color. Every text has a contrast of at least 4.5 with what is behind it (tests/test_control_bar.py)
APP_THEMES = {
    "Moji":      dict(bg="#0D0A14", surface="#16111F", field="#1E182A", border="#33294A", text="#F2EEF9",
                      muted="#A79DBB", accent="#7C46EC", accent_text="#B797FF", on_accent="#FFFFFF", hover="#271F38"),
    "Light":     dict(bg="#F5F5F7", surface="#FFFFFF", field="#FFFFFF", border="#E2E2E7", text="#1C1C1F",
                      muted="#6E6E78", accent="#2B69E3", accent_text="#2461D8", on_accent="#FFFFFF", hover="#ECECF1"),
    "Dark":      dict(bg="#1B1B1E", surface="#242428", field="#2C2C31", border="#36363C", text="#ECECEF",
                      muted="#A1A1AA", accent="#3A6FDB", accent_text="#7BA4F4", on_accent="#FFFFFF", hover="#303036"),
    "OLED Dark": dict(bg="#000000", surface="#0B0B0C", field="#121214", border="#202024", text="#E8E8EA",
                      muted="#8D8D95", accent="#3A6FDB", accent_text="#7BA4F4", on_accent="#FFFFFF", hover="#17171A"),
    # Subtle, creative ones: same clarity, just a different mood
    "Sakura":    dict(bg="#FAF6F6", surface="#FFFFFF", field="#FFFFFF", border="#EEE2E3", text="#2A2224",
                      muted="#7D6B6E", accent="#BC4C70", accent_text="#B0446A", on_accent="#FFFFFF", hover="#F5ECED"),
    "Midnight":  dict(bg="#10141D", surface="#171C28", field="#1D2331", border="#262E3F", text="#E5E9F2",
                      muted="#95A0B6", accent="#8291F7", accent_text="#97A4FA", on_accent="#0E1220", hover="#202838"),
    "Sumi":      dict(bg="#1A1917", surface="#23221F", field="#2A2925", border="#35332E", text="#EEEAE2",
                      muted="#A8A196", accent="#C54A22", accent_text="#EE8360", on_accent="#FFFFFF", hover="#2E2C28"),
}
THEME_CHOICES = ["System"] + list(APP_THEMES.keys())

# Nicer, title-cased names for things whose internal names are stored in settings
DISPLAY_NAMES = {
    "meikiocr (local)": "Meiki OCR (On This PC)",
    "Google Lens (remote)": "Google Lens (Online)",
    "Chrome Screen AI (local)": "Chrome Screen AI (Recommended, On This PC)",
    "mida + VOCR6 (local)": "Mida + VOCR6 (For Experts)",
    "owocr (Websocket)": "OWOCR (For Experts)",
    "Google Translate (free, no key)": "Google Translate (Free, Online)",
    "Microsoft Translator (free, no key)": "Microsoft Translator (Free, Online)",
    "Offline (free, on this PC)": "Offline (Free, On This PC)",
    "Local AI (Ollama / LM Studio)": "My Own AI App (Ollama or LM Studio)",
    "DeepL (your API key)": "DeepL (Needs Your Own Key)",
    "Google Cloud (your API key)": "Google Cloud (Needs Your Own Key)",
}


def display_name(name: str) -> str:
    return DISPLAY_NAMES.get(name, name)


def resolve_theme(name: str) -> dict:
    if name == "System" or name not in APP_THEMES:
        scheme = QGuiApplication.styleHints().colorScheme()
        name = "Dark" if scheme == Qt.ColorScheme.Dark else "Light"
    return APP_THEMES[name]


def _icon_dir(t: dict) -> str:
    """Small SVG icons (arrows, switches) drawn in the theme's colours, cached on disk."""
    d = os.path.join(paths.cache_dir, "ui", t["accent"].lstrip("#") + t["muted"].lstrip("#") + t["field"].lstrip("#"))
    done = os.path.join(d, "done4")  # raise the number when an icon is added or changed
    if os.path.exists(done):
        return d.replace("\\", "/")
    os.makedirs(d, exist_ok=True)
    m, a, f, b = t["muted"], t["accent"], t["field"], t["border"]
    icons = {
        "right.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                     f'<path d="M4.5 2.5 8 6l-3.5 3.5" fill="none" stroke="{m}" stroke-width="1.6" '
                     f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "check.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 14 14">'
                     f'<path d="M2.5 7.5 5.7 10.7l6-7" fill="none" stroke="{t['accent_text']}" stroke-width="1.9" '
                     f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "down.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                    f'<path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="{m}" stroke-width="1.6" '
                    f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "up.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                  f'<path d="M2.5 7.5 6 4l3.5 3.5" fill="none" stroke="{m}" stroke-width="1.6" '
                  f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "switch_off.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22" viewBox="0 0 38 22">'
                          f'<rect x="1" y="1" width="36" height="20" rx="10" fill="{f}" stroke="{m}" stroke-width="1.2"/>'
                          f'<circle cx="11" cy="11" r="6" fill="{m}"/></svg>',
        "switch_on.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22" viewBox="0 0 38 22">'
                         f'<rect x="1" y="1" width="36" height="20" rx="10" fill="{a}" stroke="{a}" stroke-width="1.2"/>'
                         f'<circle cx="27" cy="11" r="6.5" fill="#FFFFFF"/></svg>',
        "switch_disabled.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="38" height="22" viewBox="0 0 38 22">'
                               f'<rect x="1" y="1" width="36" height="20" rx="10" fill="{f}" stroke="{b}" stroke-width="1.2"/>'
                               f'<circle cx="11" cy="11" r="6" fill="{b}"/></svg>',
        "radio_on.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
                        f'<circle cx="9" cy="9" r="7.5" fill="{f}" stroke="{a}" stroke-width="1.6"/>'
                        f'<circle cx="9" cy="9" r="4" fill="{a}"/></svg>',
        "radio_off.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
                         f'<circle cx="9" cy="9" r="7.5" fill="{f}" stroke="{m}" stroke-width="1.2"/></svg>',
        "tick.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
                    f'<rect x="1" y="1" width="16" height="16" rx="4" fill="{a}" stroke="{a}"/>'
                    f'<path d="M5 9.2 8 12l5-6" fill="none" stroke="{t['on_accent']}" stroke-width="2" '
                    f'stroke-linecap="round" stroke-linejoin="round"/></svg>',
        "tick_off.svg": f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
                        f'<rect x="1" y="1" width="16" height="16" rx="4" fill="{f}" stroke="{m}" stroke-width="1.2"/></svg>',
    }
    for name, svg in icons.items():
        with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
            fh.write(svg)
    open(done, "w").close()
    return d.replace("\\", "/")


def settings_stylesheet(theme_name: str) -> str:
    t = resolve_theme(theme_name)
    icons = _icon_dir(t)
    return f"""
    QDialog, QWidget#page, QScrollArea, QWidget#scrollContent {{
        background: {t['bg']}; color: {t['text']}; font-family: {FONT}; font-size: 13px;
    }}
    QLabel {{ color: {t['text']}; background: transparent; }}
    QLabel#brand {{ font-size: 17px; font-weight: 700; }}
    QLabel#pageTitle {{ font-size: 22px; font-weight: 600; padding: 2px 0 6px 2px; }}
    QLabel#muted {{ color: {t['muted']}; }}
    QToolButton#info {{
        background: transparent; padding: 0;
        color: {t['muted']}; border: 1px solid {t['muted']}; border-radius: 9px;
        font-size: 11px; font-weight: 700; font-family: Georgia, serif; font-style: italic;
    }}
    QToolButton#info:hover, QToolButton#info:focus {{ color: {t['accent_text']}; border-color: {t['accent']}; }}
    QToolButton#info:focus {{ background: {t['hover']}; }}
    QFrame#infoBubble {{ background: {t['surface']}; border: 1px solid {t['muted']}; border-radius: {CARD_RADIUS}px; }}
    QFrame#infoBubble QLabel {{ color: {t['text']}; font-family: {FONT}; font-size: 13px; font-weight: 400; }}
    QFrame#infoBubble QLabel#infoTitle {{ font-weight: 600; }}
    QLabel:disabled {{ color: {t['muted']}; }}
    QLabel#recommended {{ color: {t['accent_text']}; font-size: 11px; font-weight: 600; }}

    /* Sidebar */
    QListWidget#sidebar {{
        background: {t['bg']}; border: none; outline: none; padding: 6px 0; font-size: 13px;
    }}
    QListWidget#sidebar::item {{
        color: {t['text']}; padding: 9px 12px; margin: 2px 10px; border-radius: {CONTROL_RADIUS}px;
    }}
    QListWidget#sidebar::item:hover {{ background: {t['hover']}; }}
    QListWidget#sidebar::item:selected {{
        background: {t['hover']}; color: {t['text']}; font-weight: 600;
    }}
    QFrame#divider {{ background: {t['border']}; max-width: 1px; }}

    /* Cards */
    QGroupBox {{
        background: {t['surface']}; border: 1px solid {t['border']}; border-radius: {CARD_RADIUS}px;
        margin-top: 30px; padding: 14px 18px 12px 18px; font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin; subcontrol-position: top left; left: 4px; top: 6px;
        color: {t['text']}; font-size: 13px;
    }}
    QGroupBox QLabel {{ font-weight: 400; }}

    /* Inputs */
    QComboBox, QFontComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
        background: {t['field']}; color: {t['text']}; border: 1px solid {t['border']};
        border-radius: {CONTROL_RADIUS}px; padding: 5px 10px; min-height: 20px; font-weight: 400;
        selection-background-color: {t['accent']}; selection-color: {t['on_accent']};
    }}
    QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {t['muted']}; }}
    QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {t['accent']}; }}
    QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {t['muted']}; background: {t['bg']};
    }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url({icons}/down.svg); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{
        background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
        border-radius: 8px; padding: 4px; outline: none;
        selection-background-color: {t['hover']}; selection-color: {t['text']};
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
        border: none; width: 20px; background: transparent;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({icons}/up.svg); width: 10px; height: 10px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({icons}/down.svg); width: 10px; height: 10px; }}

    /* Switches instead of tick boxes */
    QCheckBox {{ spacing: 8px; background: transparent; font-weight: 400; }}
    QCheckBox::indicator {{ width: 38px; height: 22px; }}
    QCheckBox::indicator:unchecked {{ image: url({icons}/switch_off.svg); }}
    QCheckBox::indicator:checked {{ image: url({icons}/switch_on.svg); }}
    QCheckBox::indicator:disabled {{ image: url({icons}/switch_disabled.svg); }}

    /* Real tick boxes, for picking items from a list */
    QCheckBox#tick::indicator {{ width: 18px; height: 18px; }}
    QCheckBox#tick::indicator:unchecked {{ image: url({icons}/tick_off.svg); }}
    QCheckBox#tick::indicator:checked {{ image: url({icons}/tick.svg); }}
    QPushButton:disabled {{ color: {t['muted']}; background: {t['bg']}; }}

    /* Choices that need more than a line of text */
    QFrame#levelCard {{ background: {t['field']}; border: 1px solid {t['border']}; border-radius: {CARD_RADIUS}px; }}
    QFrame#levelCard:hover {{ border-color: {t['muted']}; }}
    QFrame#levelCard[selected="true"] {{ border: 1px solid {t['accent']}; }}
    QPushButton#preset {{ background: {t['field']}; border: 1px solid {t['border']}; border-radius: {CARD_RADIUS}px; padding: 0; }}
    QPushButton#preset:hover {{ border-color: {t['muted']}; }}
    QPushButton#preset:checked {{ border: 2px solid {t['accent']}; }}
    QLabel#presetName {{ font-size: 14px; font-weight: 600; }}
    QRadioButton {{ color: {t['text']}; background: transparent; spacing: 8px; font-weight: 600; }}
    QRadioButton::indicator {{ width: 18px; height: 18px; }}
    QRadioButton::indicator:unchecked {{ image: url({icons}/radio_off.svg); }}
    QRadioButton::indicator:checked {{ image: url({icons}/radio_on.svg); }}

    /* Slider */
    QSlider::groove:horizontal {{ height: 4px; background: {t['border']}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
    QSlider::handle:horizontal {{
        background: #FFFFFF; border: 2px solid {t['accent']}; width: 14px; height: 14px;
        margin: -7px 0; border-radius: 9px;
    }}

    /* Buttons */
    QPushButton {{
        background: {t['field']}; color: {t['text']}; border: 1px solid {t['border']};
        border-radius: {CONTROL_RADIUS}px; padding: 6px 16px; min-height: 20px; font-weight: 400;
    }}
    QPushButton:hover {{ background: {t['hover']}; }}
    QPushButton:pressed {{ border-color: {t['accent']}; }}
    QPushButton#primary {{
        background: {t['accent']}; color: {t['on_accent']}; border: 1px solid {t['accent']}; font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {t['accent']}; border-color: {t['text']}; }}
    QPushButton:focus {{ border-color: {t['accent_text']}; }}

    /* Scrollbars */
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
        background: none; height: 0;
    }}
    QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 5px 8px; }}
    """


def style_menu(menu: QMenu, theme_name: str):
    """The same look for every menu and the menus inside it. Without the flags Windows draws a square behind the round corners."""
    for one in (menu, *menu.findChildren(QMenu)):
        one.setWindowFlags(one.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        one.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        one.setStyleSheet(menu_stylesheet(theme_name))


def menu_stylesheet(theme_name: str) -> str:
    t = resolve_theme(theme_name)
    icons = _icon_dir(t)
    return f"""
    QMenu {{
        background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
        border-radius: {CARD_RADIUS}px; padding: 6px; font-family: {FONT}; font-size: 13px;
    }}
    QMenu::item {{ padding: 8px 28px 8px 12px; border-radius: {CONTROL_RADIUS}px; background: transparent; }}
    QMenu::item:selected {{ background: {t['hover']}; }}
    QMenu::item:disabled {{ color: {t['muted']}; }}
    QMenu::separator {{ height: 1px; background: {t['border']}; margin: 5px 8px; }}
    QMenu::indicator {{ width: 14px; height: 14px; margin-left: 8px; }}
    QMenu::indicator:checked {{ image: url({icons}/check.svg); }}
    QMenu::right-arrow {{ image: url({icons}/right.svg); width: 12px; height: 12px; margin-right: 8px; }}
    """
