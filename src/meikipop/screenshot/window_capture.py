# meikipop/screenshot/window_capture.py
"""Takes pictures of one window by itself, also while other windows lie on top of it (Windows Graphics Capture).

What covers a game never gets into these pictures, and neither do Moji's own translations. Nothing touches the window or its
program: Windows already has its picture to put it on the screen, and hands out a copy. Windows 10 version 1903 or newer.

Written with ctypes only, so nothing has to be installed. The numbers after `_call` are the places of the functions in
Windows' own interfaces."""
import ctypes
import logging
import sys
import time
import uuid

import numpy as np

logger = logging.getLogger(__name__)

BGRA = 87               # DXGI_FORMAT_B8G8R8A8_UNORM
BUFFERS = 3             # pictures that Windows keeps ready. When all are full, it doesn't add newer ones
STALE = 0.025           # a picture that is this old isn't the newest one, if there was no room for that


class Shot:
    """One picture, with the same names as a screenshot from mss. `taken_at` counts like time.perf_counter()."""

    def __init__(self, raw: bytes, width: int, height: int, taken_at: float):
        self.raw, self.width, self.height, self.taken_at = raw, width, height, taken_at

    bgra = property(lambda self: self.raw)
    size = property(lambda self: (self.width, self.height))


class Failed(Exception):
    """This window or this Windows can't be read that way."""


class _Size(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int32), ("height", ctypes.c_int32)]


class _Texture(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in ("width", "height", "mips", "array", "format", "samples", "quality",
                                               "usage", "bind", "access", "misc")]


class _Mapped(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("row", ctypes.c_uint32), ("depth", ctypes.c_uint32)]


class _Box(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in ("left", "top", "front", "right", "bottom", "back")]


def _guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


ITEM_INTEROP, ITEM = _guid("3628e81b-3cac-4c60-b7f4-23ce0e0c3356"), _guid("79c3f95b-31f7-4ec2-a464-632ef5d30760")
POOL_STATICS = _guid("589b103f-6bbc-5df5-a991-02e28b3b66d5")
DEVICE_RT, DXGI_DEVICE = _guid("a37624ab-8d5f-4650-9d3e-9eae3d9bc670"), _guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c")
DXGI_ACCESS, TEXTURE = _guid("a9b3d012-3df2-4ee3-b8d1-8695f457d3c1"), _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")
SESSION_CURSOR, SESSION_BORDER = _guid("2c39ae40-7d2e-5044-804e-8b6799d4cf9e"), _guid("f2cdd966-22ae-5ea1-9596-3a289344c3be")
SESSION_INTERVAL = _guid("67c0ea62-1f85-5061-925a-239be0ac09cb")
MULTITHREAD, CLOSABLE = _guid("9b7e4e00-342c-4106-a19f-4f2704f689f0"), _guid("30d5a829-7fa4-4026-83bb-d75bae4ea99e")


def _call(this, number, *args, types=()):
    """Calls a function of a Windows object. Raises Failed if Windows reports an error."""
    table = ctypes.cast(this, ctypes.POINTER(ctypes.c_void_p))[0]
    function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(
        ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p))[number])
    result = function(this, *args)
    if result < 0:
        raise Failed(f"Windows error {result & 0xffffffff:#010x}")
    return result


def _call_void(this, number, *args, types=()):
    table = ctypes.cast(this, ctypes.POINTER(ctypes.c_void_p))[0]
    ctypes.WINFUNCTYPE(None, ctypes.c_void_p, *types)(ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p))[number])(this, *args)


P, U32, I32 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32


def _as(this, guid):
    """The same object seen as another interface."""
    out = P()
    _call(this, 0, ctypes.byref(guid), ctypes.byref(out), types=(P, P))
    return out


def _release(*objects):
    for this in objects:
        if this:
            table = ctypes.cast(this, ctypes.POINTER(P))[0]
            ctypes.WINFUNCTYPE(U32, P)(ctypes.cast(table, ctypes.POINTER(P))[2])(this)


def _factory(name, guid):
    base = ctypes.WinDLL("combase")
    text, out = P(), P()
    base.WindowsCreateString(ctypes.c_wchar_p(name), len(name), ctypes.byref(text))
    try:
        result = base.RoGetActivationFactory(text, ctypes.byref(guid), ctypes.byref(out))
    finally:
        base.WindowsDeleteString(text)
    if result < 0:
        raise Failed(f"{name}: {result & 0xffffffff:#010x}")
    return out


class Capture:
    """Pictures of one window, or of a whole monitor. Use it from one thread."""

    def __init__(self, window=None, monitor=None, buffers=BUFFERS, every=0.0):
        """`every`: seconds between two pictures at least, where Windows can do that. 0: each one that is drawn."""
        if sys.platform != "win32":
            raise Failed("only on Windows")
        self._made, self._staging, self._staging_size = [], None, None
        self._pool = self._session = None
        self.closed, self.count = False, 0
        try:
            ctypes.WinDLL("combase").RoInitialize(1)  # fine if this thread did it already
            device, context = P(), P()
            result = ctypes.WinDLL("d3d11").D3D11CreateDevice(None, 1, None, 0x20, None, 0, 7, ctypes.byref(device), None, ctypes.byref(context))
            if result < 0:
                raise Failed(f"no graphics device: {result & 0xffffffff:#010x}")
            self._device, self._context = self._keep(device), self._keep(context)
            locks = _as(device, MULTITHREAD)
            _call(locks, 5, 1, types=(I32,))  # Windows draws into the pictures from another thread
            _release(locks)
            dxgi, inspectable = _as(device, DXGI_DEVICE), P()
            result = ctypes.WinDLL("d3d11").CreateDirect3D11DeviceFromDXGIDevice(dxgi, ctypes.byref(inspectable))
            _release(dxgi)
            if result < 0:
                raise Failed(f"no graphics device: {result & 0xffffffff:#010x}")
            self._device_rt = self._keep(_as(inspectable, DEVICE_RT))
            _release(inspectable)
            interop, item = _factory("Windows.Graphics.Capture.GraphicsCaptureItem", ITEM_INTEROP), P()
            try:
                _call(interop, 4 if monitor else 3, monitor or window, ctypes.byref(ITEM), ctypes.byref(item), types=(P, P, P))
            finally:
                _release(interop)
            self._item, size = self._keep(item), _Size()
            _call(item, 7, ctypes.byref(size), types=(P,))
            self._size = size.width, size.height
            statics, pool = _factory("Windows.Graphics.Capture.Direct3D11CaptureFramePool", POOL_STATICS), P()
            self._buffers = buffers
            try:
                _call(statics, 6, self._device_rt, BGRA, buffers, _Size(*self._size), ctypes.byref(pool), types=(P, I32, I32, _Size, P))
            finally:
                _release(statics)
            self._pool, session = self._keep(pool), P()
            _call(pool, 10, item, ctypes.byref(session), types=(P, P))
            self._session = self._keep(session)
            for guid, number, value, kind in ((SESSION_CURSOR, 7, 0, ctypes.c_ubyte), (SESSION_BORDER, 7, 0, ctypes.c_ubyte),
                                              (SESSION_INTERVAL, 7, round(every * 1e7), ctypes.c_int64)):
                try:  # older versions of Windows show a thin yellow border instead
                    if guid is not SESSION_INTERVAL or every:
                        part = _as(session, guid)
                        _call(part, number, value, types=(kind,))
                        _release(part)
                except Failed:
                    logger.debug("This Windows has no setting %d for capturing a window", number)
            _call(session, 6)
        except (Failed, OSError, AttributeError) as e:
            self.close()
            raise e if isinstance(e, Failed) else Failed(str(e))

    def _keep(self, this):
        self._made.append(this)
        return this

    def close(self):
        """Stops capturing. Can be called twice."""
        self.closed = True
        for this in (self._session, self._pool):
            try:
                if this:
                    part = _as(this, CLOSABLE)
                    _call(part, 6)
                    _release(part)
            except Failed:
                pass
        self._session = self._pool = None
        _release(self._staging, *self._made[::-1])
        self._staging, self._made = None, []

    def _next(self):
        frame = P()
        _call(self._pool, 7, ctypes.byref(frame), types=(P,))
        return frame

    @staticmethod
    def _done(frame):
        part = _as(frame, CLOSABLE)
        _call(part, 6)
        _release(part, frame)

    def latest(self, rect=None):
        """The newest picture as a Shot, or None if nothing was drawn since the last one. `rect`: only this part of it, as
        (left, top, right, bottom) or a function that gets the size of the picture and returns that."""
        frame, taken, until = None, 0, 0.0
        while True:
            newer = self._next()
            if newer:
                if frame:
                    self._done(frame)
                frame, taken = newer, taken + 1
                self.count += 1
            elif taken >= self._buffers and time.perf_counter() < (until := until or time.perf_counter() + STALE):
                if time.perf_counter() - self._moment(frame) < STALE:
                    break
                time.sleep(0.001)  # there was no room for newer ones until now, so the next one comes at once
            else:
                break
        return self._read(frame, rect) if frame else None

    @staticmethod
    def _moment(frame) -> float:
        moment = ctypes.c_int64()
        _call(frame, 7, ctypes.byref(moment), types=(P,))
        return moment.value / 1e7

    def each(self, rect=None):
        """Every picture since the last time, the oldest first. For recordings."""
        while frame := self._next():
            self.count += 1
            shot = self._read(frame, rect)
            if shot:
                yield shot

    def _read(self, frame, rect):
        try:
            moment, size = ctypes.c_int64(), _Size()
            _call(frame, 7, ctypes.byref(moment), types=(P,))
            _call(frame, 8, ctypes.byref(size), types=(P,))
            now = size.width, size.height
            if now != self._size and min(now) > 0:  # the window has another size now. The next picture fits again
                old, self._size = self._size, now
                self._done(frame)
                frame = None
                _call(self._pool, 6, self._device_rt, BGRA, self._buffers, _Size(*now), types=(P, I32, I32, _Size))
                return None
            x0, y0, x1, y1 = (rect(now) if callable(rect) else rect) or (0, 0, *now)
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(now[0], x1), min(now[1], y1)
            width, height = x1 - x0, y1 - y0
            if width <= 0 or height <= 0:
                return None
            surface = P()
            _call(frame, 6, ctypes.byref(surface), types=(P,))
            access, texture = _as(surface, DXGI_ACCESS), P()
            _call(access, 3, ctypes.byref(TEXTURE), ctypes.byref(texture), types=(P, P))
            try:
                if self._staging_size != (width, height):
                    _release(self._staging)
                    self._staging, self._staging_size = P(), (width, height)
                    about = _Texture(width, height, 1, 1, BGRA, 1, 0, 3, 0, 0x20000, 0)  # one that the processor can read
                    _call(self._device, 5, ctypes.byref(about), None, ctypes.byref(self._staging), types=(P, P, P))
                part = _Box(x0, y0, 0, x1, y1, 1)
                _call_void(self._context, 46, self._staging, 0, 0, 0, 0, texture, 0, ctypes.byref(part), types=(P, U32, U32, U32, U32, P, U32, P))
            finally:
                _release(texture, access, surface)
            mapped = _Mapped()
            _call(self._context, 14, self._staging, 0, 1, 0, ctypes.byref(mapped), types=(P, U32, U32, U32, P))
            try:
                rows = np.ctypeslib.as_array(ctypes.cast(mapped.data, ctypes.POINTER(ctypes.c_ubyte)), (height, mapped.row))
                raw = rows[:, :width * 4].tobytes()
            finally:
                _call_void(self._context, 15, self._staging, 0, types=(P, U32))
            return Shot(raw, width, height, moment.value / 1e7)
        finally:
            if frame:
                self._done(frame)

    def first(self, rect=None, seconds=1.0):
        """Waits for a picture: the first one takes a moment."""
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            shot = self.latest(rect)
            if shot:
                return shot
            time.sleep(0.005)
        return None
