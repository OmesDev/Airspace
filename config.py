"""Loads config.yaml into typed settings."""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import yaml

CONFIRM_MODES = ("risky", "all", "never")
TALK_MODES = ("hold", "hands_free")


@dataclass
class AgentConfig:
    live_model: str = "gemini-live-1"   # the Gemini Live model
    max_steps: int = 30                 # steps without finishing a part of the job before it gives up
    confirm: str = "risky"              # risky | all | never
    hide_from_capture: bool = True      # hide Airspace's windows from all screenshots (yours too)
    screenshot_max_width: int = 1280
    takeover_threshold_px: int = 0      # > 0: moving the mouse this far pauses it; 0 = never
    double_esc_seconds: float = 0.6     # two Esc presses within this = end session
    activation_hotkey: str = "<ctrl>+<alt>+<space>"   # pynput format; hands-free only
    session_idle_minutes: float = 5     # end the session (and stop the mic) after this
    save_logs: bool = True
    runs_dir: str = "runs"

    def __post_init__(self) -> None:
        if self.confirm not in CONFIRM_MODES:
            raise ValueError(f"agent.confirm must be one of {CONFIRM_MODES}")


@dataclass
class VoiceConfig:
    enabled: bool = True
    talk: str = "hold"                  # hold = hold hold_keys to talk | hands_free = mic open in a session
    hold_keys: str = "ctrl+alt"
    input_device: str = ""              # microphone name; empty = Windows default
    sample_rate: int = 16000

    def __post_init__(self) -> None:
        if self.talk not in TALK_MODES:
            raise ValueError(f"voice.talk must be one of {TALK_MODES}")


@dataclass
class Config:
    agent: AgentConfig
    voice: VoiceConfig


def _section(cls, raw: dict[str, Any] | None, name: str, path: Path):
    raw = raw or {}
    unknown = set(raw) - {f.name for f in fields(cls)}
    if unknown:
        raise ValueError(f"Unknown {name} settings in {path}: {sorted(unknown)}")
    return cls(**raw)


def load_config(path: str | Path = "config.yaml") -> Config:
    path = Path(path)
    raw: dict[str, Any] = {}
    if path.exists():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Config(
        agent=_section(AgentConfig, raw.get("agent"), "agent", path),
        voice=_section(VoiceConfig, raw.get("voice"), "voice", path),
    )
