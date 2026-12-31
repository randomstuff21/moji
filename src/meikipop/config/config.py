# meikipop/config/config.py
import configparser
import logging
import os
import sys

from meikipop.utils.paths import paths

logger = logging.getLogger(__name__)

APP_NAME = "Moji"
APP_VERSION = "0.3.0-beta.1"
BASED_ON = "meikipop 2.1.2"
MAX_DICT_ENTRIES = 10
IS_LINUX = sys.platform.startswith('linux')
IS_WINDOWS = sys.platform.startswith('win')
IS_MACOS = sys.platform.startswith('darwin')
# todo should we use this instead?: IS_WAYLAND = IS_LINUX and bool(os.environ.get('WAYLAND_DISPLAY'))
IS_WAYLAND = IS_LINUX and os.environ.get('XDG_SESSION_TYPE', '').lower() == 'wayland'

# Force xwayland so windows can pop up in arbitary locations
if IS_WAYLAND:
    os.environ['QT_QPA_PLATFORM'] = 'xcb'

CONFIG_PATH = paths.config_path
DICT_PATH = paths.dictionary_path

class Config:
    _instance = None

    _SCHEMA = {
        'Settings': {
            'hotkey': 'shift',
            'scan_region': '1',  # a screen number, 0 for all screens, 'region' or 'window' (the one in translate_window)
            'max_lookup_length': 25,
            'glens_low_bandwidth': False,
            'ocr_provider': 'Chrome Screen AI (local)',
            'auto_scan_mode': True,
            'auto_scan_mode_lookups_without_hotkey': True,
            'auto_scan_interval_seconds': 0.5,
            'auto_scan_on_mouse_move': True,
            'magpie_compatibility': True,
            'validated_dict_ts': -1,
            'app_theme': 'Moji',
            'guide_seen': False,  # the guide opens by itself only once
            'online_offer_seen': False,  # so does the question whether Microsoft should translate the game
            'preset': '',  # the last one that was chosen, see gui/presets.py
            'remove_at_next_start': ''  # downloads that were in use when the user removed them
        },
        'Theme': {
            'theme_name': 'Moji',
            'popup_layout': 'yomitan',
            'font_family': '',
            'font_size_definitions': 14,
            'font_size_header': 18,
            'compact_mode': True,
            'show_all_glosses': False,
            'show_deconjugation': False,
            'show_pos': False,
            'show_tags': False,
            'show_frequency': False,
            'show_kanji': True,
            'show_examples': True,
            'show_components': True,
            'color_background': '#16111F',
            'color_foreground': '#F2EEF9',
            'color_highlight_word': '#C9B0FF',
            'color_highlight_reading': '#A79DBB',
            'background_opacity': 250,
            'popup_position_mode': 'visual_novel_mode'
        },
        'Translate': {
            'translate_enabled': False,
            'translate_region': '',
            'translate_area': 'region',  # 'region', 'window' or a screen number
            'translate_window': '',  # see utils/followed_window.py
            'translate_display': 'inplace',
            'translate_style': 'blend',  # how translations on top of the text look: blend or solid
            'translate_engine': 'Google Translate (free, no key)',
            'translate_source_lang': 'auto',
            'translate_target_lang': 'en',
            'deepl_api_key': '',
            'google_cloud_api_key': '',
            'offline_download': 'ask',  # may the offline translator be downloaded: ask, yes or no
            'offline_quality': '',  # best, balanced, lightweight or original; empty: nothing was chosen yet
            'offline_keep': '',  # models that the user wanted to keep after switching to another one: "best,balanced"
            'local_ai_enabled': False,
            'local_ai_url': 'http://localhost:11434/v1',
            'local_ai_model': 'qwen2.5:7b',
            'translate_show_original': False,
            'translate_hide_when_empty': True,
            'translate_font_size': 18,
            'translate_interval_seconds': 0.7,
            'translate_toggle_hotkey': 'ctrl+alt+t',
            'translate_region_hotkey': 'ctrl+alt+r',
            'mode_cycle_hotkey': 'ctrl+alt+m',
            'control_bar_hotkey': 'ctrl+alt+b',
            'peek_key': 'right ctrl',  # held down, it shows the original text; empty: off. See gui/input.py
            'control_bar_enabled': True,  # when off, not even the tab is there
            'control_bar_hidden': False,  # only its small tab is left at the edge of the screen
            'control_bar_place': '',  # where it was dragged to, see gui/bar_place.py; empty: at the top, in the middle
            'control_bar_opacity': 100,  # in percent, 10 to 100. Under the mouse it is always fully visible
            'always_show_mode_label': False
        }
    }

    # The popup colors from before the Moji theme, for settings files that don't say which ones they want
    _OLD_POPUP_COLORS = {'theme_name': 'Nazeka', 'color_background': '#2E2E2E', 'color_foreground': '#F0F0F0',
                         'color_highlight_word': '#88D8FF', 'color_highlight_reading': '#90EE90', 'background_opacity': 245}

    def __new__(cls):
        if not cls._instance:
            cls._instance = super().__new__(cls)
            cls._instance._load()
        return cls._instance

    @property
    def lookups_paused(self) -> bool:
        """While Moji translates, there is no dictionary. Except while the user looks at the original."""
        return self.translate_enabled and not self.peeking

    def _load(self):
        parser = configparser.ConfigParser()
        found = parser.read(CONFIG_PATH, encoding='utf-8')

        for section, settings in self._SCHEMA.items():
            for key, default in settings.items():
                if parser.has_option(section, key):
                    if isinstance(default, bool):
                        val = parser.getboolean(section, key)
                    elif isinstance(default, int):
                        val = parser.getint(section, key)
                    elif isinstance(default, float):
                        val = parser.getfloat(section, key)
                    else:
                        val = parser.get(section, key)
                else:
                    val = default
                setattr(self, key, val)

        self.is_enabled = True
        self.peeking = False  # whether the key that shows the original is held down
        if found and not parser.has_option('Settings', 'guide_seen'):
            self.guide_seen = True  # someone who used Moji before there was a guide
        if found and not parser.has_option('Settings', 'app_theme'):
            self.app_theme = 'System'  # what someone who used Moji before the Moji theme has always seen
        if found:
            for key, old in self._OLD_POPUP_COLORS.items():
                if not parser.has_option('Theme', key):
                    setattr(self, key, old)
        if found:
            logger.info(f"Configuration loaded from '{CONFIG_PATH}'.")
        else:
            logger.info(f"No configuration found at '{CONFIG_PATH}'. A new one will be created with default values.")

    def save(self):
        parser = configparser.ConfigParser()
        for section, settings in self._SCHEMA.items():
            parser.add_section(section)
            for key in settings:
                val = getattr(self, key)
                parser.set(section, key, str(val).lower() if isinstance(val, bool) else str(val))

        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            parser.write(f)
        logger.info(f"Settings saved to '{CONFIG_PATH}'.")


config = Config()