# meikipop/main.py
# First of all, so errors while loading the rest of Moji are saved too
from meikipop.utils.logger import LogFile, setup_logging, start_log_file

start_log_file()

import argparse
import logging
import signal
import sys
import threading

from PyQt6.QtCore import qInstallMessageHandler
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import APP_NAME, APP_VERSION, config
from meikipop.dictionary.lookup import DICT_PATH, Lookup
from meikipop.gui.control_bar import ControlBar
from meikipop.gui.guide import show_on_first_start
from meikipop.gui.dictionary_setup import ensure_dictionary
from meikipop.gui.input import InputLoop
from meikipop.gui.popup import Popup
from meikipop.gui.tray import TrayIcon
from meikipop.ocr.hit_scan import HitScanner
from meikipop.ocr.ocr import OcrProcessor
from meikipop.screenshot.screenmanager import ScreenManager
from meikipop.utils.downloads import moji_files, remove_pending
from meikipop.utils.lastest_queue import LatestValueQueue
from meikipop.utils.paths import paths
from meikipop.translate.worker import TranslateWorker
from meikipop.gui.translate_overlay import TranslateController


def qt_message_handler(mode, context, message):
    # Check if the message is the specific warning we want to suppress.
    if "QWindowsWindow::setGeometry" in message and "Unable to set geometry" in message:
        return  # Silently ignore this specific warning.
    if original_handler:
        original_handler(mode, context, message)

# This global variable will hold the original message handler.
original_handler = None


class SharedState:
    def __init__(self):
        self.running = True

        # events and queues
        self.screenshot_trigger_event = threading.Event()
        self.ocr_queue = LatestValueQueue()
        self.hit_scan_queue = LatestValueQueue()
        self.lookup_queue = LatestValueQueue()

        # screen lock - used by screen manager and popup
        self.screen_lock = threading.RLock()


def run_gui():
    # Python's threads take turns, and one that waits for its turn is a page that comes up later: up to 24 of them talk to
    # the offline translator while the screen is being followed
    sys.setswitchinterval(float(__import__("os").environ.get("MOJI_SWITCH", "0.0005")))
    setup_logging()
    if config.remove_at_next_start:
        remove_pending(moji_files())  # before anything uses them
    shared_state = SharedState()

    global original_handler
    original_handler = qInstallMessageHandler(qt_message_handler)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(paths.get_resource_path("icon.ico")))  # for every window that has none of its own
    app.setStyle("Fusion")  # consistent base for Moji's own styled windows

    if not ensure_dictionary(DICT_PATH):
        sys.exit(0)  # the user chose to close Moji

    input_loop = InputLoop(shared_state)
    popup_window = Popup(shared_state, input_loop)

    screen_manager = ScreenManager(shared_state, input_loop)  # trigger region selection
    lookup = Lookup(shared_state, popup_window)  # load dictionary

    ocr_processor = OcrProcessor(shared_state, screen_manager)
    hit_scanner = HitScanner(shared_state, input_loop, screen_manager)
    translate_worker = TranslateWorker(shared_state, ocr_processor)
    translate_controller = TranslateController(translate_worker, shared_state)
    tray_icon = TrayIcon(screen_manager, ocr_processor, popup_window, input_loop, lookup, translate_controller)
    control_bar = ControlBar(translate_controller, screen_manager, tray_icon)
    input_loop.on_peek = translate_controller.peek_changed.emit
    popup_window.is_blocked = control_bar.is_under_mouse
    show_on_first_start(translate_controller)
    ocr_processor.signals.status.connect(translate_controller.show_status)
    ocr_processor.signals.status.connect(tray_icon.show_status)

    for t in [lookup, hit_scanner, ocr_processor, screen_manager, input_loop, translate_worker]:
        t.start()

    ready_message = f"""
    --------------------------------------------------
    {APP_NAME}.{APP_VERSION} is running in the background.

      - To configure or change scan area: Right-click the icon in your system tray.
      - To exit: Press Ctrl+C in this terminal.

    --------------------------------------------------
    """
    if isinstance(sys.stdout, LogFile):  # there is no terminal to press Ctrl+C in
        logging.getLogger(__name__).info(f"{APP_NAME} {APP_VERSION} is running.")
    else:
        print(ready_message)

    def signal_handler(sig, frame):
        QApplication.quit()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    exit_code = app.exec()

    shared_state.running = False
    ocr_processor.cancel_loading()
    shared_state.screenshot_trigger_event.set()
    shared_state.ocr_queue.put(None)
    shared_state.hit_scan_queue.trigger()
    shared_state.lookup_queue.put(None)
    sys.exit(exit_code)


def main():
    parser = argparse.ArgumentParser(
        prog="moji",
        description="Universal Japanese OCR popup dictionary"
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    subparsers.add_parser("build-dict", help="Build the dictionary from source files")

    import_html_parser = subparsers.add_parser("import-yomitan-dict-html", help="Import Yomitan dictionary (HTML format)")
    import_html_parser.add_argument("dictionary_files", nargs='+', help="Path(s) to the dictionary zip file(s)")

    import_text_parser = subparsers.add_parser("import-yomitan-dict-text", help="Import Yomitan dictionary (text format)")
    import_text_parser.add_argument("dictionary_files", nargs='+', help="Path(s) to the dictionary zip file(s)")

    remove_parser = subparsers.add_parser("remove-everything",
                                          help="Uninstall: delete all downloads, settings and API keys")
    remove_parser.add_argument("--wait-for", type=int, help=argparse.SUPPRESS)  # the Moji that is closing

    check_parser = subparsers.add_parser("check-offline-translator",
                                         help="Download, start and time the offline translator (about 3.3 GB)")
    check_parser.add_argument("result_file", help="Where to save the results (JSON)")

    args = parser.parse_args()

    if args.command == "build-dict":
        from meikipop.scripts.build_dictionary import main as build_main
        build_main()
    elif args.command == "import-yomitan-dict-html":
        from meikipop.scripts.import_yomitan_dict_html import main as import_html_main
        import_html_main([*args.dictionary_files])
    elif args.command == "import-yomitan-dict-text":
        from meikipop.scripts.import_yomitan_dict_text import main as import_text_main
        import_text_main([*args.dictionary_files])
    elif args.command == "remove-everything":
        from meikipop.gui.uninstall import run as remove_everything
        setup_logging()
        remove_everything(args.wait_for)
    elif args.command == "check-offline-translator":
        from meikipop.translate.offline_check import run as check_offline_translator
        setup_logging()
        sys.exit(0 if check_offline_translator(args.result_file) else 1)
    else:
        run_gui()


if __name__ == "__main__":
    main()