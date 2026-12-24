"""Read a window's buttons, links, text boxes... as a numbered list (Windows UI Automation).

This is what makes Airspace fast and exact: instead of guessing where to click
from a screenshot, the AI reads a short text list ("[12] button "Send"") and
names an element; we click the middle of that element's real on-screen box.

One cross-process call fetches the whole tree (FindAllBuildCache), so even big
windows take a fraction of a second.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

# UI Automation ids (UIAutomationClient.h)
P_BOUNDS, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_AUTOID, P_CLASS = 30001, 30003, 30005, 30008, 30010, 30011, 30012
P_OFFSCREEN, P_VALUE, P_TOGGLE, P_SELECTED, P_EXPANDED = 30022, 30045, 30086, 30079, 30070
SCOPE_ELEMENT, SCOPE_DESCENDANTS = 1, 4

TYPES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "textbox", 50005: "link",
    50006: "image", 50007: "item", 50008: "list", 50009: "menu", 50011: "menuitem",
    50013: "radio", 50015: "slider", 50016: "spinner", 50018: "tabs", 50019: "tab",
    50020: "text", 50023: "tree", 50024: "treeitem", 50025: "custom", 50026: "group",
    50029: "row", 50030: "document", 50031: "splitbutton", 50032: "window", 50033: "pane",
    50035: "header", 50037: "titlebar",
}
CLICKABLE = {"button", "checkbox", "combobox", "textbox", "link", "item", "menuitem", "radio",
             "slider", "spinner", "tab", "treeitem", "splitbutton", "row", "header"}
CONTEXT = {"text", "document", "image"}     # shown for reading, still clickable by id

MAX_CLICKABLE = 220
MAX_CONTEXT = 70
MAX_NAME = 90
TAB_STRIP = 90       # pixels from a browser window's top edge that can hold its tabs


@dataclass
class Element:
    id: int
    kind: str
    name: str
    value: str
    rect: tuple[int, int, int, int]     # left, top, right, bottom (physical pixels)
    focused: bool = False
    state: str = ""

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def line(self) -> str:
        text = f'[{self.id}] {self.kind}'
        if self.name:
            text += f' "{self.name}"'
        if self.value and self.value != self.name:
            text += f' value="{self.value}"'
        if self.state:
            text += f" ({self.state})"
        if self.focused:
            text += " (focused)"
        return text


_local = threading.local()


def _uia():
    """One UI Automation client per thread (COM objects belong to their thread)."""
    if getattr(_local, "uia", None) is None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA

        uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        cache = uia.CreateCacheRequest()
        for pid in (P_BOUNDS, P_TYPE, P_NAME, P_FOCUS, P_ENABLED, P_OFFSCREEN, P_VALUE,
                    P_TOGGLE, P_SELECTED, P_EXPANDED, P_AUTOID, P_CLASS):
            cache.AddProperty(pid)
        cache.TreeScope = SCOPE_ELEMENT
        _local.uia, _local.cache = uia, cache
        _local.onscreen = uia.CreatePropertyCondition(P_OFFSCREEN, False)
    return _local.uia, _local.cache, _local.onscreen


def _cached(el, pid):
    try:
        return el.GetCachedPropertyValue(pid)
    except Exception:
        return None


def _clean(text) -> str:
    if not isinstance(text, str):
        return ""
    text = " ".join(text.split())
    return text if len(text) <= MAX_NAME else text[: MAX_NAME - 1] + "…"


def _state(el, kind: str) -> str:
    parts = []
    toggle = _cached(el, P_TOGGLE)
    if kind in ("checkbox", "button") and toggle in (0, 1):
        parts.append("checked" if toggle == 1 else "unchecked")
    if _cached(el, P_SELECTED) is True and kind in ("tab", "item", "radio", "row", "treeitem"):
        parts.append("selected")
    exp = _cached(el, P_EXPANDED)
    if exp in (0, 1) and kind in ("combobox", "treeitem", "menuitem", "splitbutton", "button"):
        parts.append("expanded" if exp == 1 else "collapsed")
    return ", ".join(parts)


def read_window(hwnd: int, screen: tuple[int, int, int, int] | None = None) -> list[Element]:
    """Visible elements of one window, clickable ones first, numbered from 1."""
    uia, cache, onscreen = _uia()
    root = uia.ElementFromHandle(hwnd)
    found = root.FindAllBuildCache(SCOPE_DESCENDANTS, onscreen, cache)
    wl, wt, wr, wb = screen or (-100000, -100000, 100000, 100000)
    clickable: list[Element] = []
    context: list[Element] = []
    seen: set = set()
    for i in range(found.Length):
        el = found.GetElement(i)
        kind = TYPES.get(_cached(el, P_TYPE) or 0)
        if not kind or (kind not in CLICKABLE and kind not in CONTEXT):
            continue
        if _cached(el, P_ENABLED) is False:
            continue
        r = _cached(el, P_BOUNDS)
        if r is None:
            continue
        try:   # comes back as (left, top, width, height)
            left, top, width, height = (int(v) for v in r)
        except Exception:
            continue
        if width < 3 or height < 3:
            continue
        rect = (left, top, left + width, top + height)
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        if not (wl <= cx < wr and wt <= cy < wb):
            continue
        name = _clean(_cached(el, P_NAME))
        value = _clean(_cached(el, P_VALUE))
        if not name and not value and kind not in ("textbox", "document"):
            continue
        key = (kind, name, rect)
        if key in seen:
            continue
        seen.add(key)
        item = Element(0, kind, name, value, rect, bool(_cached(el, P_FOCUS)), _state(el, kind))
        (clickable if kind in CLICKABLE else context).append(item)
    elements = clickable[:MAX_CLICKABLE] + context[:MAX_CONTEXT]
    for n, e in enumerate(elements, 1):
        e.id = n
    return elements


def read_tabs(hwnd: int, top: int) -> list[Element]:
    """A browser window's tabs. top: its upper edge. Pages can contain "tabs" of their own,
    so only those in the strip along the top count."""
    uia, cache, onscreen = _uia()
    found = uia.ElementFromHandle(hwnd).FindAllBuildCache(
        SCOPE_DESCENDANTS, uia.CreatePropertyCondition(P_TYPE, 50019), cache)
    out: list[Element] = []
    for i in range(found.Length):
        el = found.GetElement(i)
        try:
            l, t, w, h = (int(v) for v in _cached(el, P_BOUNDS))
        except Exception:
            continue
        name = _clean(_cached(el, P_NAME))
        if name and w >= 3 and h >= 3 and t + h // 2 < top + TAB_STRIP:
            out.append(Element(i + 1, "tab", name, "", (l, t, l + w, t + h), state=_state(el, "tab")))
    return out


def read_window_timed(hwnd: int, screen=None) -> tuple[list[Element], float]:
    t0 = time.perf_counter()
    els = read_window(hwnd, screen)
    return els, time.perf_counter() - t0
