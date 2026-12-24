"""Shared data types."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image


class StopRequested(Exception):
    """Raised when the user (or the mouse failsafe) asks the agent to stop."""


@dataclass
class UserInput:
    """Something you typed, or live=True: you started talking (the audio itself is already
    streaming to the model)."""

    text: str | None = None
    live: bool = False

    def __post_init__(self) -> None:
        if not self.text and not self.live:
            raise ValueError("UserInput needs text or live=True")


@dataclass
class Observation:
    """A screenshot, downscaled for the model, plus how to map back to the real screen."""

    image: Image.Image
    screen_width: int
    screen_height: int

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    @property
    def scale(self) -> float:
        """Real screen pixels per screenshot pixel."""
        return self.screen_width / self.image.width

    def to_screen(self, x: int, y: int) -> tuple[int, int]:
        sx = round(x * self.screen_width / self.image.width)
        sy = round(y * self.screen_height / self.image.height)
        return (
            min(max(sx, 0), self.screen_width - 1),
            min(max(sy, 0), self.screen_height - 1),
        )

    def jpeg_bytes(self, quality: int = 82) -> bytes:
        """About 4x smaller than PNG for screenshots: a faster upload each step."""
        buf = io.BytesIO()
        self.image.convert("RGB").save(buf, format="JPEG", quality=quality)
        return buf.getvalue()
