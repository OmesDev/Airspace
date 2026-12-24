"""Grabs the primary monitor and downscales it for the model."""

from __future__ import annotations

from PIL import Image

from schema import Observation


def downscale(image: Image.Image, max_width: int) -> Image.Image:
    if image.width <= max_width:
        return image
    height = round(image.height * max_width / image.width)
    return image.resize((max_width, height), Image.LANCZOS)


class ScreenCapture:
    def __init__(self, max_width: int = 1280) -> None:
        import mss

        self.max_width = max_width
        self._sct = mss.mss()

    def _grab(self) -> Image.Image:
        # monitors[1] is the primary monitor; pyautogui also targets it at (0, 0).
        raw = self._sct.grab(self._sct.monitors[1])
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    def capture(self) -> Observation:
        return self._observe(self._grab())

    def _observe(self, full: Image.Image) -> Observation:
        return Observation(
            image=downscale(full, self.max_width),
            screen_width=full.width,
            screen_height=full.height,
        )
