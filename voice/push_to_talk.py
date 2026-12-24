"""Hold-to-talk: hold a key combo (default Ctrl+Alt) to talk.

Your voice streams to the AI while you hold them, so it starts working as you speak.

- Only keys you press count: keys typed by Airspace itself (injected input)
  are ignored, so the AI pressing Ctrl+Alt+something never opens the mic.
- Pressing any other key while holding (Ctrl+Alt+Delete, Ctrl+Alt+T...) cancels,
  so your normal shortcuts keep working and nothing is sent.
- A tap shorter than HOLD_SECONDS does nothing.
- The keyboard hook only records key changes; opening and closing the mic happen
  on another thread. Windows silently removes a hook that's slow to answer, which
  would leave Ctrl+Alt working once and then never again.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable

HOLD_SECONDS = 0.15
REFRESH_SECONDS = 15      # renew the keyboard hook this often while idle
LLKHF_INJECTED = 0x10

MODIFIER_NAMES = {
    "ctrl": "ctrl", "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "cmd": "win", "cmd_l": "win", "cmd_r": "win",
}
COMBOS = {"ctrl+alt", "ctrl+shift", "ctrl+win", "alt+shift", "alt+win"}


def parse_combo(text: str) -> frozenset[str]:
    keys = frozenset(MODIFIER_NAMES.get(k.strip().lower(), k.strip().lower())
                     for k in (text or "ctrl+alt").split("+") if k.strip())
    if len(keys) < 2 or not keys <= set(MODIFIER_NAMES.values()):
        raise ValueError(f"hold-to-talk keys must be two modifiers, e.g. ctrl+alt (got {text!r})")
    return keys


class HoldToTalk:
    def __init__(self, combo: str, on_start: Callable[[], None], on_stop: Callable[[], None],
                 on_cancel: Callable[[], None]) -> None:
        self.combo = parse_combo(combo)
        self.on_start, self.on_stop, self.on_cancel = on_start, on_stop, on_cancel
        self._held: set[str] = set()      # combo keys currently down
        self._others = 0                  # other keys currently down
        self._cancelled = False
        self._active = False
        self._timer: threading.Timer | None = None
        self._lock = threading.RLock()
        self._listener = None
        self._calls: queue.Queue | None = None   # set by start(): callbacks run off the hook thread
        self._running = False
        self._last_key = time.monotonic()

    # -- lifecycle ---------------------------------------------------------------
    def start(self) -> None:
        self._running = True
        self._calls = queue.Queue()
        threading.Thread(target=self._run_calls, daemon=True).start()
        threading.Thread(target=self._keep_fresh, daemon=True).start()
        self._hook()

    def _hook(self) -> None:
        from pynput import keyboard

        def only_real_keys(msg, data):
            return not (data.flags & LLKHF_INJECTED)

        listener = keyboard.Listener(on_press=self._press, on_release=self._release,
                                     win32_event_filter=only_real_keys)
        listener.daemon = True
        listener.start()
        old, self._listener = self._listener, listener
        if old:
            old.stop()

    def stop(self) -> None:
        self._running = False
        if self._listener:
            self._listener.stop()
            self._listener = None
        if self._calls:
            self._calls.put(None)

    def _run_calls(self) -> None:
        calls = self._calls
        while True:
            fn = calls.get()
            if fn is None:
                return
            try:
                fn()
            except Exception as exc:  # a mic error mustn't stop later presses working
                print(f"[hold-to-talk] {exc}")

    def _fire(self, fn) -> None:
        if self._calls is not None:
            self._calls.put(fn)
        else:
            fn()          # tests: no hook, run right away

    def _keep_fresh(self) -> None:
        """Renew the hook while nothing is held, in case Windows dropped it."""
        while self._running:
            time.sleep(1)
            if time.monotonic() - self._last_key < REFRESH_SECONDS:
                continue
            with self._lock:
                if self._held or self._active or self._timer or not self._running:
                    continue
                self._others = 0          # forget keys whose release we never saw
                self._cancelled = False
                try:
                    self._hook()
                except Exception as exc:
                    print(f"[hold-to-talk] couldn't renew the keyboard hook: {exc}")
            self._last_key = time.monotonic()

    # -- key logic (also called directly by tests) --------------------------------
    @staticmethod
    def name_of(key) -> str:
        name = getattr(key, "name", None)
        return MODIFIER_NAMES.get(name, "other") if name else "other"

    def _press(self, key) -> None:
        self.press(self.name_of(key))

    def _release(self, key) -> None:
        self.release(self.name_of(key))

    def press(self, name: str) -> None:
        fire = None
        self._last_key = time.monotonic()
        with self._lock:
            if name in self.combo:
                self._held.add(name)
            else:
                self._others += 1
                if self._held:            # Ctrl+Alt+<key>: a normal shortcut, not talking
                    self._cancelled = True
                    self._cancel_timer()
                    if self._active:
                        self._active = False
                        fire = self.on_cancel
            if (self._held == self.combo and not self._others and not self._cancelled
                    and not self._active and self._timer is None):
                self._timer = threading.Timer(HOLD_SECONDS, self._begin)
                self._timer.daemon = True
                self._timer.start()
        if fire:
            self._fire(fire)

    def release(self, name: str) -> None:
        fire = None
        self._last_key = time.monotonic()
        with self._lock:
            if name in self.combo:
                self._held.discard(name)
                self._cancel_timer()
                if self._active:
                    self._active = False
                    fire = self.on_stop
                if not self._held:
                    self._cancelled = False
                    self._others = 0      # a missed key-up must not block the next hold
            else:
                self._others = max(0, self._others - 1)
        if fire:
            self._fire(fire)

    def _begin(self) -> None:
        with self._lock:
            self._timer = None
            if self._held != self.combo or self._others or self._cancelled:
                return
            self._active = True
        self._fire(self.on_start)

    def _cancel_timer(self) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
