"""Dragging, hovering, and not stopping when you move the mouse."""

import sys
import time

import pytest

from control import pointer, watchdog
from desktop import tools
from desktop.uia import Element
from schema import Observation


class Mouse:
    FailSafeException = RuntimeError

    def __init__(self): self.did = []
    def moveTo(self, x, y, **_): self.did.append(("move", x, y))
    def keyDown(self, k): self.did.append(("key down", k))
    def keyUp(self, k): self.did.append(("key up", k))


@pytest.fixture
def box(monkeypatch):
    from PIL import Image

    monkeypatch.setattr(tools.windows, "at", lambda x, y: 0)
    t = tools.Toolbox(pg=Mouse(), type_text=None)
    t.drag = lambda *p: t.pg.did.append(("drag", *p))
    t.elements = {5: Element(5, "slider", "Volume", "", (100, 100, 120, 120))}
    t.shot = Observation(Image.new("RGB", (1280, 720)), 2560, 1440)
    return t


def test_drag_from_an_element_to_a_point_on_the_picture(box):
    assert box.run("drag", {"id": 5, "to_x": 500, "to_y": 500}).ok
    assert box.pg.did == [("drag", 110, 110, 1280, 720)]


@pytest.mark.parametrize("id", [37, 5])      # an id that doesn't exist, and one that does
def test_drag_uses_the_point_when_it_gets_both(box, id):
    assert box.run("drag", {"id": id, "x": 500, "y": 500, "to_x": 0, "to_y": 0}).ok
    assert box.pg.did == [("drag", 1280, 720, 0, 0)]


def test_drag_lets_go_of_the_held_key_if_it_fails(box):
    def fail(*_): raise OSError("blocked")
    box.drag = fail
    assert not box.run("drag", {"id": 5, "to_x": 1, "to_y": 1, "hold": "shift"}).ok
    assert box.pg.did == [("key down", "shift"), ("key up", "shift")]


def test_drag_needs_both_ends(box):
    assert not box.run("drag", {"id": 5}).ok and box.pg.did == []


def test_hover(box):
    assert box.run("move_mouse", {"id": 5}).ok and box.pg.did == [("move", 110, 110)]


def test_real_mouse_events_press_move_and_always_release(monkeypatch):
    sent = []
    monkeypatch.setattr(pointer, "_send", lambda f, x=0, y=0: sent.append((f, x, y)))
    pointer.drag(100, 100, 500, 300, seconds=0, pause=0)
    assert sent[0] == (pointer.MOVE, 100, 100) and sent[1][0] == pointer.LEFT_DOWN
    assert sent[-2] == (pointer.MOVE, 500, 300) and sent[-1][0] == pointer.LEFT_UP
    assert len(sent) > 30

    def broken(f, x=0, y=0):
        sent.append((f, x, y))
        if f == pointer.MOVE and x != 100:
            raise OSError
    monkeypatch.setattr(pointer, "_send", broken)
    with pytest.raises(OSError):
        pointer.drag(100, 100, 500, 300, seconds=0, pause=0)
    assert sent[-1][0] == pointer.LEFT_UP


def test_pointer_coordinates_land_on_the_exact_pixel():
    for desk in ((0, 0, 2560, 1440), (-1920, 0, 4480, 1440)):
        for x, y in ((0, 0), (1, 1), (1279, 719), (2559, 1439)):
            ax, ay = pointer.absolute(x, y, desk)
            assert (ax * desk[2] // 65536 + desk[0], ay * desk[3] // 65536 + desk[1]) == (x, y)


def test_window_spots():
    area = (0, 0, 2560, 1392)
    assert tools.windows.placed((494, 278), area, "bottom_right") == (2066, 1114)
    assert tools.windows.placed((500, 392), area, "center") == (1030, 500)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_move_and_resize_a_real_window_off_screen():
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = wt.HWND
    hwnd = user32.CreateWindowExW(0x08000080, "STATIC", "t", 0x90000000, -6000, -6000, 200, 100,
                                  None, None, None, None)
    try:
        assert tools.windows.move(hwnd, xy=(-5000, -5500), size=(300, 150))
        assert tools.windows.rect(hwnd) == (-5000, -5500, -4700, -5350)
    finally:
        user32.DestroyWindow(wt.HWND(hwnd))


@pytest.mark.parametrize("threshold,stops", [(0, False), (25, True)])
def test_moving_the_mouse_only_stops_it_when_turned_on(monkeypatch, threshold, stops):
    pos = [(0, 0)]
    monkeypatch.setattr(watchdog, "_cursor_pos", lambda: pos[0])
    w = watchdog.Watchdog(threshold)
    w.arm()
    pos[0] = (400, 400)
    w._running = True
    import threading
    threading.Thread(target=w._poll, daemon=True).start()
    time.sleep(0.15)
    w._running = False
    assert w.takeover_event.is_set() is stops
