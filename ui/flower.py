"""What you see of Airspace: a soft blue flower at the top of the screen, with a small pill
under it that says what's happening ("Listening", "Clicking Play") and a stop button.

Idle, it's only the flower. Point at it for the close button and the menu.

    click the flower     talk / send           drag it              move it
    click the words      type a request        ... or right-click   menu

Drawn here instead of in a web page because a web page can't have see-through edges.
"""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
from functools import lru_cache
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Sizes in logical pixels (multiplied by the display scale)
WIDTH, HEIGHT = 380, 106
CX, CY = WIDTH / 2, 37              # middle of the flower
RADIUS, PETAL, PETALS = 28.5, 2.9, 8
PILL_TOP, PILL_H, PILL_PAD = 66, 32, 14
BUTTON_R = 10
CLOSE_X, CLOSE_Y, CLOSE_R = CX + 31, 12, 9
TEXT_MAX = 260
FONT_SIZE = 14
HINT_SECONDS = 7                    # "Hold Ctrl+Alt to talk" shows this long after starting
HOVER_LINGER = 0.4
BUSY = ("thinking", "acting")

INK = (13, 37, 78)
# The Airspace mark: an aircraft from above (right half, on a 24x24 grid, nose up). It's drawn
# turned 45 degrees, flying up and to the right. The same shape is in ui/web/common.css.
PLANE = [(12, 1.6), (13.3, 3.6), (13.5, 8.8), (22, 14.6), (22, 16.6), (13.5, 14.2), (13.1, 18.7),
         (15.8, 20.8), (15.8, 22.2), (12, 21.2)]
PILL = (43, 43, 46, 240)


# ===== drawing ======================================================================
def draw_flower(size: int, scale: float, turn: float = 0.0, puff: float = 0.0) -> np.ndarray:
    """The flower alone, as a float RGBA array (0-1). turn: radians; puff: -1..1 breathing."""
    c = (size - 1) / 2
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    x, y = (x - c) / scale, (y - c) / scale
    r = np.hypot(x, y)
    # |cos| gives round petals with narrow notches between them, like a real scalloped edge
    lobe = np.abs(np.cos((np.arctan2(y, x) + turn) * PETALS / 2)) ** 0.75
    edge = RADIUS + 1.2 * puff - PETAL + 2 * PETAL * lobe
    d = r / edge
    inside = np.clip((edge - r) * scale + 0.5, 0, 1)

    def mix(a, b, t):
        t = np.clip(t, 0, 1)[..., None]
        t = t * t * (3 - 2 * t)
        return np.asarray(a, np.float32) * (1 - t) + b * t

    color = mix((52, 140, 250), np.asarray((112, 189, 255), np.float32), (d - 0.25) / 0.45)
    t = np.clip((d - 0.66) / 0.34, 0, 1)[..., None]
    color = color * (1 - t) + np.asarray((205, 235, 255), np.float32) * t
    color = np.clip(color + (np.clip(-y / RADIUS, -1, 1) * 12)[..., None], 0, 255)   # light from above
    glow = 0.30 * np.exp(-np.clip(r - edge, 0, None) / 2.6) * np.clip((RADIUS + 8.5 - r) / 3, 0, 1)
    alpha = inside + (1 - inside) * glow
    out = np.concatenate([color / 255, alpha[..., None]], axis=2)
    out[..., :3] = np.where(inside[..., None] > 0, out[..., :3], np.asarray((0.42, 0.72, 1.0), np.float32))
    return out.astype(np.float32)


def draw_mark(size: int, bars: tuple[float, ...] | None = None) -> np.ndarray:
    """Airspace's aircraft, or sound bars (heights 0-1) while it listens."""
    k = 4
    n = size * k
    im = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(im)
    u = n / 24
    if bars:
        w, gap = 2.6 * u, 1.7 * u
        x = (n - len(bars) * w - (len(bars) - 1) * gap) / 2
        for b in bars:
            h = (4 + 12 * b) * u
            d.rounded_rectangle([x, (n - h) / 2, x + w, (n + h) / 2], w / 2, fill=255)
            x += w + gap
    else:
        outline = PLANE + [(24 - x, y) for x, y in PLANE[::-1]]
        turn = math.sqrt(0.5)
        points = [((12 + (x - 12 - y + 12) * turn) * u, (12 + (x - 12 + y - 12) * turn) * u)
                  for x, y in outline]
        d.polygon(points, fill=255)
        r = 0.45 * u                                  # soft corners
        d.line(points + points[:1], fill=255, width=round(2 * r))
        for x, y in points:
            d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    return np.asarray(im.resize((size, size), Image.LANCZOS), np.float32) / 255


@lru_cache(maxsize=8)
def _font(px: int, cjk: bool):
    for name in (("msyh.ttc",) if cjk else ()) + ("seguisb.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default(px)


def fit_text(text: str, px: int, width: int) -> tuple[str, "ImageFont.FreeTypeFont", int]:
    """One line that fits the width: (text, font, its width)."""
    text = " ".join("".join(c for c in text if ord(c) < 0x1F000 and c.isprintable()).split())
    font = _font(px, any(0x2E80 <= ord(c) < 0xFB00 for c in text))
    if font.getlength(text) > width:
        while text and font.getlength(text + "\u2026") > width:
            text = text[:-1]
        text = text.rstrip() + "\u2026"
    return text, font, math.ceil(font.getlength(text))


@lru_cache(maxsize=32)
def draw_pill(text: str, button: str, scale: float, hot: str = "") -> Image.Image:
    """The pill: words plus a "stop" or "menu" button."""
    s = scale
    text, font, tw = fit_text(text, round(FONT_SIZE * s), round(TEXT_MAX * s))
    h, pad, br = round(PILL_H * s), round(PILL_PAD * s), BUTTON_R * s
    w = round(pad + tw + 9 * s + 2 * br + 6 * s)
    k = 4
    big = Image.new("RGBA", (w * k, h * k), (*PILL[:3], 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([0, 0, w * k - 1, h * k - 1], h * k / 2, fill=PILL,
                        outline=(255, 255, 255, 26), width=k)
    bx, by, r = (w - 6 * s - br) * k, h * k / 2, br * k
    if button == "stop":
        d.ellipse([bx - r, by - r, bx + r, by + r],
                  fill=(255, 255, 255, 255) if hot != "button" else (255, 205, 205, 255))
        q = 3.6 * s * k
        d.rounded_rectangle([bx - q, by - q, bx + q, by + q], 1.3 * s * k, fill=(20, 20, 22, 255))
    elif button == "menu":
        if hot == "button":
            d.ellipse([bx - r, by - r, bx + r, by + r], fill=(78, 78, 84, 255))
        for i in (-1, 0, 1):
            x, q = bx + i * 5 * s * k, 1.5 * s * k
            d.ellipse([x - q, by - q, x + q, by + q], fill=(215, 215, 220, 255))
    im = big.resize((w, h), Image.LANCZOS)
    ImageDraw.Draw(im).text((pad, h / 2 - 0.5 * s), text, font=font, fill=(245, 245, 247, 255), anchor="lm")
    return im


def draw_close(size: int, hot: bool) -> Image.Image:
    n = size * 4
    im = Image.new("RGBA", (n, n), (70, 70, 74, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, n - 1, n - 1], fill=(200, 60, 60, 255) if hot else (70, 70, 74, 250))
    a, b = n * 0.34, n * 0.66
    for line in ([a, a, b, b], [a, b, b, a]):
        d.line(line, fill=(240, 240, 240, 255), width=round(n * 0.085))
    return im.resize((size, size), Image.LANCZOS)


def _over(base: np.ndarray, top: np.ndarray, x: int, y: int, opacity: float = 1.0) -> None:
    """Lay a float RGBA picture over another, in place."""
    h, w = top.shape[:2]
    part = base[y:y + h, x:x + w]
    top = top[:part.shape[0], :part.shape[1]]
    a = top[..., 3:4] * opacity
    under = part[..., 3:4]
    out = a + under * (1 - a)
    part[..., :3] = np.where(out > 0, (top[..., :3] * a + part[..., :3] * under * (1 - a))
                             / np.maximum(out, 1e-6), 0)
    part[..., 3:4] = out


def _floats(im: Image.Image) -> np.ndarray:
    return np.asarray(im, np.float32) / 255


class Look:
    """Everything that decides what the flower looks like right now, and draws it."""

    def __init__(self, scale: float = 1.0) -> None:
        self.scale = scale
        self.state, self.status, self.mic, self.asking = "idle", "", False, False
        self.note = ""              # shown while nothing else is going on ("Downloading update 40%")
        self.idle_text = "Hold Ctrl+Alt to talk"
        self.hover, self.hot = False, ""
        self.hint_until = 0.0
        self.pill = 0.0             # 0 hidden .. 1 fully shown
        self.close = 0.0
        self.pill_w = 0             # as last drawn (pixels), for hit-testing
        self._last = ("", "")       # words and button, kept while the pill fades out
        self._turn, self._puff = 0.0, 0.0

    @property
    def busy(self) -> bool:
        return self.mic or self.state in BUSY

    def words(self, now: float) -> tuple[str, str]:
        """(caption, button) or ("", "") for no pill."""
        if self.asking:
            return "Waiting for you", "stop"
        if self.mic and self.state != "acting":
            return "Listening", "stop"
        if self.state == "acting":
            return self.status or "Working", "stop"
        if self.state == "thinking":
            return "Thinking", "stop"
        if self.state == "paused":
            return "Paused", "stop"
        if self.note:
            return self.note, "menu"
        if self.hover or now < self.hint_until:
            return self.idle_text, "menu"
        return "", ""

    def step(self, now: float, dt: float) -> bool:
        """Move the animation on. True if anything is still changing."""
        words = self.words(now)
        if words[0]:
            self._last = words
        ease = 1 - math.exp(-dt * 16)
        moving = False
        for name, target in (("pill", 1.0 if words[0] else 0.0), ("close", 1.0 if self.hover else 0.0)):
            value = getattr(self, name)
            if value != target:
                value += (target - value) * ease
                setattr(self, name, target if abs(value - target) < 0.01 else value)
                moving = True
        speed = {"thinking": 1.5, "acting": 0.9}.get(self.state, 0.35 if self.mic else 0.0)
        self._turn += dt * speed
        self._puff = (0.55 * math.sin(now * 5.2) + 0.45 * math.sin(now * 8.3) if self.mic
                      else 0.8 * math.sin(now * 3.4) if self.state in BUSY else 0.0)
        return moving or self.busy

    def draw(self, now: float) -> np.ndarray:
        s = self.scale
        out = np.zeros((round(HEIGHT * s), round(WIDTH * s), 4), np.float32)
        if self.pill > 0:
            im = draw_pill(*self._last, s, self.hot if self.hot == "button" else "")
            self.pill_w = im.width
            drop = round((1 - self.pill) * -9 * s)          # slides out from behind the flower
            _over(out, _floats(im), round(CX * s - im.width / 2), round(PILL_TOP * s) + drop, self.pill)
        size = round(2 * (RADIUS + 8.5) * s)
        f = draw_flower(size, s, self._turn, self._puff)
        m = round(25 * s)
        bars = None
        if self.mic:
            bars = tuple(0.5 + 0.5 * math.sin(now * 7 + i * 1.3) * math.cos(now * 2.6 + i) for i in range(5))
        mark = draw_mark(m, bars)
        at = (size - m) // 2
        ink = np.concatenate([np.broadcast_to(np.float32(INK) / 255, (m, m, 3)), mark[..., None] * 0.92], axis=2)
        _over(f, ink, at, at)
        _over(out, f, round(CX * s - size / 2), round(CY * s - size / 2))
        if self.close > 0:
            c = round(2 * CLOSE_R * s)
            _over(out, _floats(draw_close(c, self.hot == "close")),
                  round((CLOSE_X - CLOSE_R) * s), round((CLOSE_Y - CLOSE_R) * s), self.close)
        return (out * 255 + 0.5).astype(np.uint8)

    def hit(self, x: float, y: float) -> str:
        """What's at a point in the window (pixels): close | flower | button | words | ''."""
        x, y = x / self.scale, y / self.scale
        if self.close > 0.3 and math.hypot(x - CLOSE_X, y - CLOSE_Y) <= CLOSE_R + 2:
            return "close"
        if math.hypot(x - CX, y - CY) <= RADIUS + PETAL:
            return "flower"
        half = self.pill_w / self.scale / 2
        if self.pill > 0.5 and abs(x - CX) <= half and PILL_TOP <= y <= PILL_TOP + PILL_H:
            return "button" if x > CX + half - 2 * BUTTON_R - 10 else "words"
        return ""


# ===== the window ====================================================================
class Flower:
    """on(name) is called, on its own thread, with: talk | type | menu | stop | quit | moved."""

    def __init__(self, scale: float, on: Callable[[str], None]) -> None:
        self.look = Look(scale)
        self.on = on
        self.hwnd: int | None = None
        self._size = (round(WIDTH * scale), round(HEIGHT * scale))
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._calls: queue.Queue = queue.Queue()
        self._through_until = 0.0
        self._pressed: tuple | None = None
        self._dragged = False
        self._tracking = False
        self._left_at = 0.0
        self._capture_hidden = True

    # -- from any thread -------------------------------------------------------------
    def start(self, x: int | None = None, y: int = 2) -> None:
        if sys.platform != "win32":
            return
        self.look.hint_until = time.monotonic() + HINT_SECONDS
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready, x, y), daemon=True).start()
        threading.Thread(target=self._run_calls, daemon=True).start()
        ready.wait(5)

    def set(self, **changes) -> None:
        """state, status, mic, asking, idle_text, note"""
        for name, value in changes.items():
            setattr(self.look, name, value)
        self._wake.set()

    def set_capture_hidden(self, hidden: bool) -> None:
        self._capture_hidden = hidden
        if self.hwnd:
            from ui import win32

            win32.set_capture_hidden(self.hwnd, hidden)

    def anchor(self) -> tuple[int, int] | None:
        """Where things under it go: (centre x, top y), in screen pixels."""
        from ui import win32

        r = win32.window_rect(self.hwnd) if self.hwnd else None
        if not r:
            return None
        return (r[0] + r[2]) // 2, r[1] + round((PILL_TOP + PILL_H + 8) * self.look.scale)

    def let_through(self, x: int, y: int, seconds: float = 1.2) -> None:
        """The AI is about to click here. If that's under the flower, let the click pass
        through to the app beneath instead of taking it."""
        from ui import win32

        r = win32.window_rect(self.hwnd) if self.hwnd else None
        if r and r[0] <= x < r[2] and r[1] <= y < r[3]:
            self._through_until = time.monotonic() + seconds
            win32.set_click_through(self.hwnd, True)
            self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._calls.put(None)
        self._wake.set()

    def _run_calls(self) -> None:
        while (name := self._calls.get()) is not None:
            try:
                self.on(name)
            except Exception as exc:
                print(f"[flower] {name}: {exc}")

    # -- its own thread -----------------------------------------------------------------
    def _run(self, ready: threading.Event, x: int | None, y: int) -> None:
        import ctypes
        import ctypes.wintypes as wt

        from ui import win32
        from ui.layered import paint

        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        LRESULT = ctypes.c_ssize_t
        PROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.LoadCursorW.argtypes, user32.LoadCursorW.restype = [wt.HINSTANCE, wt.LPVOID], wt.HANDLE
        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wt.HMODULE
        user32.CreateWindowExW.restype = wt.HWND
        user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + \
            [ctypes.c_int] * 4 + [wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]

        class Track(ctypes.Structure):
            _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("hwnd", wt.HWND), ("ms", wt.DWORD)]

        class WindowClass(ctypes.Structure):
            _fields_ = [("size", wt.UINT), ("style", wt.UINT), ("proc", PROC), ("a", ctypes.c_int),
                        ("b", ctypes.c_int), ("instance", wt.HINSTANCE), ("icon", wt.HANDLE),
                        ("cursor", wt.HANDLE), ("brush", wt.HANDLE), ("menu", wt.LPCWSTR),
                        ("name", wt.LPCWSTR), ("small", wt.HANDLE)]

        def proc(hwnd, msg, wp, lp):
            if msg == 0x21:                                      # WM_MOUSEACTIVATE
                return 3                                         # never take the keyboard
            if msg in (0x200, 0x201, 0x202, 0x205):
                px, py = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short(lp >> 16 & 0xFFFF).value
                if msg == 0x200 and not self._tracking:
                    self._tracking = True
                    user32.TrackMouseEvent(ctypes.byref(Track(ctypes.sizeof(Track), 2, hwnd, 0)))
                self._mouse(msg, px, py, user32)
                return 0
            if msg == 0x215:                                     # lost the mouse mid-press
                self._pressed = None
                return 0
            if msg == 0x2A3:                                     # WM_MOUSELEAVE
                self._tracking = False
                self._left_at = time.monotonic()
                self.look.hot = ""
                self._wake.set()
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = PROC(proc)             # kept: Windows calls it for as long as the window lives
        instance = kernel32.GetModuleHandleW(None)
        cls = WindowClass(ctypes.sizeof(WindowClass), 0, self._proc, 0, 0, instance, None,
                          user32.LoadCursorW(None, ctypes.c_void_p(32649)), None, None,
                          "AirspaceFlower", None)               # 32649: the hand cursor
        user32.RegisterClassExW(ctypes.byref(cls))
        w, h = self._size
        if x is None:
            x = (user32.GetSystemMetrics(0) - w) // 2
        style = (win32.WS_EX_LAYERED | win32.WS_EX_TOOLWINDOW | win32.WS_EX_NOACTIVATE | 0x8)
        hwnd = user32.CreateWindowExW(style, "AirspaceFlower", "Airspace flower", 0x80000000,
                                      x, y, w, h, None, None, instance, None)
        if not hwnd:
            ready.set()
            return
        self.hwnd = hwnd
        win32.set_capture_hidden(hwnd, self._capture_hidden)
        paint(hwnd, self.look.draw(time.monotonic()))
        user32.ShowWindow(wt.HWND(hwnd), 4)                      # without taking focus
        ready.set()

        msg, last, was = wt.MSG(), time.monotonic(), None
        while not self._stop.is_set():
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            now = time.monotonic()
            if self._through_until and now > self._through_until:
                self._through_until = 0.0
                win32.set_click_through(hwnd, False)
            look = self.look
            look.hover = self._tracking or now - self._left_at < HOVER_LINGER
            moving = look.step(now, min(now - last, 0.1))
            last = now
            key = (look.words(now), look.hover, look.hot, look.state, look.mic)
            if moving or key != was:
                paint(hwnd, look.draw(now))
                was = key
            self._wake.clear()
            # Quick while something moves or the mouse is on it; otherwise nearly nothing.
            self._wake.wait(0.012 if self._pressed else 0.03 if moving or self._tracking else 0.08)
        user32.DestroyWindow(wt.HWND(hwnd))
        self.hwnd = None

    def _mouse(self, msg: int, x: int, y: int, user32) -> None:
        import ctypes.wintypes as wt

        from ui import win32

        what = self.look.hit(x, y)
        self.look.hot = what
        if msg == 0x201:                                         # left button down
            self._pressed, self._dragged = (what, win32.cursor_pos(), win32.window_rect(self.hwnd)), False
            user32.SetCapture(wt.HWND(self.hwnd))
        elif msg == 0x200 and self._pressed:
            _, start, rect = self._pressed
            now = win32.cursor_pos()
            dx, dy = now[0] - start[0], now[1] - start[1]
            if self._dragged or abs(dx) + abs(dy) > 5:
                self._dragged = True
                win32.move_to(self.hwnd, rect[0] + dx, rect[1] + dy)
        elif msg == 0x202 and self._pressed:
            pressed, self._pressed = self._pressed, None
            user32.ReleaseCapture()
            if self._dragged:
                self._calls.put("moved")
            elif what and what == pressed[0]:
                button = self.look.words(time.monotonic())[1]
                self._calls.put({"close": "quit", "flower": "talk", "words": "type",
                                 "button": button or "menu"}[what])
        elif msg == 0x205:                                       # right button up
            self._calls.put("menu")
        self._wake.set()
