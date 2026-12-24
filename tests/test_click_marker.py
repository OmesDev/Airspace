"""The ring around the pointer sits right where the AI clicks, so it must let clicks through."""

import sys

import pytest

from ui import cursor_ring, win32


def test_ring_is_clear_in_the_middle_and_visible_around_it():
    im = cursor_ring.draw_ring(60)
    assert im.getpixel((30, 30))[3] == 0                                # the pointer shows
    r, g, b, a = im.getpixel((30 + cursor_ring.RADIUS, 30))
    assert a > 200 and b > r


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_ring_window_lets_clicks_through_and_follows_only_when_wanted():
    import ctypes
    import ctypes.wintypes as wt

    ring = cursor_ring.CursorRing()
    ring.start()                       # never told to show, so it stays invisible
    try:
        style = ctypes.WinDLL("user32").GetWindowLongW(wt.HWND(ring.hwnd), win32.GWL_EXSTYLE)
        for wanted in (win32.WS_EX_TRANSPARENT, win32.WS_EX_LAYERED, win32.WS_EX_NOACTIVATE):
            assert style & wanted
        assert not win32.is_visible(ring.hwnd)
    finally:
        ring.stop()
    assert not ring.wanted
    ring.set_active(True)
    assert ring.wanted
    ring.set_active(False)
    assert ring.wanted                 # lingers a moment
    ring._until = 0
    assert not ring.wanted
