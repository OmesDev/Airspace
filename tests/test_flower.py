"""The flower at the top of the screen: what it says, and what each part does when clicked."""

import sys
import threading
import time
from types import SimpleNamespace

import pytest

from ui import flower
from ui.flower import BUTTON_R, CLOSE_X, CLOSE_Y, CX, CY, PILL_H, PILL_TOP, Look


def settled(scale=1.0, **state):
    look = Look(scale)
    for name, value in state.items():
        setattr(look, name, value)
    for i in range(60):
        look.step(100 + i / 30, 1 / 30)
    return look, look.draw(102)


def test_words_and_button_for_each_state():
    say = lambda **s: settled(**s)[0].words(102)
    assert say() == ("", "")                                    # idle: only the flower
    assert say(hover=True) == ("Hold Ctrl+Alt to talk", "menu")
    assert say(mic=True) == ("Listening", "stop")
    assert say(mic=True, state="acting", status="Clicking Play") == ("Clicking Play", "stop")
    assert say(state="acting") == ("Working", "stop")
    assert say(state="acting", asking=True) == ("Waiting for you", "stop")


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_every_part_can_be_clicked_where_it_is_drawn(scale):
    look, im = settled(scale, state="acting", status="Working", hover=True)
    half, y = look.pill_w / scale / 2, PILL_TOP + PILL_H / 2
    for (x, y), part in {(CX, CY): "flower", (CLOSE_X + 2, CLOSE_Y): "close", (CX - half + 20, y): "words",
                         (CX + half - 6 - BUTTON_R, y): "button"}.items():
        assert look.hit(x * scale, y * scale) == part
        assert im[round(y * scale), round(x * scale), 3] > 200
    # Everywhere else is fully see-through, so Windows passes those clicks to the app below.
    assert look.hit(10, 10) == "" and im[10, 10, 3] == 0


def test_idle_flower_is_still_and_long_text_is_cut():
    look, _ = settled()
    assert not look.step(200, 0.03)                             # nothing to redraw
    text, font, width = flower.fit_text("Typing " + "word " * 80, 14, 260)
    assert text.endswith("…") and width <= 261


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_ai_clicks_pass_through_the_flower_for_a_moment():
    import ctypes

    from ui import win32

    f = flower.Flower(1.0, lambda name: None)
    f.start(x=-9000, y=0)                                       # off-screen
    try:
        through = lambda: ctypes.windll.user32.GetWindowLongW(f.hwnd, win32.GWL_EXSTYLE) & win32.WS_EX_TRANSPARENT
        f.let_through(50, 500, 0.2)
        assert not through()                                    # nowhere near it
        f.let_through(-9000 + 190, 40, 0.2)
        assert through()
        time.sleep(0.5)
        assert not through()
    finally:
        f.stop()


def test_stop_answers_a_waiting_question_and_closes_the_mic():
    from ui.webui import WebUI

    ui, did = WebUI.__new__(WebUI), []
    done, answer = threading.Event(), []
    ui._pending_ask, ui._mic, ui._send = (done, answer), True, lambda e: None
    ui.hide_float = did.append
    ui.flower = SimpleNamespace(set=lambda **k: None)
    ui.engine = SimpleNamespace(talk_cancel=lambda: did.append("mic off"))
    ui.inbox = SimpleNamespace(put_end=lambda: did.append("end"))
    ui._flower_clicked("stop")
    assert answer == [""] and did == ["bubble", "mic off", "end"]
