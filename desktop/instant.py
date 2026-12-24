"""Instant commands: short requests run straight away, with no AI call.

"scroll down", "next tab", "new tab", "go back", "pause", "volume up", "open spotify",
"search for cheap flights", "press ctrl+t", "type hello", "minimize", "again"...
A match becomes ordinary tool calls (same tools the AI uses). Anything that looks
like more than one step ("open discord and message sam", "type a reply to Anna")
is left for the AI. Typed requests only: voice goes to the AI as audio.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

AGAIN_WINDOW = 15.0
MAX_NAME = 40

# Words that turn a phrase into a task for the AI.
TASKY = re.compile(r"\b(and|then|after|before|until|if|so that|with|into|onto|from|about|reply|message|"
                   r"email|send|write|tell|ask|find|where|what|how|why|which)\b|[,;!?]", re.I)
POLITE = re.compile(r"^(?:(?:please|hey|ok|okay|can you|could you|would you|just)\s+)+", re.I)
PLEASE_END = re.compile(r"\s+(?:please|for me|now|thanks|thank you)[.!]*$", re.I)

KEYS = {
    "next tab": ("ctrl+tab", "Next tab."),
    "previous tab": ("ctrl+shift+tab", "Previous tab."),
    "last tab": ("ctrl+9", "Last tab."),
    "new tab": ("ctrl+t", "New tab."),
    "open a new tab": ("ctrl+t", "New tab."),
    "open new tab": ("ctrl+t", "New tab."),
    "close tab": ("ctrl+w", "Closed the tab."),
    "close this tab": ("ctrl+w", "Closed the tab."),
    "close the tab": ("ctrl+w", "Closed the tab."),
    "reopen tab": ("ctrl+shift+t", "Reopened the tab."),
    "reopen the tab": ("ctrl+shift+t", "Reopened the tab."),
    "reopen closed tab": ("ctrl+shift+t", "Reopened the tab."),
    "new window": ("ctrl+n", "New window."),
    "go back": ("alt+left", "Back."),
    "back": ("alt+left", "Back."),
    "go forward": ("alt+right", "Forward."),
    "forward": ("alt+right", "Forward."),
    "reload": ("f5", "Reloaded."),
    "refresh": ("f5", "Reloaded."),
    "reload the page": ("f5", "Reloaded."),
    "refresh the page": ("f5", "Reloaded."),
    "zoom in": ("ctrl+=", "Zoomed in."),
    "zoom out": ("ctrl+-", "Zoomed out."),
    "reset zoom": ("ctrl+0", "Zoom reset."),
    "find": ("ctrl+f", "Find bar open."),
    "undo": ("ctrl+z", "Undone."),
    "redo": ("ctrl+y", "Redone."),
    "copy": ("ctrl+c", "Copied."),
    "copy that": ("ctrl+c", "Copied."),
    "paste": ("ctrl+v", "Pasted."),
    "paste it": ("ctrl+v", "Pasted."),
    "cut": ("ctrl+x", "Cut."),
    "select all": ("ctrl+a", "Selected all."),
    "save": ("ctrl+s", "Saved."),
    "save it": ("ctrl+s", "Saved."),
    "print": ("ctrl+p", "Print dialog open."),
    "show desktop": ("win+d", "Desktop."),
    "show the desktop": ("win+d", "Desktop."),
    "lock": ("win+l", "Locked."),
    "lock the computer": ("win+l", "Locked."),
    "lock my computer": ("win+l", "Locked."),
    "switch apps": ("alt+tab", "Switched apps."),
    "switch app": ("alt+tab", "Switched apps."),
    "screenshot": ("win+shift+s", "Snipping tool open."),
    "take a screenshot": ("win+shift+s", "Snipping tool open."),
    "full screen": ("f11", "Full screen."),
    "fullscreen": ("f11", "Full screen."),
    "escape": ("esc", "Esc."),
    "enter": ("enter", "Enter."),
}
MEDIA = {
    "pause": ("play_pause", "Paused."), "play": ("play_pause", "Playing."),
    "resume": ("play_pause", "Playing."), "play pause": ("play_pause", "Play/pause."),
    "pause the music": ("play_pause", "Paused."), "pause the video": ("play_pause", "Paused."),
    "pause music": ("play_pause", "Paused."), "pause video": ("play_pause", "Paused."),
    "play music": ("play_pause", "Playing."), "resume music": ("play_pause", "Playing."),
    "next song": ("next", "Next song."), "next track": ("next", "Next track."),
    "skip": ("next", "Skipped."), "skip song": ("next", "Skipped."), "skip this song": ("next", "Skipped."),
    "previous song": ("previous", "Previous song."), "previous track": ("previous", "Previous track."),
    "last song": ("previous", "Previous song."),
    "mute": ("mute", "Muted."), "unmute": ("mute", "Unmuted."),
}
WINDOW = {
    "minimize": "minimize", "minimise": "minimize", "maximize": "maximize", "maximise": "maximize",
    "restore": "restore", "close": "close",
}
NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a bit": 3, "a little": 2, "a lot": 10}


@dataclass
class Quick:
    calls: list[tuple[str, dict]]
    say: str


def _clean(text: str) -> str:
    t = " ".join(text.strip().split())
    t = POLITE.sub("", t)
    t = PLEASE_END.sub("", t)
    return t.rstrip(".").strip()


def _is_key(name: str) -> bool:
    from pyautogui import KEYBOARD_KEYS

    from control.executor import normalize_key

    return normalize_key(name) in KEYBOARD_KEYS


def _count(word: str | None, default: int) -> int:
    if not word:
        return default
    word = word.strip().lower()
    if word.isdigit():
        return max(1, min(int(word), 50))
    return NUMBERS.get(word, default)


def parse(text: str, last: tuple[float, Quick] | None = None) -> Quick | None:
    t = _clean(text)
    low = t.lower()
    if not low:
        return None

    # "again" / "a little more": repeat the last instant command
    if low in ("again", "do it again", "one more", "more", "a little more", "keep going", "once more"):
        if last and time.monotonic() - last[0] < AGAIN_WINDOW:
            return last[1]
        return None

    # type <text> / press <keys>: everything after the verb is the payload
    m = re.match(r"^type\s+(.+)$", t, re.I)
    if m and not re.match(r"^(a|an|the|my|some)\s+\w+\s+(to|for|about|in)\b", m.group(1), re.I):
        payload = m.group(1).strip().strip("\"'\u201c\u201d")
        return Quick([("type", {"text": payload})], "Typed.")
    m = re.match(r"^(?:press|hit)\s+([\w+\- ]{1,30})$", low)
    if m:
        keys = re.sub(r"\s*(\+|plus)\s*", "+", m.group(1)).replace(" ", "")
        if not all(_is_key(k) for k in keys.split("+")):
            return None                  # "press the play button": something to click
        return Quick([("press", {"keys": keys})], f"Pressed {keys}.")

    # search for X / google X / look up X
    m = re.match(r"^(?:search for|search|google|look up)\s+(.+)$", t, re.I)
    if m and not re.search(r"\b(in|on)\s+(discord|slack|spotify|youtube|teams|outlook|gmail|explorer|"
                           r"the|this|my)\b", m.group(1), re.I):
        q = m.group(1).strip()
        return Quick([("web_search", {"query": q})], f"Searched for {q}.")

    if TASKY.search(low):
        return None

    if low in KEYS:
        keys, say = KEYS[low]
        return Quick([("press", {"keys": keys})], say)
    if low in MEDIA:
        action, say = MEDIA[low]
        return Quick([("media", {"action": action})], say)

    # volume up/down [N] / turn it up / louder
    m = re.match(r"^(?:turn (?:the )?volume|volume|turn it)\s+(up|down)(?:\s+(?:by\s+)?(\d+|a bit|a little|a lot|\w+))?$", low)
    if m:
        n = _count(m.group(2), 3)
        return Quick([("media", {"action": f"volume_{m.group(1)}", "times": n})],
                     "Volume up." if m.group(1) == "up" else "Volume down.")
    if low in ("louder", "quieter", "softer"):
        up = low == "louder"
        return Quick([("media", {"action": "volume_up" if up else "volume_down", "times": 3})],
                     "Volume up." if up else "Volume down.")

    # scroll up/down [N] / page down
    m = re.match(r"^scroll(?:\s+(up|down|left|right))?(?:\s+(?:by\s+)?(\d+|a bit|a little|a lot|\w+))?(?:\s+(?:times|notches))?$", low)
    if m and m.group(1) or low in ("page down", "page up"):
        if low.startswith("page"):
            d, n = low.split()[1], 10
        else:
            d, n = m.group(1), _count(m.group(2), 5)
        return Quick([("scroll", {"direction": d, "amount": n})], f"Scrolled {d}.")

    # minimize / maximize / close [the] [window|app] [X]
    m = re.match(r"^(minimi[sz]e|maximi[sz]e|restore|close)(?:\s+(?:the\s+|this\s+)?(.+?))?(?:\s+window)?$", low)
    if m:
        action = WINDOW[m.group(1)]
        target = (m.group(2) or "").strip()
        if action == "close" and target in ("", "it", "this", "that"):
            return None                  # close what? let the AI ask
        if target in ("", "window", "it", "this", "app", "the app", "this app", "everything"):
            if target == "everything" and action == "minimize":
                return Quick([("press", {"keys": "win+d"})], "Desktop.")
            return Quick([("window", {"action": action})], f"{action.capitalize()}d." if action != "close" else "Closed.")
        if len(target) <= MAX_NAME and target not in ("tab", "the tab", "this tab"):
            return Quick([("window", {"action": action, "window": target})],
                         f"{'Closed' if action == 'close' else action.capitalize() + 'd'} {target}.")

    # open/launch/start X  (a web address opens in the browser)
    m = re.match(r"^(?:open|launch|start|run)\s+(?:up\s+)?(?:the\s+|my\s+)?(.+?)(?:\s+app)?$", t, re.I)
    if m:
        name = m.group(1).strip()
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", name):
            return Quick([("open_url", {"url": name})], f"Opened {name}.")
        if len(name) <= MAX_NAME and not re.search(r"\b(a|an|new|my)\b", name, re.I):
            return Quick([("open_app", {"name": name})], f"Opened {name}.")

    # switch to / go to X
    m = re.match(r"^(?:switch to|go to|show)\s+(?:the\s+)?(.+)$", t, re.I)
    if m and len(m.group(1)) <= MAX_NAME:
        name = m.group(1).strip()
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", name):
            return Quick([("open_url", {"url": name})], f"Opened {name}.")
        return Quick([("switch_to", {"window": name})], f"Switched to {name}.")
    return None
