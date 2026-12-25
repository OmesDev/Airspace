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
