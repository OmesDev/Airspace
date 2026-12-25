"""Settings, typed commands, key names and screen coordinates."""

import pytest
from PIL import Image

import settings_store
from config import load_config
from control.executor import normalize_key
from inbox import Inbox
from schema import Observation, UserInput


def test_default_config_loads():
    cfg = load_config("config.yaml")
    assert cfg.agent.live_model == "gemini-live-1" and cfg.agent.confirm == "risky"


def test_settings_round_trip_and_old_files_still_load(tmp_path, monkeypatch):
    cfg = load_config("config.yaml")
    cfg.agent.confirm, cfg.voice.input_device = "never", "USB mic"
    path = tmp_path / "settings.json"
    settings_store.save_user_settings(cfg, path)
    fresh = load_config("config.yaml")
    settings_store.apply_user_settings(fresh, path)
    assert (fresh.agent.confirm, fresh.voice.input_device) == ("never", "USB mic")

    path.write_text('{"brain": {"provider": "openrouter"}, "agent": {"mode": "buttons", "confirm": "all"}}')
    settings_store.apply_user_settings(fresh, path)          # from before it was live only
    assert fresh.agent.confirm == "all"

    env = tmp_path / ".env"
    monkeypatch.delenv("SOME_TEST_KEY", raising=False)
    settings_store.save_keys({"SOME_TEST_KEY": " abc "}, env)
    assert "SOME_TEST_KEY=abc" in env.read_text() and settings_store.get_key("SOME_TEST_KEY") == "abc"
    settings_store.save_keys({"SOME_TEST_KEY": ""}, env)
    assert "SOME_TEST_KEY" not in env.read_text()


def test_typed_lines_are_routed():
    inbox = Inbox()
    for line in ("open chrome", "", "/confirm never", "stop", "quit"):
        inbox.put_line(line)
    events = [inbox.get(0) for _ in range(5)]
    assert [e.kind for e in events] == ["input", "activate", "command", "end", "quit"]
    assert events[2].command == {"confirm": "never"} and inbox.quit_requested


def test_key_aliases():
    assert normalize_key("Return") == "enter" and normalize_key("CMD") == "win"


def test_coordinate_scaling():
    obs = Observation(Image.new("RGB", (1280, 720)), screen_width=2560, screen_height=1440)
    assert obs.to_screen(640, 360) == (1280, 720)
    assert obs.to_screen(5000, -5) == (2559, 0)              # clamped onto the screen


def test_user_input_needs_something():
    with pytest.raises(ValueError):
        UserInput()


def test_installed_copy_keeps_your_files_outside_the_app_folder(tmp_path, monkeypatch):
    import paths

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_folder(installed=True) == tmp_path / "Airspace"
    assert (tmp_path / "Airspace").is_dir()
    assert paths.data_folder(installed=False) == paths.APP


def _sound(loudness: float, chunks: int) -> list[bytes]:
    import numpy as np

    wave = np.sin(np.arange(640) / 5) * loudness * 32767
    return [wave.astype(np.int16).tobytes()] * chunks


def test_mic_test_hears_speech_but_not_silence_or_a_steady_hum():
    from voice.mic_test import MicTest

    silent, humming, noisy, talking = (MicTest(mic=object()) for _ in range(4))
    for i in range(200):                 # a cheap mic: its noise wanders between about -53 and -41 dB
        noisy.feed(_sound((0.003, 0.008, 0.0125, 0.008)[i // 3 % 4], 1)[0])
    assert not noisy.heard
    for piece in _sound(0.0, 100):
        silent.feed(piece)
    for piece in _sound(0.0, 5) + _sound(0.05, 100):     # mics often start with a moment of silence
        humming.feed(piece)
    for piece in _sound(0.001, 20) + _sound(0.1, 10):
        talking.feed(piece)
    assert silent.state() == {"level": 0.0, "heard": False, "error": ""}
    assert not humming.heard
    assert talking.heard and talking.state()["level"] > 0.5


def test_mic_test_reports_a_microphone_that_wont_open_and_closes_a_forgotten_one():
    import time

    from voice.mic_test import MicTest

    class Mic:
        stopped = False

        def start(self):
            raise OSError("device in use")

        def stop(self):
            self.stopped = True

    mic = Mic()
    test = MicTest(mic=mic)
    test.start()
    assert test.state()["error"] == "device in use"
    test._asked -= 10                    # the page went away without stopping it
    test.feed(_sound(0.0, 1)[0])
    time.sleep(0.2)
    assert mic.stopped


def test_talk_keys_do_nothing_during_the_mic_test():
    from types import SimpleNamespace

    from app import Engine

    engine = SimpleNamespace(ui=SimpleNamespace(testing_mic=True))    # anything more would fail
    assert Engine.talk_start(engine) is None
