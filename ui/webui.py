"""Airspace's windows: the flower at the top of the screen (ui/flower.py), and under it the
replies and the type box/menu. Those and Settings are HTML/CSS in native Windows WebView2
windows (via pywebview). Plus the ring around the pointer.

The engine runs on its own thread and calls the thread-safe methods below
(set_state, say, ask, flash, update_info, show_settings). The pages call back
into Python through BarApi / SettingsApi.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path

from voice.devices import list_inputs
from settings_store import GEMINI_KEY, get_key, save_keys
from ui import win32
from ui.cursor_ring import CursorRing
from ui.flower import Flower
from ui.layered import Backdrop

WEB = Path(__file__).resolve().parent / "web"
BAR_WIDTH = 380          # the type box / menu, in logical pixels; the height fits its content
BAR_HEIGHT = 30
SETTINGS_SIZE = (920, 640)
BOX_BG = "#0b0b0d"       # keep in step with bar.css, bubble.html and layered.rounded_box
SETTINGS_BG = "#0c0c0e"
UPDATE_OFFER_SECONDS = 25     # then the "new version" question goes away by itself
CAPTURE_REVEAL_SECONDS = 20   # how long Airspace shows in screenshots after a screenshot key


def build_page(name: str) -> str:
    """Inline <!-- include:file --> markers so each page is one self-contained string."""
    html = (WEB / name).read_text(encoding="utf-8")

    def include(m: re.Match) -> str:
        fname = m.group(1)
        text = (WEB / fname).read_text(encoding="utf-8")
        return f"<style>{text}</style>" if fname.endswith(".css") else text

    return re.sub(r"<!-- include:([\w.]+) -->", include, html)


def _system_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    import ctypes

    try:
        return ctypes.windll.user32.GetDpiForSystem() / 96
    except Exception:
        return 1.0


def _screen_size_physical() -> tuple[int, int]:
    if sys.platform != "win32":
        return 1920, 1080
    import ctypes

    u = ctypes.windll.user32
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def _mask(value: str) -> str:
    return "••••" + value[-4:] if len(value) >= 8 else "••••"


class WebUI:
    def __init__(self, inbox) -> None:
        import webview

        webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
        self.webview = webview
        self.inbox = inbox
        self.engine = None              # set by main, used for settings defaults
        self.updater = None             # set by main (updates.py)
        self._offering = False          # the question on show is "there's a new version"
        self.scale = _system_scale()
        self.ring = CursorRing(self.scale)   # around the mouse while the AI is using it
        self.flower = Flower(self.scale, self._flower_clicked)
        self.boxes = {"bar": Backdrop(self.scale), "bubble": Backdrop(self.scale)}   # round corners
        self._bar_open: str | None = None    # "type" or "menu"
        self._bar_focused = False
        self._arranging = threading.Lock()
        self._sizes: dict[str, tuple[int, int]] = {}
        self._mic = False
        self._mic_test = None
        self.setup_step = 0                  # first-run setup: 1 key, 2 mic test, 3 first request
        self.closed_by = ""                  # why the app is closing, for the log
        self._before_bar: int | None = None  # the app you were in, to go back to
        self._ready = threading.Event()
        self._settings_drawn = threading.Event()    # its page has appeared once, off-screen
        self._settings_ready = threading.Event()    # it can be opened
        self._settings_placed = False               # moved on-screen, by opening it once
        self._buffer: list[dict] = []
        self._lock = threading.Lock()
        self._pending_ask: tuple[threading.Event, list] | None = None
        self._last_reason: str | None = None
        self._state = "idle"
        self._floats_ready = {"bubble": threading.Event()}
        self._shown = {"bar": False, "bubble": False}
        self._bubble_seq = 0
        self._bubble_dismissed = 0
        # Parked windows sit off-screen; stop Edge treating them as hidden, or their
        # pages measure and draw late when they come back.
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                              "--disable-features=CalculateNativeWinOcclusion")
        self._reveal_timer: threading.Timer | None = None

        sw, sh = _screen_size_physical()
        # The web windows are solid (WebView2 paints see-through edges white on some setups).
        #
        # The small floating windows live off-screen. A web page only draws in a window
        # Windows Forms has shown, and showing one later would steal focus, so they're
        # shown once at startup (after being made taskbar-less tool windows) and
        # "hidden" afterwards by parking them off-screen again (win32.park).
        park = win32.PARK
        # The type box and the menu. Its title is how a new launch finds an old copy.
        self.bar = webview.create_window(
            "Airspace", html=build_page("bar.html"), js_api=BarApi(self),
            width=BAR_WIDTH, height=BAR_HEIGHT, x=park, y=park,
            frameless=True, on_top=True, resizable=False, hidden=True,
            focus=False, easy_drag=False, shadow=False, background_color=BOX_BG,
            min_size=(80, 20))  # pywebview's default minimum (200x100) is bigger
        w, h = SETTINGS_SIZE
        self.settings = webview.create_window(
            "Airspace Settings", html=build_page("settings.html"), js_api=SettingsApi(self),
            width=w, height=h, x=park, y=park,
            frameless=True, resizable=False, hidden=True,   # a normal window: can go behind others
            focus=False, easy_drag=False, shadow=True, background_color=SETTINGS_BG)
        self._settings_at = round((sw - w * self.scale) / 2), round((sh - h * self.scale) / 2.6)
        # Replies, questions and errors appear in this bubble under the flower.
        self.bubble = webview.create_window(
            "Airspace reply", html=build_page("bubble.html"), js_api=FloatApi(self, "bubble"),
            width=380, height=60, x=park, y=park, frameless=True, on_top=True, resizable=False,
            hidden=True,
            focus=False, easy_drag=False, shadow=False, background_color=BOX_BG,
            min_size=(40, 20))
        self.bar.events.closed += lambda: self.inbox.quit()

    # ===== engine-facing API (thread-safe) =========================================
    def set_state(self, state: str) -> None:
        if state == "thinking" and self._state != "acting":
            self.flower.set(status="")
        self._state = state
        if self._offering and state != "idle":
            self.dismiss_ask()
        self.ring.set_active(state == "acting")
        self._show_state()

    def set_mic(self, on: bool) -> None:
        """You're holding the talk keys (the mic is open), even while it works."""
        self._mic = bool(on)
        self._show_state()

    def _show_state(self) -> None:
        self.flower.set(state=self._state, mic=self._mic or self._state == "listening")
        if self.setup_step == 3:
            if self._state == "acting":      # it works: get the window out of the AI's way
                self.close_settings()
            else:
                self._tell_setup("listening" if self._mic else self._state)

    def status(self, text: str) -> None:
        """What the AI is about to do ("Minimize the window"), shown under the flower."""
        self.flower.set(status=text)
        self._send({"type": "say", "text": text, "kind": "info"})   # transcript

    def say(self, text: str, kind: str = "info") -> None:
        self._send({"type": "say", "text": text, "kind": kind})
        if kind in ("result", "error"):
            self._show_bubble(text, kind)
            if self.setup_step == 3:
                self._tell_setup(kind, text)

    # ===== first-run setup (the welcome pages in settings.html) =====================
    @property
    def testing_mic(self) -> bool:
        return self._mic_test is not None

    def start_mic_test(self, device: str) -> None:
        from voice.mic_test import MicTest

        self.stop_mic_test()
        self._mic_test = MicTest(device)
        self._mic_test.start()

    def stop_mic_test(self) -> None:
        test, self._mic_test = self._mic_test, None
        if test:
            test.stop()

    def _tell_setup(self, state: str, text: str = "") -> None:
        try:
            self.settings.evaluate_js(f"settings.progress({json.dumps(state)}, {json.dumps(text)})")
        except Exception:
            pass

    def close_settings(self) -> None:
        self.setup_step = 0
        self.stop_mic_test()
        self._hide_settings()

    def update_info(self, info: dict) -> None:
        keys = "+".join(k.capitalize() for k in (info.get("hold_keys") or "ctrl+alt").split("+"))
        self.flower.set(idle_text="Click to start talking" if info.get("talk") == "hands_free"
                        else f"Hold {keys} to talk")

    # ===== new versions (updates.py) ================================================
    @property
    def idle(self) -> bool:
        """Nothing is going on, so an update can be offered or installed."""
        return (self._state == "idle" and not self._mic and not self.setup_step
                and not self._pending_ask and not self._bar_open)

    def offer_update(self, version: str) -> str:
        """"Update", "Later" (also when you don't answer), or "" if you started a request."""
        self._offering = True
        try:
            return self.ask(f"Airspace {version} is out. Update now?", ["Update", "Later"],
                            timeout=UPDATE_OFFER_SECONDS)
        finally:
            self._offering = False

    def show_note(self, text: str) -> None:
        self.flower.set(note=text)

    def ask(self, prompt: str, choices: list[str] | None = None, timeout: float | None = None) -> str:
        """With a timeout, no answer in time counts as the last choice."""
        self.answer("")                  # a question still open (an update offer) makes way
        done, answer = threading.Event(), []
        self._pending_ask = (done, answer)
        self.flower.set(asking=timeout is None)
        self._send({"type": "ask", "prompt": prompt, "choices": choices})
        self._show_bubble(prompt, "ask", choices)
        if not done.wait(timeout):
            pending = self._pending_ask
            if pending and pending[0] is done:
                self.answer(choices[-1])
                self.hide_float("bubble")
            done.wait()
        return answer[0] if answer else ""

    def answer(self, reply: str) -> None:
        pending, self._pending_ask = self._pending_ask, None
        if pending:
            done, answer = pending
            self.flower.set(asking=False)
            answer.append(reply)
            done.set()
            self._send({"type": "answered", "reply": reply})

    def dismiss_ask(self) -> None:
        """You started talking instead of answering: take the question away (counts as no)."""
        if self._pending_ask:
            self.answer("")
            self.hide_float("bubble")

    def flash(self, x: int, y: int) -> None:
        """The AI is about to use the mouse here: show the ring around the pointer, and get
        our own windows out of the way so the click reaches the app underneath."""
        self.ring.pulse()
        self.flower.let_through(x, y)
        for name in ("bar", "bubble"):
            if self._shown[name] and not (name == "bubble" and self._pending_ask):
                r = win32.window_rect(self._hwnd(getattr(self, name)))
                m = self.boxes[name].margin
                if r and r[0] - m <= x < r[2] + m and r[1] - m <= y < r[3] + m:
                    self.hide_float(name)

    # ===== the flower ================================================================
    def _flower_clicked(self, what: str) -> None:
        if what == "talk":
            if self.engine:
                self.engine.toggle_talk()
        elif what == "stop":
            self.dismiss_ask()
            if self._mic and self.engine:
                self.engine.talk_cancel()
            self.inbox.put_end()
        elif what in ("type", "menu"):
            self._close_bar() if self._bar_open == what else self._open_bar(what)
        elif what == "moved":
            self._arrange()
        elif what == "quit":
            self.quit("the x next to the flower")

    def _open_bar(self, what: str) -> None:
        """The page lays itself out, then says how tall it is (fit_bar), and only then appears."""
        if not self._bar_open:
            self._before_bar = win32.foreground()
        self._bar_open, self._bar_focused = what, False
        if what == "menu" and self._shown["bubble"] and not self._pending_ask:
            self.hide_float("bubble")
        self._send({"type": "open", "what": what})

    def _close_bar(self) -> None:
        self._bar_open = None
        hwnd = self._hwnd(self.bar)
        had_focus = win32.foreground() == hwnd
        self.hide_float("bar")
        self._arrange()
        if had_focus and self._before_bar:
            win32.activate(self._before_bar)       # back to the app you were in

    def fit_bar(self, height: int) -> None:
        if not self._bar_open:
            return
        new = not self._shown["bar"]
        self._place("bar", BAR_WIDTH, height)
        if new:
            hwnd = self._hwnd(self.bar)
            win32.activate(hwnd)
            self._focus_page(self.bar)
            deadline = time.monotonic() + 0.5
            while not self._bar_focused and time.monotonic() < deadline:
                self._bar_focused = win32.foreground() == hwnd
                time.sleep(0.02)

    def _bar_blurred(self) -> None:
        """You clicked somewhere else: put it away. (The page also says this for a moment while
        it's being given the keyboard, so check who really has it.)"""
        time.sleep(0.15)
        if self._bar_open and self._bar_focused and win32.foreground() != self._hwnd(self.bar):
            self._close_bar()

    @staticmethod
    def _focus_page(window) -> None:
        """Put the keyboard in the web page, not just its window."""
        try:
            from System import Action

            form = window.native
            form.BeginInvoke(Action(lambda: form.browser.webview.Focus()))
        except Exception:
            pass

    # ===== the reply bubble ==========================================================
    def _show_bubble(self, text: str, kind: str, choices=None) -> None:
        self._bubble_seq += 1
        self._js(self.bubble, "bubble",
                 f"bubble.show({json.dumps(text)}, {json.dumps(kind)}, {json.dumps(choices)}, "
                 f"{self._bubble_seq})")

    def _js(self, window, name: str, code: str) -> None:
        def run() -> None:
            if self._floats_ready[name].wait(timeout=15):
                try:
                    window.evaluate_js(code)
                except Exception:
                    pass
        threading.Thread(target=run, daemon=True).start()

    def _place(self, name: str, width: int, height: int) -> None:
        """Show the bubble or the bar at this size (CSS px), under the flower."""
        self._sizes[name] = round(width * self.scale), round(height * self.scale)
        self._shown[name] = True
        self._arrange()

    def _arrange(self) -> None:
        """Under the flower: the type box or menu if it's open, then the message."""
        with self._arranging:
            self._arrange_now()

    def _arrange_now(self) -> None:
        sw, sh = _screen_size_physical()
        cx, y = self.flower.anchor() or (sw // 2, 0)
        for name in ("bar", "bubble"):
            if not self._shown[name] or name not in self._sizes:
                continue
            w, h = self._sizes[name]
            box = self.boxes[name]
            m = box.margin
            x = min(max(cx - w // 2, m), sw - w - m)
            top = max(min(y + m, sh - h - m), m)
            box.show(x, top, w, h)
            win32.place(self._hwnd(getattr(self, name)), x, top, w, h)     # on top of its box
            y = top + h + m + round(8 * self.scale)

    def hide_float(self, name: str) -> None:
        self._shown[name] = False
        if name == "bubble":
            self._bubble_dismissed = self._bubble_seq   # late size updates mustn't bring it back
        else:
            self._bar_open = None
        win32.park(self._hwnd(getattr(self, name)))
        self.boxes[name].hide()

    def show_settings(self, reason: str | None = None) -> None:
        """The page fills itself in, then asks to be shown (SettingsApi.reveal),
        so the window never appears half-empty."""
        self._last_reason = reason
        self._settings_ready.wait(timeout=15)
        try:
            self.settings.evaluate_js(f"settings.open({json.dumps(reason)})")
        except Exception:
            self._reveal_settings()

    def _settle_settings(self) -> None:
        """Settings has drawn itself off-screen: hide it until it's opened. (If its page loads
        while the window is hidden, it can stay blank for as long as the app runs.) It stays
        off-screen too: now and then Windows doesn't hide it, and an empty window showed up."""
        self._settings_drawn.wait(timeout=12)
        self._hide_settings()
        self.settings.focus = True
        self._settings_ready.set()

    def _hide_settings(self) -> None:
        self.settings.hide()
        hwnd = self._hwnd(self.settings)
        if win32.is_visible(hwnd):       # Windows Forms thought it was hidden already
            self._on_ui(self.settings, lambda: win32.hide(hwnd))

    def _reveal_settings(self) -> None:
        """Show it; the first time, as a normal window in the middle of the screen."""
        hwnd = self._hwnd(self.settings)
        if not self._settings_placed:
            self._settings_placed = True

            def place() -> None:
                win32.hide(hwnd)
                win32.make_app_window(hwnd)
                win32.move_to(hwnd, *self._settings_at)

            self._on_ui(self.settings, place)
        self.settings.show()
        if not win32.is_visible(hwnd):
            self._on_ui(self.settings, lambda: win32.show(hwnd))

    @staticmethod
    def _on_ui(window, change) -> None:
        """Run change() on the windows' own thread. Showing or hiding a web window from another
        thread fails inside WebView2 (error 0x8001010d) and can leave it half-changed."""
        try:
            from System import Action
        except ImportError:
            return change()
        window.native.Invoke(Action(change))

    # ===== lifecycle =================================================================
    def run(self, on_start) -> None:
        """Owns the main thread until the bar is closed. on_start runs on a worker thread."""

        def started() -> None:
            self._style_windows()
            self._protect_windows()
            self.ring.start()
            for w in (self.bubble, self.bar, self.settings):
                w.show()                      # off-screen, once
            time.sleep(0.3)
            for w in (self.bubble, self.bar, self.settings):
                self._on_ui(w, lambda h=self._hwnd(w), typing=w is self.bar:
                            win32.drop_taskbar_button(h, focusable=typing))
                win32.park(self._hwnd(w))
            threading.Thread(target=self._settle_settings, daemon=True).start()
            self.bar.focus = True             # from now on it may take the keyboard, for typing
            for box in self.boxes.values():
                box.start()
            self._protect_windows()
            self.flower.start()
            self._ready.wait(timeout=15)
            self._protect_windows()
            self._watch_screenshot_keys()
            on_start()

        self.webview.start(started, private_mode=True)

    def quit(self, why: str = "Quit in the menu") -> None:
        self.closed_by = why
        self.stop_mic_test()
        self.inbox.quit()
        for thing in (self.flower, self.ring, *self.boxes.values()):
            thing.stop()
        for w in (self.bubble, self.settings, self.bar):
            try:
                w.destroy()
            except Exception:
                pass

    def _style_windows(self) -> None:
        """Sizes, and Settings' rounded corners and thin dark border."""
        deadline = time.time() + 10
        while time.time() < deadline and not all(
                self._hwnd(w) for w in (self.bar, self.settings, self.bubble)):
            time.sleep(0.05)
        # Removing the frame shrinks a window by the old border size; put it back.
        # (Not window.resize(): pywebview's resize also shows the window.)
        for w, (width, height) in ((self.bar, (BAR_WIDTH, BAR_HEIGHT)),
                                   (self.settings, SETTINGS_SIZE)):
            win32.set_size(self._hwnd(w), round(width * self.scale), round(height * self.scale))
        win32.round_window(self._hwnd(self.settings))
        for w in (self.bubble, self.bar, self.settings):
            win32.make_tool_window(self._hwnd(w))
            win32.park(self._hwnd(w))

    def _protect_windows(self) -> None:
        """Hide our windows from screenshots (unless you turned that off)."""
        self.set_capture_hidden(self._capture_hidden_setting())

    def set_capture_hidden(self, hidden: bool) -> None:
        for thing in (self.flower, self.ring, *self.boxes.values()):
            thing.set_capture_hidden(hidden)
        for w in (self.bar, self.settings, self.bubble):
            hwnd = self._hwnd(w)
            if hwnd:
                win32.set_capture_hidden(hwnd, hidden)

    def _capture_hidden_setting(self) -> bool:
        if os.environ.get("AIRSPACE_SHOW_IN_CAPTURE"):
            return False
        return self.engine.cfg.agent.hide_from_capture if self.engine else True

    def _watch_screenshot_keys(self) -> None:
        """When you press a screenshot shortcut, show Airspace in screenshots for a
        little while, then hide it from them again."""
        from ui.screenshot_keys import ScreenshotKeyWatcher

        try:
            self._shot_watcher = ScreenshotKeyWatcher(self._reveal_for_capture)
            self._shot_watcher.start()
        except Exception:
            self._shot_watcher = None

    def _reveal_for_capture(self) -> None:
        if not self._capture_hidden_setting():
            return
        self.set_capture_hidden(False)
        if self._reveal_timer:
            self._reveal_timer.cancel()
        self._reveal_timer = threading.Timer(
            CAPTURE_REVEAL_SECONDS, lambda: self.set_capture_hidden(self._capture_hidden_setting()))
        self._reveal_timer.daemon = True
        self._reveal_timer.start()

    @staticmethod
    def _hwnd(window) -> int | None:
        try:
            return int(window.native.Handle.ToInt64())
        except Exception:
            return None

    def _send(self, event: dict) -> None:
        with self._lock:
            if not self._ready.is_set():
                self._buffer.append(event)
                return
        self._eval(event)

    def _eval(self, event: dict) -> None:
        try:
            self.bar.evaluate_js(f"window.app && app.onEvent({json.dumps(event)})")
        except Exception:
            pass

    def _flush(self) -> None:
        with self._lock:
            events, self._buffer = self._buffer, []
            self._ready.set()
        for e in events:
            self._eval(e)

    # ===== data for the pages ==========================================================
    def settings_data(self) -> dict:
        cfg = self.engine.cfg if self.engine else None
        key = get_key(GEMINI_KEY)
        return {
            "confirm": cfg.agent.confirm if cfg else "risky",
            "talk": cfg.voice.talk if cfg else "hold",
            "hold_keys": cfg.voice.hold_keys if cfg else "ctrl+alt",
            "hide_from_capture": cfg.agent.hide_from_capture if cfg else True,
            "input_device": cfg.voice.input_device if cfg else "",
            "mics": list_inputs(),
            "key_hint": _mask(key) if key else "",
        }

    def save_settings(self, data: dict) -> dict:
        key = (data.get("key") or "").strip()
        if not key and not get_key(GEMINI_KEY):
            return {"error": "Paste your Gemini API key first.", "tab": "key"}
        if key:
            save_keys({GEMINI_KEY: key})
        self.inbox.put_command({k: data[k] for k in ("confirm", "talk", "hold_keys", "input_device",
                                                     "hide_from_capture", "quiet") if data.get(k) is not None})
        return {"ok": True}


class BarApi:
    """Called from the bar page (bar.js)."""

    def __init__(self, ui: WebUI) -> None:
        self._ui = ui

    def ready(self) -> None:
        self._ui._flush()

    def resize(self, height) -> None:
        self._ui.fit_bar(max(BAR_HEIGHT, int(height)))

    def close(self) -> None:
        self._ui._close_bar()

    def blurred(self) -> None:
        self._ui._bar_blurred()

    def submit(self, text: str) -> None:
        self._ui.inbox.put_line(text)

    def answer(self, reply: str) -> None:
        self._ui.answer(reply)
        self._ui.hide_float("bubble")

    def open_settings(self) -> None:
        threading.Thread(target=self._ui.show_settings, args=(None,), daemon=True).start()

    def quit(self) -> None:
        self._ui.quit()


class FloatApi:
    """Called from the bubble page."""

    def __init__(self, ui: WebUI, name: str) -> None:
        self._ui = ui
        self._name = name

    def ready(self) -> None:
        self._ui._floats_ready[self._name].set()

    def fit(self, width, height, seq=None) -> None:
        if seq is not None and (int(seq) != self._ui._bubble_seq
                                or int(seq) <= self._ui._bubble_dismissed):
            return   # a size for an older or dismissed message
        self._ui._place(self._name, int(width), int(height))

    def hide(self) -> None:
        self._ui.hide_float(self._name)

    def stop(self) -> None:
        self._ui.inbox.put_end()

    def answer(self, reply: str) -> None:
        self._ui.answer(reply)


class SettingsApi:
    """Called from the settings page (settings.js)."""

    def __init__(self, ui: WebUI) -> None:
        self._ui = ui

    def settings_drawn(self) -> None:
        self._ui._settings_drawn.set()

    def reveal(self) -> None:
        self._ui._reveal_settings()

    def get_settings(self) -> dict:
        return self._ui.settings_data()

    def save_settings(self, data: dict) -> dict:
        return self._ui.save_settings(data)

    def close_settings(self) -> None:
        self._ui.close_settings()

    def setup_step(self, step) -> None:
        self._ui.setup_step = int(step)
        if self._ui.setup_step != 2:
            self._ui.stop_mic_test()

    def mic_test(self, device: str) -> None:
        self._ui.start_mic_test(device)

    def mic_state(self) -> dict | None:
        test = self._ui._mic_test
        return test.state() if test else None

    def update_info(self) -> dict:
        return self._ui.updater.info()

    def check_update(self) -> dict:
        return self._ui.updater.check()

    def start_update(self) -> None:
        threading.Thread(target=self._ui.updater.update, daemon=True).start()

    def open_mic_privacy(self) -> None:
        os.startfile("ms-settings:privacy-microphone")

    def open_url(self, url: str) -> None:
        if url.startswith("https://"):
            webbrowser.open(url)
