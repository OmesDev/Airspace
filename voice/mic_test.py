"""The mic test in the first-run setup: how loud is it, and has it heard you yet?

Everything stays in memory on this PC. Nothing is recorded, saved or sent.
"""

from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

QUIETEST, LOUDEST = -60.0, -15.0    # dB: the two ends of the meter
SPEECH = -45.0                      # speech is louder than this...
ABOVE_ROOM = 14.0                   # ...and this much louder than the room usually is
ROOM_PIECES = 75                    # judged over the last 3 seconds, pauses between words included
CHUNKS_NEEDED = 8                   # about a third of a second of it
WARM_UP = 10                        # first pieces to ignore: mics start with silence or a click
FORGOTTEN_AFTER = 3.0               # seconds without the page asking: close the mic


class MicTest:
    def __init__(self, device: str = "", mic=None) -> None:
        self.error = ""
        self.heard = False
        self._level = 0.0
        self._recent: deque[float] = deque(maxlen=ROOM_PIECES)
        self._speech = 0
        self._pieces = 0
        self._asked = time.monotonic()
        if mic is None:
            from voice.live_mic import LiveMic

            mic = LiveMic(self.feed, device=device)
        self._mic = mic

    def start(self) -> None:
        try:
            self._mic.start()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__

    def stop(self) -> None:
        self._mic.stop()

    def feed(self, audio: bytes) -> None:
        """One 40 ms piece of sound from the microphone."""
        samples = np.frombuffer(audio, np.int16).astype(np.float32) / 32768
        rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
        db = 20 * np.log10(max(rms, 1e-5))
        self._pieces += 1
        if self._pieces > WARM_UP:
            self._recent.append(db)
            room = float(np.percentile(self._recent, 20))
            if db > SPEECH and db > room + ABOVE_ROOM:
                self._speech += 1
                self.heard = self.heard or self._speech >= CHUNKS_NEEDED
        level = min(1.0, max(0.0, (db - QUIETEST) / (LOUDEST - QUIETEST)))
        self._level = max(level, self._level * 0.8)      # falls back smoothly
        if time.monotonic() - self._asked > FORGOTTEN_AFTER:
            self._asked = float("inf")
            threading.Thread(target=self.stop, daemon=True).start()   # not from the audio thread

    def state(self) -> dict:
        self._asked = time.monotonic()
        return {"level": round(float(self._level), 3), "heard": self.heard, "error": self.error}
