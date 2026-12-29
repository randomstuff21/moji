# meikipop/utils/full_speed.py
"""Windows runs programs in the background on the slow, power-saving cores of newer processors. Moji is always in the background
while it translates a game, and one look at the screen then took 0.18 s instead of 0.04 s. This asks for the normal speed."""
import ctypes
import logging
import sys

logger = logging.getLogger(__name__)

POWER_THROTTLING, EXECUTION_SPEED, ABOVE_NORMAL = 4, 1, 1


class _State(ctypes.Structure):
    _fields_ = [("version", ctypes.c_ulong), ("decided", ctypes.c_ulong), ("throttled", ctypes.c_ulong)]


def ask(on=True, process=None) -> bool:
    """For Moji's own process, or for one that it started: they don't get it from Moji. `process` is its handle. `on=False` leaves the decision to Windows again. Returns whether Windows agreed."""
    if sys.platform != "win32":
        return False
    try:
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        state = _State(1, EXECUTION_SPEED if on else 0, 0)
        return bool(kernel.SetProcessInformation(process or kernel.GetCurrentProcess(), POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)))
    except (OSError, AttributeError):  # older than Windows 10 1709
        logger.debug("Windows can't be asked for full speed", exc_info=True)
        return False


def this_thread_first():
    """This thread gets its turn a little before the other ones: it does little, but at once."""
    if sys.platform == "win32":
        try:
            kernel = ctypes.WinDLL("kernel32")
            kernel.GetCurrentThread.restype = ctypes.c_void_p
            kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            kernel.SetThreadPriority(kernel.GetCurrentThread(), ABOVE_NORMAL)
        except (OSError, AttributeError):
            logger.debug("The priority can't be changed", exc_info=True)
