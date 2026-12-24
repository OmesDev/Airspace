"""Typing and key names, with pyautogui."""

from __future__ import annotations

# Different models name keys differently; pyautogui wants its own names.
KEY_ALIASES = {
    "return": "enter",
    "control": "ctrl",
    "escape": "esc",
    "cmd": "win",
    "command": "win",
    "super": "win",
    "meta": "win",
    "windows": "win",
    "option": "alt",
    "page_up": "pageup",
    "page_down": "pagedown",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "arrow_up": "up",
    "arrow_down": "down",
    "arrow_left": "left",
    "arrow_right": "right",
    "del": "delete",
    "spacebar": "space",
    " ": "space",
}


def normalize_key(key: str) -> str:
    k = key.strip().lower()
    # X11-style names some models use: Super_L, Control_R, Alt_L, Shift_L ...
    if k.endswith(("_l", "_r")) and k[:-2] in ("super", "control", "ctrl", "alt", "shift", "meta", "win"):
        k = k[:-2]
    return KEY_ALIASES.get(k, k)


class Executor:
    def __init__(self) -> None:
        import pyautogui

        pyautogui.FAILSAFE = True  # slam the mouse into a screen corner to abort
        pyautogui.PAUSE = 0.05
        self.pg = pyautogui

    def type_text(self, text: str) -> None:
        if text.isascii():
            self.pg.write(text, interval=0.005)
            return
        # pyautogui.write drops non-ASCII characters, so paste instead.
        # Note: this overwrites your clipboard.
        import pyperclip

        pyperclip.copy(text)
        self.pg.hotkey("ctrl", "v")
