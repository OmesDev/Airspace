"""A soft ring around your mouse pointer while the AI is using it.

One small see-through window that follows the pointer. Clicks go straight through it, it
never takes focus, and it's hidden from screenshots along with the rest of Airspace.
Drawn with per-pixel transparency (UpdateLayeredWindow) so the edges are smooth.
"""

from __future__ import annotations

import sys
import threading
import time

from PIL import Image, ImageDraw, ImageFilter

SIZE = 60               # logical pixels, including the glow
RADIUS = 19             # of the ring itself: clear of the pointer in the middle
COLOR = (74, 163, 255)  # the blue of the bar's icon
ARROW = (5, 8)          # from the pointer's tip to the middle of the arrow
LINGER = 0.8            # stays this long after the last action, so quick clicks are visible
FRAME = 1 / 90

_WIN = sys.platform == "win32"


def draw_ring(size: int) -> Image.Image:
    """RGBA picture of the ring; the middle is fully see-through."""
    big = size * 4      # drawn large and shrunk, for smooth edges
    c, r = big / 2, RADIUS / SIZE * big

    def ring(width: float, color) -> Image.Image:
        im = Image.new("RGBA", (big, big), (*color, 0))
        w = width / SIZE * big
        ImageDraw.Draw(im).ellipse([c - r - w / 2, c - r - w / 2, c + r + w / 2, c + r + w / 2],
                                   outline=(*color, 255), width=round(w))
        return im

    glow = ring(5, COLOR).filter(ImageFilter.GaussianBlur(big / 26))
    out = Image.alpha_composite(glow, ring(4, (12, 50, 110)))      # dark edge: shows on white too
    out = Image.alpha_composite(out, ring(2.6, COLOR))
    return out.resize((size, size), Image.LANCZOS)


class CursorRing:
    def __init__(self, scale: float = 1.0) -> None:
        self.size = round(SIZE * scale)
        self.offset = tuple(round(n * scale) - self.size // 2 for n in ARROW)
        self.hwnd: int | None = None
        self._active = False
        self._until = 0.0
        self._hidden_from_capture = True
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- called from any thread ----------------------------------------------------
    def start(self) -> None:
        if _WIN and self._thread is None:
            ready = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
            self._thread.start()
            ready.wait(5)

    def set_active(self, on: bool) -> None:
        """On while the AI is doing something."""
        if self._active and not on:
            self.pulse()
        self._active = on

    def pulse(self) -> None:
        self._until = time.monotonic() + LINGER

    def set_capture_hidden(self, hidden: bool) -> None:
        self._hidden_from_capture = hidden
        if self.hwnd:
            from ui import win32

            win32.set_capture_hidden(self.hwnd, hidden)

    def stop(self) -> None:
        self._stop.set()

    @property
    def wanted(self) -> bool:
        return self._active or time.monotonic() < self._until

    # -- the ring's own thread (a window belongs to the thread that made it) -----------
    def _run(self, ready: threading.Event) -> None:
        import ctypes
        import ctypes.wintypes as wt

        from ui import win32
        from ui.layered import paint

        user32 = ctypes.WinDLL("user32")
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + \
            [ctypes.c_int] * 4 + [wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        style = (win32.WS_EX_LAYERED | win32.WS_EX_TRANSPARENT | win32.WS_EX_TOOLWINDOW
                 | win32.WS_EX_NOACTIVATE | 0x8)                          # 0x8: always on top
        hwnd = user32.CreateWindowExW(style, "STATIC", "Airspace pointer", 0x80000000,
                                      win32.PARK, win32.PARK, self.size, self.size,
                                      None, None, None, None)
        if not hwnd:
            ready.set()
            return
        paint(hwnd, draw_ring(self.size))
        self.hwnd = hwnd
        win32.set_capture_hidden(hwnd, self._hidden_from_capture)
        ready.set()
        msg, shown, last = wt.MSG(), False, None
        while not self._stop.is_set():
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(msg))
            if self.wanted:
                x, y = win32.cursor_pos()
                if not shown or (x, y) != last:
                    win32.show_at(hwnd, x + self.offset[0], y + self.offset[1])
                    if not shown:
                        user32.ShowWindow(wt.HWND(hwnd), 4)               # without taking focus
                    shown, last = True, (x, y)
                time.sleep(FRAME)
            else:
                if shown:
                    user32.ShowWindow(wt.HWND(hwnd), 0)
                    shown = False
                time.sleep(0.03)
        user32.DestroyWindow(wt.HWND(hwnd))
        self.hwnd = None
