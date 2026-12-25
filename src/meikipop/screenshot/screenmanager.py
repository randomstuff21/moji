# meikipop/screenshot/screenmanager.py
import logging
import threading
import time

from PIL import Image

from meikipop.config.config import config, IS_WAYLAND
from meikipop.gui.region_selector import RegionSelector
from meikipop.utils.followed_window import followed_window

if IS_WAYLAND:
    from . import wayland_mss_shim

    mss = wayland_mss_shim.MSSModuleShim()
else:
    import mss

logger = logging.getLogger(__name__)  # Get the logger

MIN_REGION_SIZE = 10  # pixels; anything smaller is a stray click, not a drawn box


# todo doesnt work when monitors change
class ScreenManager(threading.Thread):
    def __init__(self, shared_state, input_loop):
        super().__init__(daemon=True, name="ScreenManager")
        self.shared_state = shared_state
        self.monitor = None
        self.scan_area = None  # the area in use: 'region' or a screen number, as in config.scan_region
        self.last_ocr_put_time = 0.0
        self.last_screenshot = None
        self.last_mouse_pos = None
        self.was_peeking = False
        self.input_loop = input_loop
        if config.scan_region == "region":
            self.set_scan_region()
        elif config.scan_region == "window":
            self.set_scan_screen(1)  # until the window is chosen, and for its monitor's size
            self.scan_area = "window"
        else:
            try:
                screen_idx = int(config.scan_region)
                self.set_scan_screen(screen_idx)
            except (ValueError, IndexError):
                logger.warning(f"Invalid screen '{config.scan_region}' in config, defaulting to screen 1.")
                self.set_scan_screen(1)
        if self.monitor is None:  # no box was drawn, or the saved screen is unplugged
            # Not saved, so the user's own choice is tried again next time.
            logger.warning("The saved scan area can't be used. Scanning screen 1 instead.")
            self.set_scan_screen(1)

    def run(self):
        logger.debug("Screenshot thread started.")
        while self.shared_state.running:
            try:
                if config.auto_scan_mode and not config.is_enabled:
                    logger.debug(f"paused while auto mode")
                    self._sleep_and_handle_loop_exit(1)
                    continue
                self.shared_state.screenshot_trigger_event.wait()
                self.shared_state.screenshot_trigger_event.clear()
                if not self.shared_state.running: break
                if config.peeking != self.was_peeking:
                    self.was_peeking = config.peeking
                    self.force_screenshot_trigger()  # it may be another part of the screen now
                if config.lookups_paused:
                    continue  # hover lookups are paused while translate mode is on
                logger.debug("Screenshot: Triggered!")
                if not self.area_now():  # the chosen window is minimized or closed
                    self.last_screenshot = None
                    self.shared_state.hit_scan_queue.put(None)
                    self._sleep_and_handle_loop_exit(0.3)
                    continue

                # prevent multiple ocr runs during auto_scan_interval_seconds
                seconds_since_last_ocr = time.perf_counter() - self.last_ocr_put_time
                if config.auto_scan_mode and seconds_since_last_ocr < config.auto_scan_interval_seconds:
                    logger.debug(
                        f"...{seconds_since_last_ocr:.2f}s since last ocr, sleeping for another {config.auto_scan_interval_seconds - seconds_since_last_ocr:.2f}s")
                    self._sleep_and_handle_loop_exit(config.auto_scan_interval_seconds - seconds_since_last_ocr)
                    continue

                # prevent ocr runs without mouse movements for auto-on-mouse-move mode
                if config.auto_scan_mode and config.auto_scan_on_mouse_move and self.last_mouse_pos == self.input_loop.get_mouse_pos():
                    continue
                self.last_mouse_pos = self.input_loop.get_mouse_pos()

                logger.debug("screenmanager acquiring lock...")
                with self.shared_state.screen_lock:
                    logger.debug("...successfully acquired lock by screenmanager")
                    start_time = time.perf_counter()
                    screenshot = self.take_screenshot()
                logger.debug("...successfully released lock by screenmanager")
                processing_duration = time.perf_counter() - start_time
                logger.debug(f"Screenshot {screenshot.size} complete in {processing_duration:.2f}s")

                if self.last_screenshot and self.last_screenshot.raw == screenshot.raw:
                    logger.debug(f"Screen content didnt change... skipping ocr")
                    self._sleep_and_handle_loop_exit(0.1)
                    continue

                self.last_screenshot = screenshot
                self.last_mouse_pos = self.input_loop.get_mouse_pos()
                img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
                self.shared_state.ocr_queue.put(img)
                self.last_ocr_put_time = time.perf_counter()
            except:
                logger.exception("An unexpected error occurred in the screenshot loop. Continuing...")
                self._sleep_and_handle_loop_exit(1)
        logger.debug("Screenshot thread stopped.")

    def take_screenshot(self):
        with mss.mss() as sct:
            sct_img = sct.grab(self.area_now())
            return sct_img

    def set_scan_region(self):
        scan_rect = RegionSelector.get_region()
        if scan_rect and min(scan_rect.width(), scan_rect.height()) >= MIN_REGION_SIZE:
            logger.info(f"Set scan area to region {scan_rect}")
            self.monitor = {"top": scan_rect.y(), "left": scan_rect.x(), "width": scan_rect.width(),
                            "height": scan_rect.height()}
            self.scan_area = "region"
            return True
        else:
            logger.info("Region selection cancelled or too small.")
            return False

    def set_scan_screen(self, screen_index):
        logger.info(f"Set scan area to screen {screen_index}")
        with mss.mss() as sct:
            if screen_index < len(sct.monitors):
                logger.info(f"Set scan area to screen {screen_index}")
                self.monitor = sct.monitors[screen_index]
                self.scan_area = str(screen_index)
            else:
                logger.error(f"Cannot set scan screen: index {screen_index} is out of bounds.")

    def choose_area(self, area: str) -> bool:
        """The user picked 'region' or a screen number. False if they didn't draw a box."""
        if area == "region":
            if not self.set_scan_region():
                return False
        elif area == "window":
            self.scan_area = area
        elif area != self.scan_area:
            self.set_scan_screen(int(area))
        if config.scan_region != area:
            config.scan_region = area
            config.save()
        return True

    def area_now(self):
        """Where words are looked up. While someone looks at the original of a translation, that is what is translated."""
        if config.peeking:
            from meikipop.translate.worker import get_translate_area
            return get_translate_area() or self.monitor
        if self.scan_area == "window":
            return followed_window.area()
        return self.monitor

    def get_scan_geometry(self):
        area = self.area_now()
        if not area:
            return 0, 0, 0, 0
        return area["left"], area["top"], area["width"], area["height"]

    def force_screenshot_trigger(self):
        self.last_screenshot = None
        self.last_mouse_pos = None

    def _sleep_and_handle_loop_exit(self, interval):
        if config.auto_scan_mode:
            time.sleep(interval)
            self.shared_state.screenshot_trigger_event.set()
        else:
            self.shared_state.hit_scan_queue.trigger()

    @staticmethod
    def get_screens():
        with mss.mss() as sct:
            return sct.monitors