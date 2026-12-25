"""Checks that a built Airspace.exe has everything it needs: `Airspace.exe --self-test result.txt`.

Shows nothing, clicks nothing and never contacts Gemini (it uses a made-up key).
"""

from __future__ import annotations

import threading
import traceback
from pathlib import Path


def _screen() -> str:
    import mss

    with mss.mss() as s:
        shot = s.grab(s.monitors[1])
    return f"{shot.width}x{shot.height}"


def _elements() -> str:
    from desktop import uia, windows    # noqa: F401  (loads Windows' accessibility library)
    import comtypes.client

    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

    root = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation).GetRootElement()
    return f"desktop is {root.CurrentClassName}"


def _keys_and_mouse() -> str:
    import pyautogui
    from pynput import keyboard, mouse   # noqa: F401

    return f"pointer at {tuple(pyautogui.position())}"


def _microphones() -> str:
    from voice.devices import list_inputs

    return f"{len(list_inputs())} found"


def _gemini() -> str:
    from google import genai
    import live_session                  # noqa: F401

    genai.Client(api_key="not-a-real-key")
    return "library ready"


def _updates() -> str:
    """Only that the parts are there: it doesn't contact GitHub."""
    import ssl

    import certifi
    import updates

    ssl.create_default_context(cafile=certifi.where())
    return f"version {'.'.join(map(str, updates.number(updates.VERSION)))}"


def _flower() -> str:
    from ui.flower import Look

    look = Look(1.0)
    look.hover = True
    look.step(0.0, 1.0)
    return f"{look.draw(0.0).shape}"


def _pages() -> str:
    """Load every page in a real, off-screen browser window."""
    import webview

    from ui import win32
    from ui.webui import build_page

    found: list[str] = []
    names = ("bar.html", "bubble.html", "settings.html")
    windows = [webview.create_window("Airspace self-test", html=build_page(n), hidden=True, focus=False,
                                     x=win32.PARK, y=win32.PARK, frameless=True) for n in names]

    def look() -> None:
        try:
            for name, w in zip(names, windows):
                w.events.loaded.wait(20)
                found.append(f"{name} {w.evaluate_js('document.body.children.length')}")
        finally:
            for w in windows:
                w.destroy()

    webview.start(look, private_mode=True)
    if len(found) != len(names) or any(f.endswith(("None", " 0")) for f in found):
        raise RuntimeError(f"pages did not load: {found}")
    return f"{webview.renderer}: " + ", ".join(found)


def run(result: Path) -> int:
    checks = {"screen": _screen, "elements": _elements, "keys and mouse": _keys_and_mouse,
              "microphones": _microphones, "gemini": _gemini, "updates": _updates, "flower": _flower, "pages": _pages}
    lines, failed = [], 0
    for name, check in checks.items():
        try:
            lines.append(f"ok      {name}: {check()}")
        except Exception:
            failed += 1
            lines.append(f"FAILED  {name}\n{traceback.format_exc()}")
    left = [t.name for t in threading.enumerate() if not t.daemon and t is not threading.main_thread()]
    lines.append(f"{'FAILED' if failed else 'all ok'}" + (f"  (still running: {left})" if left else ""))
    result.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failed else 0
