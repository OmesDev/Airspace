"""Watches for you taking control back.

- Press Esc twice quickly: ends the session.
- Move the mouse yourself while the agent is working: the agent pauses and hands
  control to you. Off by default (threshold 0): it carries on until you press stop.

The agent's own keystrokes and mouse moves are ignored, because they happen inside
`agent_acting()`.
"""

from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager


def _cursor_pos() -> tuple[int, int]:
    import pyautogui

    p = pyautogui.position()
    return int(p.x), int(p.y)


class Watchdog:
    def __init__(self, takeover_threshold_px: int = 0, double_esc_seconds: float = 0.6) -> None:
        self.threshold = takeover_threshold_px
        self.double_esc = double_esc_seconds
        self.stop_event = threading.Event()
        self.takeover_event = threading.Event()
        self._acting = threading.Event()
        self._armed = threading.Event()
        self._expected: tuple[int, int] | None = None
        self._last_esc = 0.0
        self._running = False
        self._listener = None
        self._poller: threading.Thread | None = None

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        from pynput import keyboard

        self._running = True
        self._listener = keyboard.Listener(on_press=self._on_press)
        self._listener.daemon = True
        self._listener.start()
        self._poller = threading.Thread(target=self._poll, daemon=True)
        self._poller.start()

    def close(self) -> None:
        self._running = False
        if self._listener:
            self._listener.stop()

    # -- used by the session ---------------------------------------------
    def arm(self) -> None:
        """Start watching for takeover (call when the agent starts a task)."""
        self._expected = _cursor_pos()
        self.takeover_event.clear()
        self._armed.set()

    def disarm(self) -> None:
        self._armed.clear()

    def reset_stop(self) -> None:
        self.stop_event.clear()

    @contextmanager
    def agent_acting(self):
        self._acting.set()
        try:
            yield
        finally:
            self._expected = _cursor_pos()
            self._acting.clear()

    # -- background threads ------------------------------------------------
    def _on_press(self, key) -> None:
        from pynput import keyboard

        if key != keyboard.Key.esc or self._acting.is_set():
            return
        now = time.monotonic()
        if now - self._last_esc <= self.double_esc:
            self.stop_event.set()
            self._last_esc = 0.0
        else:
            self._last_esc = now

    def _poll(self) -> None:
        while self._running:
            if self.threshold > 0 and self._armed.is_set() and not self._acting.is_set() and self._expected:
                x, y = _cursor_pos()
                ex, ey = self._expected
                if math.hypot(x - ex, y - ey) > self.threshold:
                    self.takeover_event.set()
                    self._armed.clear()
            time.sleep(0.05)


class NullWatchdog:
    """Stand-in for tests and headless runs."""

    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self.takeover_event = threading.Event()

    def start(self) -> None: ...
    def close(self) -> None: ...
    def arm(self) -> None: self.takeover_event.clear()
    def disarm(self) -> None: ...
    def reset_stop(self) -> None: self.stop_event.clear()

    @contextmanager
    def agent_acting(self):
        yield
