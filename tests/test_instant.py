"""Instant commands: matched without any AI call."""

import pytest

from desktop.instant import parse


@pytest.mark.parametrize("text, call", [
    ("next tab", ("press", {"keys": "ctrl+tab"})),
    ("Please close this tab.", ("press", {"keys": "ctrl+w"})),
    ("go back", ("press", {"keys": "alt+left"})),
    ("pause", ("media", {"action": "play_pause"})),
    ("skip this song", ("media", {"action": "next"})),
    ("volume up", ("media", {"action": "volume_up", "times": 3})),
    ("turn the volume down by 5", ("media", {"action": "volume_down", "times": 5})),
    ("scroll down", ("scroll", {"direction": "down", "amount": 5})),
    ("scroll up 3", ("scroll", {"direction": "up", "amount": 3})),
    ("open spotify", ("open_app", {"name": "spotify"})),
    ("can you open Discord", ("open_app", {"name": "Discord"})),
    ("open youtube.com", ("open_url", {"url": "youtube.com"})),
    ("search for cheap flights from nyc to la", ("web_search", {"query": "cheap flights from nyc to la"})),
    ("type hello world", ("type", {"text": "hello world"})),
    ("press ctrl + shift + t", ("press", {"keys": "ctrl+shift+t"})),
    ("minimize", ("window", {"action": "minimize"})),
    ("close discord", ("window", {"action": "close", "window": "discord"})),
    ("switch to chrome", ("switch_to", {"window": "chrome"})),
])
def test_matches(text, call):
    q = parse(text)
    assert q is not None and q.calls[0] == call


@pytest.mark.parametrize("text", [
    "open discord and message spo0kydise saying yo",
    "type a reply to Anna",
    "play despacito",
    "search for jev in discord",
    "what's on my screen?",
    "open a new document in word",
    "again",                       # nothing to repeat yet
    "close it",                    # close what?
])
def test_left_for_the_ai(text):
    assert parse(text) is None


def test_press_only_takes_real_keys():
    from desktop import instant

    assert instant.parse("press ctrl+t").calls == [("press", {"keys": "ctrl+t"})]
    assert instant.parse("press page down").calls == [("press", {"keys": "pagedown"})]
    assert instant.parse("press the play button") is None      # something to click: ask the AI
