"""One queue for everything you say, type or click, so you can switch between
voice, text and the window at any time, including while the agent is working.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field

from schema import UserInput


@dataclass
class Event:
    kind: str                       # input | activate | end | quit | command
    input: UserInput | None = None
    command: dict = field(default_factory=dict)


def parse_command(text: str) -> dict | None:
    """'/confirm never', '/settings' -> command dict."""
    parts = text.strip().lstrip("/").split(maxsplit=1)
    if not parts:
        return None
    name, arg = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
    if name == "confirm" and arg in ("risky", "all", "never"):
        return {"confirm": arg}
    if name == "settings":
        return {"open_settings": True}
    return None


class Inbox:
    def __init__(self) -> None:
        self._events: queue.Queue[Event] = queue.Queue()
        self._replies: queue.Queue[str] = queue.Queue()
        self._awaiting_reply = threading.Event()
        self.quit_requested = False

    # -- producers ---------------------------------------------------------
    def put_line(self, line: str) -> None:
        """A line you typed (terminal or the window's text box)."""
        if self._awaiting_reply.is_set():  # answer to a question (e.g. a confirmation)
            self._replies.put(line)
            return
        text = line.strip()
        low = text.lower()
        if low in ("quit", "exit"):
            self.quit()
        elif low in ("end", "stop"):
            self._events.put(Event("end"))
        elif not text:
            self._events.put(Event("activate"))
        elif text.startswith("/") and (cmd := parse_command(text)):
            self._events.put(Event("command", command=cmd))
        else:
            self._events.put(Event("input", UserInput(text=text)))

    def put_live(self) -> None:
        """You started talking (the audio is already streaming to the model)."""
        self._events.put(Event("input", UserInput(live=True)))

    def put_activate(self) -> None:
        self._events.put(Event("activate"))

    def put_end(self) -> None:
        self._events.put(Event("end"))

    def put_command(self, command: dict) -> None:
        self._events.put(Event("command", command=command))

    def quit(self) -> None:
        self.quit_requested = True
        self._events.put(Event("quit"))

    def requeue(self, event: Event) -> None:
        self._events.put(event)

    def reply(self, text: str) -> None:
        self._replies.put(text)

    # -- consumers ---------------------------------------------------------
    def get(self, timeout: float | None = None) -> Event | None:
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty:
            return None

    def poll(self) -> Event | None:
        return self.get(timeout=0) if not self._events.empty() else None

    def ask(self, prompt: str, choices: list[str] | None = None) -> str:
        """Ask in the terminal and wait for the typed reply."""
        hint = f" [{'/'.join(choices)}]" if choices else ""
        print(f"{prompt}{hint} ", end="", flush=True)
        self._awaiting_reply.set()
        try:
            return self._replies.get()
        finally:
            self._awaiting_reply.clear()
