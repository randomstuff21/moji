# meikipop/utils/logger.py
import logging
import os
import sys

from meikipop.config.config import APP_NAME

TRACE_LEVEL_NUM = 5
logging.addLevelName(TRACE_LEVEL_NUM, "TRACE")


def trace(self, message, *args, **kws):
    if self.isEnabledFor(TRACE_LEVEL_NUM):
        self._log(TRACE_LEVEL_NUM, message, args, **kws)


logging.Logger.trace = trace

def _keep_own_output(stream):
    """Give Moji's own output a private copy of the console.

    OCR providers mute their native library by redirecting the process-wide outputs 1 and 2 for a
    moment. Without a private copy, anything Moji prints meanwhile is lost, and in a real Windows
    console it even raises an error that closes the app."""
    try:
        return open(os.dup(stream.fileno()), "w", encoding=stream.encoding, errors=stream.errors,
                    buffering=1)
    except (AttributeError, OSError, ValueError):  # there is no console, as in a windowed build
        return stream


def setup_logging():
    sys.stdout = _keep_own_output(sys.stdout)
    sys.stderr = _keep_own_output(sys.stderr)

    log_formatter = logging.Formatter(
        f"%(asctime)s - [%(levelname)-5s] - [{APP_NAME}] - %(message)s",
        datefmt='%H:%M:%S'
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(log_formatter)

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)  # logging.INFO or TRACE_LEVEL_NUM

    if logger.hasHandlers():
        logger.handlers.clear()
    logger.addHandler(handler)