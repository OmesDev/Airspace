"""What a session needs whatever is driving it: reading the active window, running the
simple commands that need no AI, asking before risky steps, and stopping when you say so.
live_session.py adds the connection to Gemini Live on top.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from config import AgentConfig
from desktop import apps, instant, uia, windows
from desktop.tools import Toolbox
from inbox import Inbox
from schema import StopRequested

CHROMIUM = {"chrome", "msedge", "discord", "code", "spotify", "slack", "teams", "ms-teams",
            "brave", "opera", "vivaldi", "whatsapp", "notion", "obsidian", "figma", "cursor"}
MAX_WINDOWS = 12


class TakeoverPaused(Exception):
    """You moved the mouse: hand control back to you."""


@dataclass
class RunResult:
    status: str        # done | failed | waiting | max_steps | stopped | paused
    message: str = ""
    steps: int = 0


def _noop(*_args, **_kwargs) -> None:
    pass


class DesktopSession:
    def __init__(self, executor, screen, cfg: AgentConfig, watchdog, inbox: Inbox,
                 log: Callable = print, ask: Callable | None = None,
                 on_state: Callable[[str], None] = _noop,
                 on_pointer: Callable[[int, int], None] = _noop,
                 on_status: Callable[[str], None] | None = None) -> None:
        self.screen = screen
        self.cfg = cfg
        self.watchdog = watchdog
        self.inbox = inbox
        self.log = log
        self.ask = ask or inbox.ask
        self.on_state = on_state            # "thinking" / "acting" for the UI
        self.on_status = on_status or log   # what it's doing now, e.g. "Clicking Play"
        self.tools = Toolbox(pg=executor.pg, type_text=executor.type_text, on_pointer=on_pointer)
        self._run_dir: Path | None = None
        self._last_instant = None           # (time, Quick) for "again"
        apps.load()                         # the Start app list, in the background

    def start(self) -> None:
        self.watchdog.reset_stop()
        if self.cfg.save_logs:
            self._run_dir = Path(self.cfg.runs_dir) / datetime.now().strftime("%Y%m%d-%H%M%S")
            self._run_dir.mkdir(parents=True, exist_ok=True)

    # -- instant commands --------------------------------------------------------
    def _run_instant(self, quick: "instant.Quick") -> RunResult | None:
        self._trace(f"instant: {[(n, a) for n, a in quick.calls]}")
        self.on_state("acting")
        windows.reclaim_focus()
        for name, args in quick.calls:
            self.on_status(self.tools.describe(name, args))
            with self.watchdog.agent_acting():
                out = self.tools.run(name, args)
            if not out.ok:
                self._trace(f"  instant failed ({out.text}); asking the model")
                return None
        self._last_instant = (time.monotonic(), quick)
        return RunResult("done", quick.say)

    # -- asking first, and stopping --------------------------------------------------
    def _allowed(self, name: str, args: dict) -> bool:
        mode = self.cfg.confirm
        if mode == "never" or (mode == "risky" and not args.get("risky")):
            return True
        self.watchdog.disarm()
        try:
            answer = self.ask(f"Allow: {self.tools.describe(name, args)}?", ["Allow", "Deny"])
        finally:
            self.watchdog.arm()
        return answer.strip().lower() in ("allow", "yes", "y", "ok")

    def _check_controls(self) -> None:
        if self.watchdog.stop_event.is_set():
            raise StopRequested("Session ended.")
        if self.watchdog.takeover_event.is_set():
            raise TakeoverPaused()

    # -- what the AI sees ----------------------------------------------------------
    def observe(self) -> str:
        text, elements, _ = self._snapshot()
        self.tools.elements = elements
        return text

    def _snapshot(self) -> tuple[str, dict, tuple]:
        wins = windows.list_windows()
        fg = windows.foreground()
        lines = ["Open windows (front to back; places are on the 0-999 screen grid):"]
        lines += [f"- {w.label()}{windows.where(w)}" for w in wins[:MAX_WINDOWS]] or ["- (none)"]
        if not fg:
            return "\n".join(lines + ["", "Active window: the desktop."]), {}, (0, "")
        lines += ["", f"Active window: {fg.label()}"]
        els = self._read(fg)
        if els:
            lines += ["Elements (click/type by id):"] + [e.line() for e in els]
        else:
            lines += ["(No readable elements: it may run as administrator or draw its own UI."
                      " Use keyboard shortcuts, or points on the screen picture.)"]
        return "\n".join(lines), {e.id: e for e in els}, (fg.hwnd, fg.title)

    def _read(self, fg: windows.Window) -> list[uia.Element]:
        uia._uia()                   # this thread's UI Automation client (also sets up COM)
        chromium = fg.app.lower() in CHROMIUM
        if chromium:
            _knock(fg.hwnd)
        tries = 6 if chromium else 1
        els: list[uia.Element] = []
        for i in range(tries):
            try:
                els = uia.read_window(fg.hwnd)
            except Exception:
                els = []
            # Chromium apps build their list lazily (and not while hidden): give them a moment.
            if not chromium or len(els) >= 12:
                break
            time.sleep(0.25)
        return els

    def _trace(self, line: str) -> None:
        if self._run_dir:
            stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with open(self._run_dir / "log.txt", "a", encoding="utf-8") as f:
                f.write(f"{stamp}  {line}\n")


def _knock(hwnd: int) -> None:
    """Ask the window for its old-style accessibility object: Chromium apps take that as
    'a screen reader is here' and start building their element list."""
    try:
        import ctypes

        import comtypes.client

        comtypes.client.GetModule("oleacc.dll")
        from comtypes.gen.Accessibility import IAccessible

        acc = ctypes.POINTER(IAccessible)()
        ctypes.oledll.oleacc.AccessibleObjectFromWindow(
            hwnd, ctypes.c_long(-4), ctypes.byref(IAccessible._iid_), ctypes.byref(acc))
        acc.accChildCount
    except Exception:
        pass


def _brief(args: dict) -> str:
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 120 else text[:119] + "\u2026"
