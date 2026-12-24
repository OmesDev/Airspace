"""Hold-to-talk key logic (no keyboard hook, no microphone)."""

import time

import pytest

from voice import push_to_talk
from voice.push_to_talk import HoldToTalk, parse_combo


def make():
    events = []
    h = HoldToTalk("ctrl+alt", lambda: events.append("start"), lambda: events.append("stop"),
                   lambda: events.append("cancel"))
    return h, events


def wait_hold():
    time.sleep(push_to_talk.HOLD_SECONDS + 0.1)


def test_hold_then_release_sends():
    h, ev = make()
    h.press("ctrl"); h.press("alt"); wait_hold()
    assert ev == ["start"]
    h.release("alt"); h.release("ctrl")
    assert ev == ["start", "stop"]


def test_quick_tap_does_nothing():
    h, ev = make()
    h.press("ctrl"); h.press("alt"); h.release("alt"); h.release("ctrl"); wait_hold()
    assert ev == []


def test_other_key_cancels_shortcut():
    h, ev = make()
    h.press("ctrl"); h.press("alt"); wait_hold()
    h.press("other")                      # Ctrl+Alt+T: a normal shortcut
    assert ev == ["start", "cancel"]
    h.release("other"); h.release("alt"); h.release("ctrl")
    assert ev == ["start", "cancel"]      # nothing sent


def test_shortcut_before_hold_never_starts():
    h, ev = make()
    h.press("ctrl"); h.press("alt"); h.press("other"); wait_hold()
    h.release("other"); h.release("alt"); h.release("ctrl")
    assert ev == []
    h.press("ctrl"); h.press("alt"); wait_hold()   # works again afterwards
    assert ev == ["start"]


def test_combo_parsing():
    assert parse_combo("Ctrl+Alt") == {"ctrl", "alt"}
    with pytest.raises(ValueError):
        parse_combo("ctrl+k")


def test_screenshot_keys_detected():
    from types import SimpleNamespace as K

    from ui.screenshot_keys import ScreenshotKeyWatcher

    hits = []
    w = ScreenshotKeyWatcher(lambda: hits.append(1))
    w._press(K(name="print_screen"))
    assert len(hits) == 1
    w._press(K(name="cmd")); w._press(K(name="shift")); w._press(K(char="S", vk=0x53))
    assert len(hits) == 2
    w._release(K(name="shift")); w._press(K(char="s", vk=0x53))   # Win+S (search): not a screenshot
    assert len(hits) == 2


def test_slow_mic_never_blocks_keys_and_second_hold_works():
    import queue
    import threading

    ev = []
    h = HoldToTalk("ctrl+alt", lambda: ev.append("start"),
                   lambda: (time.sleep(1.0), ev.append("stop")), lambda: ev.append("cancel"))
    h._calls = queue.Queue()                     # what start() sets up, minus the real hook
    threading.Thread(target=h._run_calls, daemon=True).start()
    h.press("ctrl"); h.press("alt"); wait_hold()
    t0 = time.perf_counter()
    h.release("alt"); h.release("ctrl")
    assert time.perf_counter() - t0 < 0.1        # the hook answers at once
    h.press("ctrl"); h.press("alt"); wait_hold()
    h.release("alt"); h.release("ctrl")
    time.sleep(2.5)
    assert ev == ["start", "stop", "start", "stop"]


def test_missed_key_up_does_not_block_next_hold():
    h, ev = make()
    h.press("other")                             # its key-up never arrives (elevated window)
    h.press("ctrl"); h.release("ctrl")           # releasing the combo clears it
    h.press("ctrl"); h.press("alt"); wait_hold()
    assert ev == ["start"]
