# meikipop/ocr/ocr.py
import importlib
import inspect
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Dict, Type, Optional

from PyQt6.QtCore import QObject, pyqtSignal

from meikipop.config.config import config
from meikipop.gui.ui_theme import display_name
from meikipop.ocr.interface import OcrProvider
from meikipop.ocr.nearby import ScreenText
from meikipop.utils.download import DownloadCancelled
from meikipop.utils.logger import CONSOLE_ONLY

logger = logging.getLogger(__name__)  # Get the logger

# Provider NAMEs, as saved in users' configs
DEFAULT_PROVIDER = "Chrome Screen AI (local)"
FALLBACK_PROVIDER = "meikiocr (local)"
GOOGLE_LENS = "Google Lens (remote)"
RETRY_SECONDS = 60


class OcrSignals(QObject):
    status = pyqtSignal(str, bool)  # text for the user ("" = nothing to say), and whether it stays visible


class OcrProcessor(threading.Thread):
    def __init__(self, shared_state, screen_manager):
        super().__init__(daemon=True, name="OcrProcessor")
        self.shared_state = shared_state
        self.screen_manager = screen_manager
        self.ocr_backend: Optional[OcrProvider] = None
        self.ocr_lock = threading.Lock()  # shared with translate mode
        self.signals = OcrSignals()
        self._loader: Optional[threading.Thread] = None
        self._load_lock = threading.Lock()
        self._cancel = threading.Event()  # stops the current load; every load gets its own

        self.available_providers = self._discover_providers()
        if not self.available_providers:
            logger.critical("No OCR providers found! The application cannot continue.")
            sys.exit(1)

    def run(self):
        logger.debug("OCR thread started.")
        self.start_loading()
        while self.shared_state.running:
            try:
                screenshot = self.shared_state.ocr_queue.get()
                if not self.shared_state.running: break

                logger.debug("OCR: Triggered!")

                start_time = time.perf_counter()
                with self.ocr_lock:
                    backend = self.ocr_backend
                    if backend is None:
                        continue  # still loading; _activate asks for a new screenshot
                    ocr_result = backend.scan(screenshot.copy())  # some engines shrink the image they get
                logger.info(
                    f"{backend.NAME} found {len(ocr_result) if ocr_result else 0} paragraphs in {(time.perf_counter() - start_time):.3f}s.",
                    extra=CONSOLE_ONLY)
                # todo keep last ocr result?

                self.shared_state.hit_scan_queue.put(ScreenText(ocr_result, screenshot, backend, self.ocr_lock))
            except:
                logger.exception("An unexpected error occurred in the ocr loop. Continuing...")
            finally:
                if config.auto_scan_mode:
                    self.shared_state.screenshot_trigger_event.set()
        logger.debug("OCR thread stopped.")

    def switch_provider(self, provider_name: str):
        """The user picked another engine. This is the only place that saves an OCR choice."""
        if provider_name not in self.available_providers:
            logger.error(f"Attempted to switch to an unknown provider: '{provider_name}'")
            return
        previous_choice = config.ocr_provider
        if provider_name == previous_choice and (self._is_loading() or self._is_active(provider_name)):
            return

        logger.info(f"Switching OCR provider to '{provider_name}'...")
        was_loading = self._is_loading()
        self.cancel_loading()
        if provider_name == DEFAULT_PROVIDER:  # may have to download first, so never on the GUI thread
            config.ocr_provider = provider_name
            config.save()
            if self._is_active(GOOGLE_LENS):
                with self.ocr_lock:
                    self.ocr_backend = None  # the user left Lens: send nothing more while this loads
            self.start_loading()
            return

        try:
            if not self._is_active(provider_name):  # it already runs when it was filling in as the fallback
                with self.ocr_lock:
                    self.ocr_backend = self.available_providers[provider_name]()
            logger.info(f"Successfully switched OCR provider to '{provider_name}'")
            config.ocr_provider = provider_name
            config.save()
            self.signals.status.emit("", False)
            self._scan_again()
        except Exception as e:
            logger.error(f"Failed to instantiate provider '{provider_name}': {e}", exc_info=True)
            self.signals.status.emit(f"{display_name(provider_name)} couldn't start. Moji keeps using the one it had.",
                                     False)
            if was_loading:
                self.start_loading()

    def start_loading(self):
        """Load the saved engine in the background, downloading it first if needed."""
        self.cancel_loading()
        self._cancel = threading.Event()
        self._loader = threading.Thread(target=self._load, args=(config.ocr_provider, self._cancel),
                                        daemon=True, name="OcrLoader")
        self._loader.start()

    def cancel_loading(self):
        self._cancel.set()

    def release(self, provider_name) -> bool:
        """Stop using an engine, because its files are about to be removed. Returns whether it was in use.
        Text recognition is then off until start_loading() or until the user picks another engine."""
        if not self._is_active(provider_name) and not (self._is_loading() and provider_name == config.ocr_provider):
            return False
        self.cancel_loading()
        if self._loader is not None:
            self._loader.join(5)
        with self.ocr_lock:
            if self._is_active(provider_name):
                self.ocr_backend = None
        self.shared_state.hit_scan_queue.put(None)
        return True

    def _is_loading(self):
        return self._loader is not None and self._loader.is_alive() and not self._cancel.is_set()

    def _is_active(self, provider_name):
        backend = self.ocr_backend
        return backend is not None and backend.NAME == provider_name

    def _load(self, wanted, cancel):
        """Try the wanted engine, then Meiki OCR. Never Google Lens, because it sends screenshots online.
        The fallback lasts until Moji restarts and is never saved as the user's choice."""
        with self._load_lock:  # one at a time; a cancelled load lets go quickly
            while not cancel.is_set():
                for name in dict.fromkeys((wanted, FALLBACK_PROVIDER)):
                    try:
                        backend = self.ocr_backend if self._is_active(name) else self._create(name, cancel)
                    except DownloadCancelled:
                        return
                    except Exception as e:
                        logger.error(f"Could not load OCR provider '{name}': {e}", exc_info=True)
                        continue
                    self._activate(backend, wanted, cancel)
                    return
                if self.ocr_backend is not None:  # the previous engine still works: keep it
                    self._activate(self.ocr_backend, wanted, cancel)
                    return
                self._report(cancel, "Text recognition couldn't be loaded. Check your internet connection. "
                                     "Trying again every minute.", True)
                cancel.wait(RETRY_SECONDS)

    def _create(self, name, cancel):
        if name not in self.available_providers:
            raise RuntimeError("this OCR engine doesn't exist")
        provider_class = self.available_providers[name]
        provider_class.prepare(
            lambda percent: self._report(cancel, f"Downloading text recognition: {percent}%", True), cancel)
        return provider_class()

    def _activate(self, backend, wanted, cancel):
        with self.ocr_lock:
            if cancel.is_set():
                return  # the user picked something else in the meantime
            self.ocr_backend = backend
        logger.info(f"Initialized OCR with '{backend.NAME}' provider.")
        if backend.NAME == wanted:
            self._report(cancel, "", False)
        else:
            self._report(cancel, f"{display_name(wanted)} couldn't be loaded. "
                                 f"Using {display_name(backend.NAME)} until you restart Moji.", False)
        self._scan_again()

    def _report(self, cancel, text, stays):
        if not cancel.is_set():
            self.signals.status.emit(text, stays)

    def _scan_again(self):
        """Read the current screen with the new engine, even if the picture hasn't changed."""
        self.screen_manager.force_screenshot_trigger()
        if config.auto_scan_mode:
            self.shared_state.hit_scan_queue.put(None)
            self.shared_state.screenshot_trigger_event.set()

    def _discover_providers(self) -> Dict[str, Type[OcrProvider]]:
        providers: Dict[str, Type[OcrProvider]] = {}
        
        # Get the package base path
        import meikipop
        package_dir = Path(meikipop.__file__).parent
        providers_path = package_dir / "ocr" / "providers"

        logger.debug(f"Scanning for providers in: {providers_path}")
        for subdir in providers_path.iterdir():
            if subdir.is_dir() and (subdir / "__init__.py").exists():
                provider_name = subdir.name
                try:
                    module_name = f"meikipop.ocr.providers.{provider_name}"
                    provider_module = importlib.import_module(module_name)
                    logger.debug(f"Found potential provider package: '{provider_name}'")

                    for _, obj_class in inspect.getmembers(provider_module, inspect.isclass):
                        if issubclass(obj_class,
                                      OcrProvider) and obj_class is not OcrProvider and not inspect.isabstract(
                            obj_class):
                            providers[obj_class.NAME] = obj_class
                            logger.debug(f" -> Discovered provider: '{obj_class.NAME}'")

                except ImportError as e:
                    logger.warning(f"Could not import or inspect provider '{provider_name}': {e}")
        return providers
