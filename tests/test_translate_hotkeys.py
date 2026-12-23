import tests  # first: a temporary settings folder, and hands off the mouse

import sys
import unittest
from unittest import mock

from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui.translate_overlay import TranslateController


class TestTranslateHotkeys(unittest.TestCase):
    def test_fires_once_per_press_even_when_held(self):
        app = QApplication.instance() or QApplication([])
        keyboard = mock.Mock()
        with mock.patch.dict(sys.modules, {"keyboard": keyboard}), \
                mock.patch.object(config, "translate_toggle_hotkey", "ctrl+alt+t"), \
                mock.patch.object(config, "translate_enabled", False), \
                mock.patch.object(TranslateController, "toggle"):
            controller = TranslateController(mock.Mock())
            controller.reapply_settings()  # must not add a second release hook
        fired = []
        controller.toggle_requested.connect(lambda: fired.append(1))

        call = next(c for c in keyboard.add_hotkey.call_args_list if c.args[0] == "ctrl+alt+t")
        self.assertNotIn("trigger_on_release", call.kwargs)  # never fires with this option
        press = lambda: call.args[1](*call.kwargs["args"])
        keyboard.on_release.assert_called_once()
        release = keyboard.on_release.call_args.args[0]

        for _ in range(20):  # Windows repeats a held key
            press()
        self.assertEqual(len(fired), 1)
        release(None)
        press()
        self.assertEqual(len(fired), 2)


if __name__ == "__main__":
    unittest.main()
