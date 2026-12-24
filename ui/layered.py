"""Windows drawn with per-pixel transparency (UpdateLayeredWindow): smooth edges, no box."""

from __future__ import annotations

import ctypes
import sys
import threading
import time

import numpy as np

if sys.platform == "win32":
    import ctypes.wintypes as wt

    class _Header(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("w", wt.LONG), ("h", wt.LONG), ("planes", wt.WORD),
                    ("bits", wt.WORD), ("compression", wt.DWORD), ("image", wt.DWORD),
                    ("xppm", wt.LONG), ("yppm", wt.LONG), ("used", wt.DWORD), ("important", wt.DWORD)]

    class _Blend(ctypes.Structure):
        _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte),
                    ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]

    _user32, _gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    _P = ctypes.c_void_p
    _gdi.CreateCompatibleDC.restype = _gdi.CreateDIBSection.restype = _gdi.SelectObject.restype = _P
    _gdi.CreateCompatibleDC.argtypes = _gdi.DeleteDC.argtypes = _gdi.DeleteObject.argtypes = [_P]
    _gdi.SelectObject.argtypes = [_P, _P]
    _gdi.CreateDIBSection.argtypes = [_P, _P, wt.UINT, ctypes.POINTER(_P), _P, wt.DWORD]
    _user32.UpdateLayeredWindow.argtypes = [wt.HWND, _P, _P, _P, _P, _P, wt.DWORD, _P, wt.DWORD]


def paint(hwnd: int, rgba) -> bool:
    """Give a layered window this picture (RGBA image or array), transparency included."""
    a = np.asarray(rgba).astype(np.uint16)
    alpha = a[..., 3:4]
    bgra = np.concatenate([a[..., 2::-1] * alpha // 255, alpha], axis=2).astype(np.uint8)
    h, w = bgra.shape[:2]
    dc = _gdi.CreateCompatibleDC(None)
    header = _Header(ctypes.sizeof(_Header), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)     # -h: top row first
    bits = _P()
    bitmap = _gdi.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, bgra.tobytes(), w * h * 4)
    old = _gdi.SelectObject(dc, bitmap)
    size, origin, blend = wt.SIZE(w, h), wt.POINT(0, 0), _Blend(0, 0, 255, 1)
    ok = _user32.UpdateLayeredWindow(hwnd, None, None, ctypes.byref(size), dc, ctypes.byref(origin),
                                     0, ctypes.byref(blend), 2)
    _gdi.SelectObject(dc, old)
    _gdi.DeleteObject(bitmap)
    _gdi.DeleteDC(dc)
    return bool(ok)


def rounded_box(width: int, height: int, radius: int, color=(11, 11, 13), line: int = 34):
    """A solid box with big smooth corners and a hairline edge (so it shows on black too)."""
    from PIL import Image, ImageDraw

    k, r = 4, min(radius, width // 2, height // 2)
    c = r + 2                                     # only the corners need the slow, smooth drawing
    big = Image.new("RGBA", (2 * c * k, 2 * c * k), (*color, 0))
    ImageDraw.Draw(big).rounded_rectangle([0, 0, 2 * c * k - 1, 2 * c * k - 1], r * k,
                                          fill=(*color, 255), outline=(line, line, line + 4, 255), width=k)
    corner = big.resize((2 * c, 2 * c), Image.LANCZOS)
    im = Image.new("RGBA", (width, height), (*color, 255))
    ImageDraw.Draw(im).rectangle([0, 0, width - 1, height - 1], outline=(line, line, line + 4, 255))
    for x, sx in ((0, 0), (width - c, c)):
        for y, sy in ((0, 0), (height - c, c)):
            im.paste(corner.crop((sx, sy, sx + c, sy + c)), (x, y))
    return im


class Backdrop:
    """A rounded black box that sits behind one of our web windows. The web window is a plain
    square; the box around it is what gives it big smooth corners."""

    def __init__(self, scale: float, radius: int = 20, margin: int = 8) -> None:
        self.radius, self.margin = round(radius * scale), round(margin * scale)
        self.hwnd: int | None = None
        self._size: tuple[int, int] | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        if sys.platform == "win32":
            ready = threading.Event()
            threading.Thread(target=self._run, args=(ready,), daemon=True).start()
            ready.wait(5)

    def show(self, x: int, y: int, width: int, height: int) -> None:
        """Around a web window that's about to be at x, y (it goes on top of this)."""
        from ui import win32

        if not self.hwnd:
            return
        m = self.margin
        size = (width + 2 * m, height + 2 * m)
        if size != self._size:
            paint(self.hwnd, rounded_box(*size, self.radius))
            self._size = size
        win32.show_at(self.hwnd, x - m, y - m)

    def hide(self) -> None:
        from ui import win32

        win32.park(self.hwnd)

    def set_capture_hidden(self, hidden: bool) -> None:
        from ui import win32

        win32.set_capture_hidden(self.hwnd, hidden)

    def stop(self) -> None:
        self._stop.set()

    def _run(self, ready: threading.Event) -> None:
        from ui import win32

        user32 = ctypes.WinDLL("user32")
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + \
            [ctypes.c_int] * 4 + [wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        style = (win32.WS_EX_LAYERED | win32.WS_EX_TRANSPARENT | win32.WS_EX_TOOLWINDOW
                 | win32.WS_EX_NOACTIVATE | 0x8)
        hwnd = user32.CreateWindowExW(style, "STATIC", "Airspace box", 0x80000000,
                                      win32.PARK, win32.PARK, 10, 10, None, None, None, None)
        if hwnd:
            user32.ShowWindow(wt.HWND(hwnd), 4)
        self.hwnd = hwnd
        ready.set()
        msg = wt.MSG()
        while hwnd and not self._stop.is_set():
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.03)
        if hwnd:
            user32.DestroyWindow(wt.HWND(hwnd))
        self.hwnd = None
