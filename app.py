"""The engine: sessions, settings changes, and wiring between input, brain and UI.

It runs on a background thread. The UI (the floating window, or the terminal)
talks to it only through the Inbox (your input) and the UI methods below.

UI interface the engine calls (all must be thread-safe):
    set_state(state)            idle | ready | listening | thinking | acting | paused
    say(text, kind="info")      kind: info | you | result | error
    ask(prompt, choices=None)   blocks until you answer; returns your reply
    flash(x, y)                 show where the next click lands (screen pixels)
    update_info(info: dict)     model, voice, talk, hold_keys
    show_settings(reason=None)  open Settings (reason: "missing_key:<ENV>" etc.)
"""

from __future__ import annotations

import sys
import threading
import time

from config import Config
from control.executor import Executor
from control.screen import ScreenCapture
from control.watchdog import Watchdog
from inbox import Event, Inbox
from live_session import LiveSession
from schema import UserInput
from session import RunResult
from settings_store import GEMINI_KEY, get_key, save_user_settings


class Engine:
    def __init__(self, cfg: Config, inbox: Inbox, ui, use_voice: bool = True) -> None:
        self.cfg = cfg
        self.inbox = inbox
        self.ui = ui
        self.watchdog = Watchdog(cfg.agent.takeover_threshold_px, cfg.agent.double_esc_seconds)
        self.use_voice = use_voice
        self.hold = None          # hold-to-talk: mic open only while you hold the keys
        self.mic = None           # the microphone, streamed as you speak
        self._state = "idle"
        self.session = LiveSession(
            executor=Executor(), screen=ScreenCapture(cfg.agent.screenshot_max_width),
            cfg=cfg.agent, watchdog=self.watchdog, inbox=inbox,
            log=lambda m: self.ui.say(m, "info"), ask=self.ui.ask,
            on_state=self._set_state, on_pointer=self.ui.flash,
            on_status=getattr(ui, "status", None),
            on_heard=lambda t: self.ui.say(t, "you"), stop_mic=self._mic_off)
        self._hotkeys = None
        self._in_session = False

    def _set_state(self, state: str) -> None:
        self._state = state
        self.ui.set_state(state)

    # -- voice -------------------------------------------------------------------
    @property
    def hands_free(self) -> bool:
        return self.use_voice and self.cfg.voice.enabled and self.cfg.voice.talk == "hands_free"

    def setup_voice(self) -> None:
        """(Re)create the talk keys for the chosen talk mode."""
        if self.hold:
            self.hold.stop()
            self.hold = None
        if not (self.use_voice and self.cfg.voice.enabled) or self.hands_free:
            return
        from voice.push_to_talk import HoldToTalk

        try:
            self.hold = HoldToTalk(self.cfg.voice.hold_keys, self.talk_start,
                                   self.talk_stop, self.talk_cancel)
            self.hold.start()
        except Exception as exc:
            self.hold = None
            self.ui.say(f"Couldn't set up hold-to-talk: {exc}", "error")

    def _show_mic(self, on: bool) -> None:
        """Show the mic as open/closed. Separate from the work state: you can talk while it works."""
        set_mic = getattr(self.ui, "set_mic", None)
        if set_mic:
            set_mic(on)

    def talk_start(self) -> None:
        """Open the microphone: it streams straight to the model."""
        from voice.live_mic import LiveMic

        if getattr(self.ui, "testing_mic", False):    # the setup's mic test: don't start a request
            return
        if (self.mic and self.mic.recording) or not self.has_key():
            return
        s = self.session
        self.mic = LiveMic(s.mic_audio, self.cfg.voice.sample_rate, self.cfg.voice.input_device)
        s.hands_free = self.hands_free
        s.mic_on()
        dismiss = getattr(self.ui, "dismiss_ask", None)
        if dismiss:                      # talking over an Allow/Deny question: listen instead
            dismiss()
        try:
            self.mic.start()
        except Exception as exc:
            s.mic_off(cancelled=True)
            self.ui.say(f"Couldn't open the microphone: {exc}", "error")
            return
        self._show_mic(True)
        self.inbox.put_live()

    def _mic_off(self, cancelled: bool = False) -> None:
        if self.mic and self.mic.recording:
            self.mic.stop()
            self._show_mic(False)
        self.session.mic_off(cancelled)

    def talk_stop(self) -> None:
        self._mic_off()

    def talk_cancel(self) -> None:
        self._mic_off(cancelled=True)

    def toggle_talk(self) -> None:
        """Clicking the flower: click to talk, click again to send."""
        if self.hands_free:
            (self.inbox.put_end if self._in_session else self.inbox.put_activate)()
        elif self.mic and self.mic.recording:
            self.talk_stop()
        else:
            self.talk_start()

    # -- settings ------------------------------------------------------------------
    def has_key(self) -> bool:
        """Is there a Gemini key? If not, open the setup to ask for it."""
        if get_key(GEMINI_KEY):
            return True
        self.ui.show_settings(f"missing_key:{GEMINI_KEY}")
        return False

    def _publish_info(self) -> None:
        self.ui.update_info({
            "model": self.cfg.agent.live_model,
            "voice": bool(self.hold or self.hands_free),
            "talk": self.cfg.voice.talk,
            "hold_keys": self.cfg.voice.hold_keys,
        })

    def apply_command(self, cmd: dict) -> None:
        if cmd.get("open_settings"):
            self.ui.show_settings(None)
            return
        if cmd.get("confirm") in ("risky", "all", "never"):
            self.cfg.agent.confirm = cmd["confirm"]
        if "hide_from_capture" in cmd:
            self.cfg.agent.hide_from_capture = bool(cmd["hide_from_capture"])
            if hasattr(self.ui, "set_capture_hidden"):
                self.ui.set_capture_hidden(self.cfg.agent.hide_from_capture)
        voice_changed = False
        if cmd.get("talk") in ("hold", "hands_free") and cmd["talk"] != self.cfg.voice.talk:
            self.cfg.voice.talk, voice_changed = cmd["talk"], True
        if cmd.get("hold_keys") and cmd["hold_keys"] != self.cfg.voice.hold_keys:
            self.cfg.voice.hold_keys, voice_changed = cmd["hold_keys"], True
        if "input_device" in cmd and (cmd["input_device"] or "") != self.cfg.voice.input_device:
            self.cfg.voice.input_device, voice_changed = cmd["input_device"] or "", True
        save_user_settings(self.cfg)
        self._mic_off()                      # hang up: the next request uses the new settings
        self.session.end()
        if voice_changed:
            self.setup_voice()
        self._publish_info()
        if self.has_key():
            if not cmd.get("quiet"):         # the setup shows its own progress
                self.ui.say("Settings saved.", "result")
            if self._in_session and self.hands_free:
                self.talk_start()

    # -- main loop -----------------------------------------------------------------
    def start_background(self, hotkey: bool = True) -> None:
        self.watchdog.start()
        self.setup_voice()
        if hotkey and self.cfg.agent.activation_hotkey and self.cfg.voice.talk == "hands_free":
            try:
                from pynput import keyboard

                self._hotkeys = keyboard.GlobalHotKeys(
                    {self.cfg.agent.activation_hotkey: self.inbox.put_activate})
                self._hotkeys.daemon = True
                self._hotkeys.start()
            except Exception as exc:
                self.ui.say(f"Couldn't register the hotkey: {exc}", "error")

    def run(self) -> None:
        self.start_background()
        self._publish_info()
        self.has_key()
        self._set_state("idle")
        try:
            while not self.inbox.quit_requested:
                event = self.inbox.get(timeout=0.5)
                if event is None or event.kind == "end":
                    continue
                if event.kind == "quit":
                    break
                if event.kind == "command":
                    self.apply_command(event.command)
                    continue
                if not self.has_key():
                    continue
                self._session(first=event.input if event.kind == "input" else None)
        finally:
            self.shutdown()

    def run_once(self, task: str) -> int:
        self.start_background(hotkey=False)
        try:
            if not self.has_key():
                return 2
            self.session.start()
            result = self.session.run(UserInput(text=task))
            self._report(result)
            return 0 if result.status == "done" else 1
        finally:
            self.shutdown()

    def _session(self, first: UserInput | None) -> None:
        self._in_session = True
        self.session.start()
        if self.hands_free:
            self.talk_start()
        self._set_state("ready")
        if not first:
            self.ui.say("Listening. Speak or type what you want done." if self.hands_free
                        else "Ready. Type what you want done.", "info")
        idle = self.cfg.agent.session_idle_minutes * 60
        deadline = time.monotonic() + idle
        pending: Event | None = Event("input", first) if first else None
        try:
            while not self.inbox.quit_requested:
                if pending is None:
                    if self.watchdog.stop_event.is_set():
                        break
                    if time.monotonic() > deadline:
                        self.ui.say("Session ended (idle).", "info")
                        break
                    pending = self.inbox.get(timeout=0.2)
                    if pending is None or pending.kind == "activate":
                        pending = None
                        continue
                    if pending.kind in ("end", "quit"):
                        if pending.kind == "quit":
                            self.inbox.requeue(pending)
                        break
                if pending.kind == "command":
                    self.apply_command(pending.command)
                    pending = None
                    continue
                if pending.input.text:
                    self.ui.say(pending.input.text, "you")
                try:
                    result = self.session.run(pending.input)
                except Exception as exc:  # a model/API error shouldn't kill the app
                    result = RunResult("failed", f"{type(exc).__name__}: {exc}")
                pending = None
                self._report(result)
                deadline = time.monotonic() + idle
                if result.status == "stopped":
                    break
                self._set_state("paused" if result.status == "paused" else "ready")
        finally:
            self._in_session = False
            self._mic_off()
            self.session.end()
            self._set_state("idle")

    def _report(self, r: RunResult) -> None:
        if r.status == "done":
            self.ui.say(r.message or "Done.", "result")
        elif r.status == "failed":
            self.ui.say(f"Couldn't finish: {r.message}", "error")
        elif r.status == "max_steps":
            self.ui.say(r.message, "error")
        elif r.status == "paused":
            self.ui.say("You have control. Speak or type to continue.", "info")
        elif r.message:
            self.ui.say(r.message, "info")

    def shutdown(self) -> None:
        if self.hold:
            self.hold.stop()
        self._mic_off()
        self.session.end()
        if self._hotkeys:
            self._hotkeys.stop()
        self.watchdog.close()


class TerminalUI:
    """The engine's UI as plain terminal output (python main.py --terminal)."""

    PREFIX = {"you": "you> ", "result": "== ", "error": "!! ", "info": "   "}

    def __init__(self, inbox: Inbox) -> None:
        self.inbox = inbox
        self._lock = threading.Lock()

    def start_input(self) -> None:
        def read() -> None:
            for line in sys.stdin:
                self.inbox.put_line(line.rstrip("\r\n"))
            self.inbox.quit()
        threading.Thread(target=read, daemon=True).start()

    def set_state(self, state: str) -> None:
        if state == "idle":
            self.say("Press Enter (or the hotkey) to start a session; 'quit' exits.", "info")

    def say(self, text: str, kind: str = "info") -> None:
        with self._lock:
            print(self.PREFIX.get(kind, "") + text, flush=True)

    def ask(self, prompt: str, choices: list[str] | None = None) -> str:
        return self.inbox.ask(prompt, choices)

    def flash(self, x: int, y: int) -> None:
        pass

    def update_info(self, info: dict) -> None:
        self.say(f"model: {info['model']}   voice: {'on' if info['voice'] else 'off'}", "info")

    def show_settings(self, reason: str | None = None) -> None:
        self.say("Settings live in the app window (python main.py). In the terminal, put your "
                 "Gemini key in .env and choices in config.yaml.", "info")
