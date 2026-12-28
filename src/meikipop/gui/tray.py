# meikipop/gui/tray.py
import os

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QIcon, QAction, QActionGroup
from PyQt6.QtWidgets import QSystemTrayIcon, QMenu, QApplication

from meikipop.config.config import APP_NAME, config, IS_WINDOWS
from meikipop.gui import window_list
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.gui.ui_theme import style_menu, display_name
from meikipop.ocr.ocr import OcrProcessor
from meikipop.utils.paths import paths


class TrayIcon(QSystemTrayIcon):
    paused_changed = pyqtSignal()

    def __init__(self, screen_manager, ocr_processor: OcrProcessor, popup_window, input_loop, lookup,
                 translate_controller=None, parent=None):
        # Resolve icon paths using
        icon_path = paths.get_resource_path('icon.ico')
        icon_inactive_path = paths.get_resource_path('icon.inactive.ico')

        if os.path.exists(icon_path):
            self.icon = QIcon(icon_path)
            self.icon_inactive = QIcon(icon_inactive_path)
        else:
            # print(f"Warning: Custom icon not found at '{icon_path}'. Using default.")
            from PyQt6.QtWidgets import QStyle
            self.icon = QIcon(QApplication.style().standardIcon(
                QStyle.StandardPixmap.SP_ComputerIcon
            ))
            self.icon_inactive = self.icon
        super().__init__(self.icon, parent)

        self.screen_manager = screen_manager
        self.ocr_processor = ocr_processor
        self.popup_window = popup_window
        self.input_loop = input_loop
        self.lookup = lookup
        self.translate_controller = translate_controller
        self.scan_area_actions = []

        self.menu = QMenu()

        # Settings Action
        self.menu.addAction("Settings").triggered.connect(self.show_settings)

        self.menu.addSeparator()

        # OCR Provider Selection
        ocr_menu = self.menu.addMenu("Text Reader")
        self.ocr_action_group = QActionGroup(self)
        self.ocr_action_group.setExclusive(True)
        self.ocr_action_group.triggered.connect(self._on_ocr_provider_selected)

        for provider_name in self.ocr_processor.available_providers.keys():
            action = ocr_menu.addAction(display_name(provider_name))
            action.setData(provider_name)
            action.setCheckable(True)
            if provider_name == config.ocr_provider:
                action.setChecked(True)
            self.ocr_action_group.addAction(action)

        self.menu.addSeparator()

        # Scan Mode Selection
        scan_mode_menu = self.menu.addMenu("Look Up Words")
        self.scan_mode_action_group = QActionGroup(self)
        self.scan_mode_action_group.setExclusive(True)
        self.scan_mode_action_group.triggered.connect(self._on_scan_mode_selected)

        manual_action = scan_mode_menu.addAction("While Holding the Key")
        manual_action.setCheckable(True)
        manual_action.setData(False)
        manual_action.setChecked(not config.auto_scan_mode)
        self.scan_mode_action_group.addAction(manual_action)

        auto_action = scan_mode_menu.addAction("All the Time")
        auto_action.setCheckable(True)
        auto_action.setData(True)
        auto_action.setChecked(config.auto_scan_mode)
        self.scan_mode_action_group.addAction(auto_action)

        # Scan Area Selection
        scan_area_menu = self.menu.addMenu("Area for Looking Up")
        self.scan_area_action_group = QActionGroup(self)
        self.scan_area_action_group.setExclusive(True)
        self.scan_area_action_group.triggered.connect(self._on_scan_area_selected)

        region_action = scan_area_menu.addAction("Region (Draw a Box)...")
        region_action.setCheckable(True)
        region_action.setData('region')
        self.scan_area_action_group.addAction(region_action)
        self.scan_area_actions.append(region_action)

        for i, res in enumerate(self.screen_manager.get_screens()):
            action = scan_area_menu.addAction(f"Screen {i} ({res['width']}×{res['height']})" if i else f"All Screens ({res['width']}×{res['height']})")
            action.setCheckable(True)
            action.setData(i)
            self.scan_area_action_group.addAction(action)
            self.scan_area_actions.append(action)

        self.update_scan_area_check()

        self.menu.addSeparator()

        # Translate mode
        if self.translate_controller:
            self.translate_action = self.menu.addAction("Translate")
            self.translate_action.setCheckable(True)
            self.translate_action.setChecked(config.translate_enabled)
            self.translate_action.triggered.connect(self._on_translate_toggled)
            area_menu = self.menu.addMenu("Area to Translate")
            self.translate_area_group = QActionGroup(self)
            self.translate_area_group.setExclusive(True)
            region_area = area_menu.addAction("Region (Draw a Box)...")
            region_area.setData("region")
            for i, res in enumerate(self.screen_manager.get_screens()):
                if i == 0:
                    continue  # mss screen 0 is all screens combined
                a = area_menu.addAction(f"Screen {i} ({res['width']}×{res['height']})")
                a.setData(str(i))
            if IS_WINDOWS:
                window_area = area_menu.addAction("One Window")
                window_area.setData("window")
            for a in area_menu.actions():
                a.setCheckable(True)
                self.translate_area_group.addAction(a)
            if IS_WINDOWS:  # its menu is filled each time, with the windows that are open then
                self.window_menu = QMenu()
                style_menu(self.window_menu, config.app_theme)
                window_area.setMenu(self.window_menu)
                self.window_menu.aboutToShow.connect(self._list_windows)
            self.translate_area_group.triggered.connect(
                lambda a: (self.translate_controller.set_area(a.data()), self._refresh_translate_check()))
            self.translate_controller.state_changed.connect(self._refresh_translate_check)
            self.translate_controller.state_changed.connect(self._refresh_scan_mode_check)  # a preset may change it
            self._refresh_translate_check()
            self.menu.addSeparator()

        self.enable_action = self.menu.addAction(f"Pause {APP_NAME}")
        self.enable_action.setCheckable(True)
        self.enable_action.triggered.connect(self.toggle_enabled_state)
        self.activated.connect(self.on_tray_activated)

        self.menu.addSeparator()

        self.menu.addAction("Quit").triggered.connect(QApplication.instance().quit)

        style_menu(self.menu, config.app_theme)
        self.setContextMenu(self.menu)
        self.setToolTip(APP_NAME)

        self.prevent_ghost_icon_on_win()

        self.show()

    def on_tray_activated(self, reason):
        """Handles clicks on the tray icon."""
        # QSystemTrayIcon.ActivationReason.Trigger is the enum for a normal left-click.
        if reason == self.ActivationReason.Trigger:
            self.toggle_enabled_state()

    def toggle_enabled_state(self):
        """Toggles the enabled/paused state of the application."""
        self.enable_action.setChecked(config.is_enabled)
        config.is_enabled = not config.is_enabled
        if config.is_enabled:
            # App is active/unpaused
            self.setIcon(self.icon)
        else:
            # App is inactive/paused
            self.setIcon(self.icon_inactive)
        if self.translate_controller:
            self.translate_controller.pause_changed()
        self.paused_changed.emit()

    def update_scan_area_check(self):
        current_region = self.screen_manager.scan_area  # may differ from the saved one after a fallback
        action_to_check = None
        for action in self.scan_area_actions:
            if str(action.data()) == str(current_region):
                action_to_check = action
                break

        if current_region == "window":  # chosen on the bar
            for action in self.scan_area_actions:
                self.scan_area_action_group.setExclusive(False)
                action.setChecked(False)
                self.scan_area_action_group.setExclusive(True)
            return
        if not action_to_check:
            # If no specific match is found, default to checking the 'Region' action.
            action_to_check = self.scan_area_actions[0]

        action_to_check.setChecked(True)

    def _on_scan_mode_selected(self, action: QAction):
        is_auto = action.data()
        if is_auto != config.auto_scan_mode:
            config.auto_scan_mode = is_auto
            config.save()

    def _on_scan_area_selected(self, action: QAction):
        if not self.screen_manager.choose_area(str(action.data())):
            self.update_scan_area_check()

    def _on_ocr_provider_selected(self, action):
        provider_name = action.data()
        if provider_name != config.ocr_provider:
            self.ocr_processor.switch_provider(provider_name)
            self._refresh_ocr_check()  # the switch may have failed

    def _refresh_ocr_check(self):
        for action in self.ocr_action_group.actions():
            if action.data() == config.ocr_provider:
                action.setChecked(True)
                break

    def show_status(self, text: str, stays: bool):
        """Hovering the tray icon shows what the OCR engine is doing, such as downloading."""
        self.setToolTip(f"{APP_NAME}: {text}" if text else APP_NAME)

    def reapply_settings(self):
        """Updates the tray menu's checkmarks to reflect the current config."""
        for menu in (self.menu, getattr(self, "window_menu", None)):
            if menu:
                style_menu(menu, config.app_theme)
        self._refresh_ocr_check()
        self._refresh_scan_mode_check()

    def _refresh_scan_mode_check(self):
        for action in self.scan_mode_action_group.actions():
            is_auto_action = action.data()
            if is_auto_action == config.auto_scan_mode:
                action.setChecked(True)
                break

    def show_settings(self):
        settings_dialog = SettingsDialog(self.ocr_processor, self.popup_window, self.input_loop, self.lookup, self,
                                         translate_controller=self.translate_controller)
        settings_dialog.exec()

    def _list_windows(self):
        self.window_menu.clear()
        window_list.fill(self.window_menu, self.translate_controller.set_window)

    def _on_translate_toggled(self):
        self.translate_controller.toggle()
        self._refresh_translate_check()

    def _refresh_translate_check(self):
        if hasattr(self, 'translate_action'):
            self.translate_action.setChecked(config.translate_enabled)
            for a in self.translate_area_group.actions():
                a.setChecked(str(a.data()) == str(config.translate_area))

    def prevent_ghost_icon_on_win(self):
        if IS_WINDOWS:
            import ctypes
            from ctypes import wintypes
            def win_console_handler(ctrl_type):
                # 2 = CTRL_CLOSE_EVENT (Closing the console window)
                if ctrl_type == 2:
                    try:
                        self.hide()
                    except:
                        pass
                    return False
                return False

            HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
            self._win_handler_ref = HandlerRoutine(win_console_handler)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(self._win_handler_ref, True)
