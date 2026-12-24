"""Browser tabs by title: switch, close the right ones, never a wrong one."""

import pytest

from desktop import tools, uia
from desktop.uia import Element
from desktop.windows import Window


@pytest.fixture
def box(monkeypatch):
    open_tabs = ["Home / X", "PortWatch - Mods", "Chat - Muse", "port watch mods - Google Search"]

    def read(hwnd, top):
        return [Element(i, "tab", n, "", (i * 100, 0, i * 100 + 100, 40)) for i, n in enumerate(open_tabs)]

    class Mouse:
        FailSafeException = RuntimeError
        clicks = []
        def click(self, x, y): self.clicks.append(open_tabs[x // 100])
        def middleClick(self, x, y): open_tabs.pop(x // 100)

    chrome = Window(1, "Home / X - Google Chrome", "chrome")
    monkeypatch.setattr(uia, "read_tabs", read)
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    for name, value in {"foreground": lambda: chrome, "list_windows": lambda: [chrome],
                        "rect": lambda h: (0, 0, 800, 600), "focus": lambda h: True,
                        "exists": lambda h: True}.items():
        monkeypatch.setattr(tools.windows, name, value)
    t = tools.Toolbox(pg=Mouse(), type_text=None)
    t.open_tabs = open_tabs
    Mouse.clicks.clear()
    return t


def test_close_every_matching_tab_and_no_other(box):
    out = box.run("tab", {"action": "close", "title": "Port Watch", "all": True})
    assert out.ok and "Closed 2" in out.text
    assert box.open_tabs == ["Home / X", "Chat - Muse"]


def test_close_one(box):
    box.run("tab", {"action": "close", "title": "port watch"})
    assert len(box.open_tabs) == 3


def test_no_match_closes_nothing(box):
    assert not box.run("tab", {"action": "close", "title": "youtube", "all": True}).ok
    assert not box.run("tab", {"action": "close", "title": " - ", "all": True}).ok
    assert len(box.open_tabs) == 4


def test_switch_to_also_finds_tabs(box):
    assert box.run("switch_to", {"window": "Chat Muse"}).ok
    assert box.pg.clicks == ["Chat - Muse"]
