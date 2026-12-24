"""The tools the AI calls, and the code that runs them.

Direct tools (open_app, open_url, web_search, media, window) skip the screen
entirely. Inside apps, click/type name an element id from the list the AI was
given; we click the middle of that element's real box, so there's no guessing.
click_at, drag and move_mouse can also use points on the screen picture, for things with no id.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable

from control import pointer
from control.executor import normalize_key
from desktop import apps, windows
from desktop.uia import Element

RISKY = {"type": "boolean",
         "description": "true if this sends a message, posts, buys, deletes or submits something "
                        "that's hard to undo"}

TOOL_SPECS: list[dict[str, Any]] = [
    {"name": "open_app", "description": "Open an app by name (switches to it if it's already open). "
     "Much faster than clicking through Start.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "open_url", "description": "Open a web address in the default browser (new tab).",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    {"name": "web_search", "description": "Search the web in the default browser.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "switch_to", "description": "Bring an open window to the front, by title or app name.",
     "parameters": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}},
    {"name": "window", "description": "Minimize, maximize, restore, close, move or resize a window (default: "
     "the active one). For move/resize give a position, or x, y for its top-left corner, and/or a "
     "width and height; all on the 0-999 screen grid.",
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["minimize", "maximize", "restore", "close", "move", "resize"]},
         "window": {"type": "string", "description": "title or app name; omit for the active window"},
         "position": {"type": "string", "enum": list(windows.SPOTS)},
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "width": {"type": "integer"}, "height": {"type": "integer"}},
         "required": ["action"]}},
    {"name": "tab", "description": "Browser tabs, by title: switch to one, or close the ones that match. "
     "Closes nothing if no title matches. Use this for any tab that isn't the one in front.",
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["switch", "close"]},
         "title": {"type": "string", "description": "words from the tab's title"},
         "all": {"type": "boolean", "description": "close every matching tab, not just one"}},
         "required": ["action", "title"]}},
    {"name": "click", "description": "Click an element from the latest element list by its id.",
     "parameters": {"type": "object", "properties": {
         "id": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "double"]},
         "risky": RISKY}, "required": ["id"]}},
    {"name": "type", "description": "Type text. With id, click that element first (a text box). "
     "replace=true clears what's there. enter=true presses Enter after.",
     "parameters": {"type": "object", "properties": {
         "text": {"type": "string"}, "id": {"type": "integer"},
         "replace": {"type": "boolean"}, "enter": {"type": "boolean"}, "risky": RISKY},
         "required": ["text"]}},
    {"name": "press", "description": "Press a key or shortcut, e.g. enter, esc, ctrl+t, ctrl+w, alt+tab, "
     "win+d, ctrl+shift+t. times repeats it.",
     "parameters": {"type": "object", "properties": {
         "keys": {"type": "string"}, "times": {"type": "integer"}, "risky": RISKY},
         "required": ["keys"]}},
    {"name": "scroll", "description": "Scroll the active window (or over an element).",
     "parameters": {"type": "object", "properties": {
         "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
         "amount": {"type": "integer", "description": "wheel notches, default 5"},
         "id": {"type": "integer"}}, "required": ["direction"]}},
    {"name": "media", "description": "Media and volume keys (work in any player, even in the background).",
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["play_pause", "next", "previous", "volume_up",
                                               "volume_down", "mute"]},
         "times": {"type": "integer"}}, "required": ["action"]}},
    {"name": "wait", "description": "Wait for something to load (seconds, max 5).",
     "parameters": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]}},
    {"name": "click_at", "description": "Click a point on the screen picture, on a 0-999 grid. "
     "Only for things with no id.",
     "parameters": {"type": "object", "properties": {
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "double"]}, "risky": RISKY},
         "required": ["x", "y"]}},
    {"name": "drag", "description": "Press the left button at one point, move, and let go at another: "
     "move or resize things, sliders, select text or an area, reorder, draw. Give each end as an "
     "element id, or as x, y on the screen picture (0-999 grid).",
     "parameters": {"type": "object", "properties": {
         "id": {"type": "integer", "description": "start on this element"},
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "to_id": {"type": "integer", "description": "end on this element"},
         "to_x": {"type": "integer"}, "to_y": {"type": "integer"},
         "hold": {"type": "string", "enum": ["shift", "ctrl", "alt"],
                  "description": "key to hold while dragging"}, "risky": RISKY}}},
    {"name": "move_mouse", "description": "Move the pointer without clicking, e.g. to hover so a menu "
     "or tooltip shows. Element id, or x, y on the screen picture (0-999 grid).",
     "parameters": {"type": "object", "properties": {
         "id": {"type": "integer"}, "x": {"type": "integer"}, "y": {"type": "integer"}}}},
]

MEDIA_KEYS = {"play_pause": "playpause", "next": "nexttrack", "previous": "prevtrack",
              "volume_up": "volumeup", "volume_down": "volumedown", "mute": "volumemute"}
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc"}
CHANGES_SCREEN = {"tab", "open_app", "open_url", "web_search", "switch_to", "window", "click", "type",
                  "press", "scroll", "click_at", "drag", "move_mouse"}
NEEDS_NO_OK = {"wait"}


@dataclass
class Outcome:
    ok: bool
    text: str


@dataclass
class Toolbox:
    """Runs tool calls. elements: the latest list the AI saw (id -> Element)."""

    pg: Any                                         # pyautogui
    type_text: Callable[[str], None]                # pastes non-ASCII text
    on_pointer: Callable[[int, int], None] = lambda x, y: None
    elements: dict[int, Element] = field(default_factory=dict)
    shot: Any = None                                # the newest screen picture (Observation)
    drag: Callable[..., None] = pointer.drag

    # -- descriptions for the bar ------------------------------------------------
    def describe(self, name: str, a: dict) -> str:
        el = self.elements.get(_int(a.get("id")))
        target = f'"{el.name}"' if el and el.name else (f"item {a.get('id')}" if a.get("id") else "")
        return {
            "open_app": f"Opening {a.get('name', '')}",
            "open_url": f"Opening {a.get('url', '')}",
            "web_search": f"Searching for {a.get('query', '')}",
            "switch_to": f"Switching to {a.get('window', '')}",
            "window": f"{str(a.get('action', '')).capitalize()} {a.get('window') or 'window'}",
            "click": f"Clicking {target}".strip(),
            "tab": f"{'Closing' if a.get('action') == 'close' else 'Switching to'} tab {a.get('title', '')}",
            "type": f"Typing \u201c{_short(a.get('text', ''))}\u201d",
            "press": f"Pressing {a.get('keys', '')}",
            "scroll": f"Scrolling {a.get('direction', '')}",
            "media": str(a.get("action", "")).replace("_", " ").capitalize(),
            "wait": "Waiting",
            "click_at": "Clicking",
            "drag": f"Dragging {target}".strip(),
            "move_mouse": "Moving the mouse",
        }.get(name, name.replace("_", " ").capitalize())

    # -- running -----------------------------------------------------------------
    def run(self, name: str, a: dict) -> Outcome:
        fn = getattr(self, f"_t_{name}", None)
        if fn is None:
            return Outcome(False, f"Unknown tool {name}.")
        try:
            return fn(a)
        except self.pg.FailSafeException:
            raise
        except Exception as exc:
            return Outcome(False, f"{type(exc).__name__}: {exc}")

    def _element(self, a: dict) -> Element:
        i = _int(a.get("id"))
        el = self.elements.get(i)
        if el is None:
            raise LookupError(f"No element {a.get('id')} in the latest list.")
        return el

    def _click_xy(self, x: int, y: int, button: str | None) -> None:
        self.on_pointer(x, y)
        if button == "right":
            self.pg.rightClick(x, y)
        elif button == "double":
            self.pg.doubleClick(x, y)
        else:
            self.pg.click(x, y)

    def _t_open_app(self, a: dict) -> Outcome:
        return Outcome(True, apps.open_app(str(a["name"])))

    def _t_open_url(self, a: dict) -> Outcome:
        url = str(a["url"]).strip()
        if "://" not in url and not url.startswith(("mailto:", "ms-settings:")):
            url = "https://" + url
        os.startfile(url)
        _wait_browser()
        return Outcome(True, f"Opened {url}.")

    def _t_web_search(self, a: dict) -> Outcome:
        os.startfile("https://www.google.com/search?q=" + urllib.parse.quote_plus(str(a["query"])))
        _wait_browser()
        return Outcome(True, f"Searched for {a['query']}.")

    def _t_switch_to(self, a: dict) -> Outcome:
        w = windows.find(str(a["window"]))
        if not w:                            # perhaps it means a browser tab
            tab = self._t_tab({"action": "switch", "title": a["window"]})
            if tab.ok:
                return tab
            return Outcome(False, f'No open window matches "{a["window"]}". Try open_app.')
        ok = windows.focus(w.hwnd)
        return Outcome(ok, f"Switched to {w.title}." if ok else f"Couldn't bring {w.title} to the front.")

    def _browser(self) -> "windows.Window | None":
        front = windows.foreground()
        for w in ([front] if front else []) + windows.list_windows():
            if w.app.lower() in BROWSERS and not w.minimized and "picture in picture" not in w.title.lower():
                return w
        return None

    @staticmethod
    def _tabs(w: "windows.Window", title: str) -> list[Element]:
        """Tabs whose title has these words ("port watch" also finds "PortWatch")."""
        from desktop import uia

        plain = lambda s: "".join(c for c in s.lower() if c.isalnum())
        tabs = uia.read_tabs(w.hwnd, max(0, windows.rect(w.hwnd)[1]))
        whole = [t for t in tabs if plain(title) and plain(title) in plain(t.name)]
        words = [plain(x) for x in title.split() if plain(x)]
        return whole or [t for t in tabs if words and all(x in plain(t.name) for x in words)]

    def _t_tab(self, a: dict) -> Outcome:
        w, title = self._browser(), str(a["title"])
        found = self._tabs(w, title) if w else []
        if not found:
            return Outcome(False, f'No browser tab matches "{title}".')
        if not windows.focus(w.hwnd):
            return Outcome(False, "Couldn't bring the browser to the front.")
        if a.get("action") != "close":
            self._click_xy(*found[0].center, None)
            return Outcome(True, f"Switched to the tab {found[0].name}.")
        closed = []
        for _ in range(len(found) if a.get("all") else 1):
            found = self._tabs(w, title)     # they shift along as others close
            if not found:
                break
            self.on_pointer(*found[0].center)
            self.pg.middleClick(*found[0].center)      # closes a tab without switching to it
            closed.append(found[0].name)
            time.sleep(0.3)
        left = len(self._tabs(w, title)) if windows.exists(w.hwnd) else 0
        return Outcome(True, f"Closed {len(closed)}: {'; '.join(closed)}. Still open that match: {left}.")

    def _t_window(self, a: dict) -> Outcome:
        w = windows.find(str(a["window"])) if a.get("window") else windows.foreground()
        if not w:
            return Outcome(False, "No such window.")
        if a["action"] in ("move", "resize"):
            return self._move_window(w, a)
        windows.show(w.hwnd, str(a["action"]))
        return Outcome(True, f"{a['action']}: {w.title}.")

    @staticmethod
    def _move_window(w: "windows.Window", a: dict) -> Outcome:
        sw, sh = windows.screen_size()
        px = lambda v, full: round(float(v) * full / 1000)
        spot = a.get("position")
        point = a.get("x") is not None and a.get("y") is not None
        l, t, r, b = windows.rect(w.hwnd)
        size = None
        if a.get("width") or a.get("height"):
            size = (px(a["width"], sw) if a.get("width") else r - l,
                    px(a["height"], sh) if a.get("height") else b - t)
        if not (spot or point or size):
            return Outcome(False, "Give a position, or x and y, or a width and height.")
        ok = windows.move(w.hwnd, spot, (px(a["x"], sw), px(a["y"], sh)) if point else None, size)
        now = windows.where(w)
        return Outcome(ok, f"{w.title} is now{now}." if ok
                       else f"{w.title} didn't go where asked; it's{now}. Try drag.")

    def _t_click(self, a: dict) -> Outcome:
        el = self._element(a)
        self._click_xy(*el.center, a.get("button"))
        return Outcome(True, f"Clicked [{el.id}] {el.kind} \"{el.name}\".")

    def _t_type(self, a: dict) -> Outcome:
        if a.get("id") is not None:
            el = self._element(a)
            self._click_xy(*el.center, None)
            time.sleep(0.08)
        if a.get("replace"):
            self.pg.hotkey("ctrl", "a")
        text = str(a.get("text", ""))
        if text:
            self.type_text(text)
        if a.get("enter"):
            time.sleep(0.05)
            self.pg.press("enter")
        return Outcome(True, "Typed." + (" Pressed Enter." if a.get("enter") else ""))

    def _t_press(self, a: dict) -> Outcome:
        keys = [normalize_key(k) for k in str(a["keys"]).replace(" ", "").split("+") if k]
        for _ in range(max(1, min(_int(a.get("times")) or 1, 30))):
            self.pg.hotkey(*keys)
            time.sleep(0.03)
        return Outcome(True, f"Pressed {a['keys']}.")

    def _t_scroll(self, a: dict) -> Outcome:
        if a.get("id") is not None:
            self.pg.moveTo(*self._element(a).center)
        else:   # the wheel scrolls what's under the pointer: make that the active window
            w = windows.foreground()
            if w and not w.minimized:
                l, t, r, b = windows.rect(w.hwnd)
                x, y = self.pg.position()
                if not (l <= x < r and t + 40 <= y < b):
                    self.pg.moveTo((l + r) // 2, (t + b) // 2)
        notches = max(1, min(_int(a.get("amount")) or 5, 50))
        d = a.get("direction", "down")
        if d in ("left", "right"):
            self.pg.hscroll(notches * 100 * (1 if d == "right" else -1))
        else:
            self.pg.scroll(notches * 100 * (1 if d == "up" else -1))
        return Outcome(True, f"Scrolled {d}.")

    def _t_media(self, a: dict) -> Outcome:
        key = MEDIA_KEYS[str(a["action"])]
        for _ in range(max(1, min(_int(a.get("times")) or 1, 50))):
            self.pg.press(key)
        return Outcome(True, f"{a['action']}.")

    def _t_wait(self, a: dict) -> Outcome:
        time.sleep(min(max(float(a.get("seconds") or 1), 0), 5))
        return Outcome(True, "Waited.")

    def _t_click_at(self, a: dict) -> Outcome:
        if self.shot is None:
            return Outcome(False, "There's no screen picture yet. Try again.")
        self._click_xy(*self._grid(a["x"], a["y"]), a.get("button"))
        return Outcome(True, "Clicked.")

    def _grid(self, x, y) -> tuple[int, int]:
        """A point on the latest picture (0-999 grid) -> screen pixels."""
        return self.shot.to_screen(round(float(x) / 1000 * self.shot.width),
                                   round(float(y) / 1000 * self.shot.height))

    def _point(self, a: dict, prefix: str = "") -> tuple[int, int]:
        x, y = a.get(prefix + "x"), a.get(prefix + "y")
        if a.get(prefix + "id") is not None and (x is None or y is None):
            return self._element({"id": a[prefix + "id"]}).center
        # With both, the point wins: the id is often the item's row in a list, not the thing itself.
        if x is None or y is None:
            raise ValueError(f"Give {prefix}id, or {prefix}x and {prefix}y.")
        if self.shot is None:
            raise ValueError("There's no screen picture yet. Try again.")
        return self._grid(x, y)

    def _t_move_mouse(self, a: dict) -> Outcome:
        x, y = self._point(a)
        self.on_pointer(x, y)
        self.pg.moveTo(x, y)
        return Outcome(True, "Moved the pointer.")

    def _t_drag(self, a: dict) -> Outcome:
        (x1, y1), (x2, y2) = self._point(a), self._point(a, "to_")
        self.on_pointer(x1, y1)
        hold = a.get("hold")
        grabbed = windows.at(x1, y1)
        before = windows.rect(grabbed) if grabbed else None
        if hold:
            self.pg.keyDown(hold)
        try:
            self.drag(x1, y1, x2, y2)
        finally:
            if hold:
                self.pg.keyUp(hold)
        if grabbed and windows.rect(grabbed) != before:
            return Outcome(True, "Dragged: the whole window moved or was resized.")
        return Outcome(True, "Dragged. Check the picture to see whether it moved.")


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _short(text: str, n: int = 40) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "\u2026"


def _wait_browser(timeout: float = 3.0) -> None:
    """After opening a link, wait until a browser is in front."""
    end = time.monotonic() + timeout
    browsers = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc")
    while time.monotonic() < end:
        w = windows.foreground()
        if w and w.app.lower() in browsers:
            time.sleep(0.4)
            return
        time.sleep(0.1)
