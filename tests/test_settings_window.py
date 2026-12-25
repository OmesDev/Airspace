"""The Settings window must not show up by itself when Airspace starts."""

import threading
from types import SimpleNamespace

from ui import webui
from ui.webui import WebUI


def test_settings_stays_off_screen_until_opened_even_if_hiding_it_fails(monkeypatch):
    did = []
    seen = {"visible": True}
    fake = SimpleNamespace(is_visible=lambda h: seen["visible"], hide=lambda h: did.append("hide"),
                           show=lambda h: did.append("show"), make_app_window=lambda h: did.append("app window"),
                           move_to=lambda h, x, y: did.append((x, y)))
    monkeypatch.setattr(webui, "win32", fake)
    ui = WebUI.__new__(WebUI)
    ui.settings = SimpleNamespace(hide=lambda: None, show=lambda: did.append("opened"), focus=False)
    ui._hwnd, ui._on_ui = lambda w: 1, lambda w, change: change()
    ui._settings_drawn, ui._settings_ready = threading.Event(), threading.Event()
    ui._settings_drawn.set()
    ui._settings_at, ui._settings_placed = (820, 308), False

    ui._settle_settings()
    assert did == ["hide"] and ui._settings_ready.is_set()      # not moved onto the screen
    did.clear()
    ui._reveal_settings()
    assert did == ["hide", "app window", (820, 308), "opened"]
    did.clear()
    ui._reveal_settings()                                       # stays where you dragged it
    assert did == ["opened"]
