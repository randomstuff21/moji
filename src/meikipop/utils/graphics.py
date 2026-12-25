# meikipop/utils/graphics.py
"""How much memory the graphics card has, to recommend settings that fit this PC."""
import ctypes
import logging
import sys
import uuid
from functools import lru_cache

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def graphics_memory() -> int:
    """The biggest graphics card's own memory in bytes, as Windows reports it. 0 if unknown."""
    if sys.platform != "win32":
        return 0
    try:
        return max(_windows_cards(), default=0)
    except Exception as e:
        logger.warning(f"Could not find out how much graphics memory this PC has: {e}")
        return 0


def on_battery() -> bool:
    if sys.platform != "win32":
        return False
    status = (ctypes.c_ubyte * 12)()  # SYSTEM_POWER_STATUS: the first byte is 0 without a power cable
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(status)) and status[0] == 0


def _windows_cards():
    from ctypes import wintypes

    class Description(ctypes.Structure):  # DXGI_ADAPTER_DESC
        _fields_ = [("name", wintypes.WCHAR * 128), ("vendor", wintypes.UINT), ("device", wintypes.UINT),
                    ("subsystem", wintypes.UINT), ("revision", wintypes.UINT), ("own_memory", ctypes.c_size_t),
                    ("reserved_memory", ctypes.c_size_t), ("shared_memory", ctypes.c_size_t),
                    ("id", ctypes.c_int64)]

    def call(thing, index, *args):
        """Windows' graphics objects are lists of functions, called by their position."""
        functions = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kind = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *(type(a) for a in args))
        return kind(functions[index])(thing, *args)

    release, enum_adapters, get_description = 2, 7, 8
    interface = (ctypes.c_ubyte * 16).from_buffer_copy(
        uuid.UUID("7b7166ec-21c7-44ae-b21a-c9ae321ae369").bytes_le)  # IDXGIFactory
    factory = ctypes.c_void_p()
    if ctypes.WinDLL("dxgi").CreateDXGIFactory(ctypes.byref(interface), ctypes.byref(factory)) < 0:
        raise OSError("DXGI isn't available")
    sizes = []
    try:
        while True:
            card = ctypes.c_void_p()
            if call(factory, enum_adapters, wintypes.UINT(len(sizes)), ctypes.pointer(card)) != 0:
                return sizes
            description = Description()
            call(card, get_description, ctypes.pointer(description))
            call(card, release)
            sizes.append(description.own_memory)
    finally:
        call(factory, release)
