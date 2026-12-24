"""The microphone as a live stream: small chunks, handed over as they're recorded."""

from __future__ import annotations

from typing import Callable

CHUNK_SECONDS = 0.04


class LiveMic:
    def __init__(self, on_audio: Callable[[bytes], None], sample_rate: int = 16000,
                 device: str = "") -> None:
        self.on_audio = on_audio
        self.sample_rate = sample_rate
        self.device = device            # microphone name; empty = Windows default
        self._stream = None

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

        from voice.devices import resolve

        stream = sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="int16",
                                blocksize=int(self.sample_rate * CHUNK_SECONDS),
                                device=resolve(self.device),
                                callback=lambda data, *_: self.on_audio(data[:, 0].tobytes()))
        stream.start()
        self._stream = stream

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream:
            stream.stop()
            stream.close()
