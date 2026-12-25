"""Saves what you choose in the app.

- Choices (provider, model, speed...) go to settings.json, layered over config.yaml.
- API keys go to .env (local only, ignored by git) and into the running process, so a
  new key works immediately.

Both files are in the project folder, or in %LOCALAPPDATA%\\Airspace when installed (paths.py).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from config import Config
from paths import DATA

SETTINGS_FILE = DATA / "settings.json"
GEMINI_KEY = "GEMINI_API_KEY"
ENV_FILE = DATA / ".env"


def apply_user_settings(cfg: Config, path: Path = SETTINGS_FILE) -> None:
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    agent = data.get("agent", {})
    for field in ("confirm", "hide_from_capture"):
        if field in agent:
            setattr(cfg.agent, field, agent[field])
    voice = data.get("voice", {})
    for field in ("talk", "hold_keys", "input_device"):
        if field in voice:
            setattr(cfg.voice, field, voice[field])


def save_user_settings(cfg: Config, path: Path = SETTINGS_FILE) -> None:
    data = {
        "agent": {"confirm": cfg.agent.confirm, "hide_from_capture": cfg.agent.hide_from_capture},
        "voice": {"talk": cfg.voice.talk, "hold_keys": cfg.voice.hold_keys,
                  "input_device": cfg.voice.input_device},
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_keys(path: Path = ENV_FILE) -> None:
    """Load .env into the environment; values in .env win over empty system ones."""
    from dotenv import dotenv_values

    if path.exists():
        for k, v in dotenv_values(path).items():
            if v:
                os.environ[k] = v


def get_key(name: str) -> str:
    return os.environ.get(name, "").strip()


def save_keys(keys: dict[str, str], path: Path = ENV_FILE) -> None:
    from dotenv import set_key, unset_key

    path.touch(exist_ok=True)
    for name, value in keys.items():
        value = value.strip()
        if value:
            set_key(str(path), name, value, quote_mode="never")
            os.environ[name] = value
        else:
            unset_key(str(path), name, quote_mode="never")
            os.environ.pop(name, None)
