"""Notices when you press a screenshot shortcut, so Airspace can briefly show up in
screenshots (it normally hides from them so the AI can't see it).

Watched: Print Screen (alone, with Alt, or with Win) and Win+Shift+S / Win+Shift+R
(Snipping Tool). Keys typed by Airspace itself (injected input) are ignored.
"""

from __future__ import annotations

import threading
from typing import Callable

LLKHF_INJECTED = 0x10


class ScreenshotKeyWatcher:
    def __init__(self, on_screenshot: Callable[[], None]) -> None:
        self.on_screenshot = on_screenshot
        self._win = False
        self._shift = False
        self._listener = None

    def start(self) -> None:
        from pynput import keyboard

        def only_real_keys(msg, data):
            return not (data.flags & LLKHF_INJECTED)

        self._listener = keyboard.Listener(on_press=self._press, on_release=self._release,
                                           win32_event_filter=only_real_keys)
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener:
            self._listener.stop()
            self._listener = None

    def _press(self, key) -> None:
        name = getattr(key, "name", None)
        char = (getattr(key, "char", None) or "").lower()
        vk = getattr(key, "vk", None)
        if name in ("cmd", "cmd_l", "cmd_r"):
            self._win = True
        elif name in ("shift", "shift_l", "shift_r"):
            self._shift = True
        elif name == "print_screen":
            self._fire()
        elif self._win and self._shift and (char in ("s", "r") or vk in (0x53, 0x52)):
            self._fire()

    def _fire(self) -> None:
        # Off the hook thread: Windows drops keyboard hooks that answer slowly.
        if self._listener is None:
            self.on_screenshot()      # tests
        else:
            threading.Thread(target=self.on_screenshot, daemon=True).start()

    def _release(self, key) -> None:
        name = getattr(key, "name", None)
        if name in ("cmd", "cmd_l", "cmd_r"):
            self._win = False
        elif name in ("shift", "shift_l", "shift_r"):
            self._shift = False
