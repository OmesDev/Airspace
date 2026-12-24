"""Mouse input sent the way a real mouse sends it (SendInput), for dragging.

pyautogui moves the pointer with SetCursorPos, which only relocates it. Some apps don't count
that as movement while a button is held, so what you're dragging stays where it is.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

MOVE, LEFT_DOWN, LEFT_UP, VIRTUAL_DESK, ABSOLUTE = 0x1, 0x2, 0x4, 0x4000, 0x8000
NUDGE = 6                # first a few pixels: more than Windows' "is this a drag?" distance


class _Mouse(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("mouse", _Mouse)]


def absolute(x: int, y: int, desk: tuple[int, int, int, int]) -> tuple[int, int]:
    """Screen pixel -> SendInput's 0-65535 range over the whole desktop (left, top, width, height)."""
    left, top, w, h = desk
    return ((x - left) * 65536 + 32768) // w, ((y - top) * 65536 + 32768) // h


def _send(flags: int, x: int = 0, y: int = 0) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if flags & MOVE:
        desk = tuple(user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))
        x, y = absolute(x, y, desk)
        flags |= ABSOLUTE | VIRTUAL_DESK
    event = _Input(0, _Mouse(x, y, 0, flags, 0, 0))
    if user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_Input)) != 1:
        raise OSError("Windows blocked the mouse input (the app may be running as administrator).")


def path(x1: int, y1: int, x2: int, y2: int, steps: int) -> list[tuple[int, int]]:
    """Points along the way: a small nudge first, then evenly to the end."""
    far = max(abs(x2 - x1), abs(y2 - y1), 1)
    k = min(1.0, NUDGE / far)
    points = [(round(x1 + (x2 - x1) * k), round(y1 + (y2 - y1) * k))]
    points += [(round(x1 + (x2 - x1) * i / steps), round(y1 + (y2 - y1) * i / steps))
               for i in range(1, steps + 1) if i / steps > k]
    return points if points[-1] == (x2, y2) else points + [(x2, y2)]


def drag(x1: int, y1: int, x2: int, y2: int, seconds: float = 0.45, pause: float = 0.12,
         steps: int = 40) -> None:
    _send(MOVE, x1, y1)
    time.sleep(pause / 2)
    _send(LEFT_DOWN)
    try:
        time.sleep(pause)                 # many apps only pick a thing up after a moment
        for x, y in path(x1, y1, x2, y2, steps):
            _send(MOVE, x, y)
            time.sleep(seconds / steps)
        time.sleep(pause)                 # and drop it only once it has caught up
        _send(MOVE, x2, y2)
    finally:
        _send(LEFT_UP)                    # never leave the button held down
