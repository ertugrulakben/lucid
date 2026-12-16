"""Microphone capture for push-to-talk, kept in memory only.

The overlay starts a recording when the user presses the mic button (or holds
the push-to-talk key) and stops it on release. Samples arrive from
``sounddevice`` (PortAudio) on its own callback thread at 16 kHz mono float32,
the format faster-whisper expects, and are collected in a list in memory.

Privacy rules (see VoiceSettings):
- Nothing is written to disk: no WAV file, no temp file. ``stop()`` hands the
  samples to the caller as one array and drops its own reference.
- The log keeps only durations, never audio.
- ``max_seconds`` caps how much audio one press can collect; extra samples are
  dropped and ``truncated`` is set.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

log = logging.getLogger("lucid.voice.recorder")

SAMPLE_RATE = 16_000


def is_available() -> bool:
    """True when the optional ``sounddevice`` dependency can be imported."""
    try:
        import sounddevice  # noqa: F401  (import check only)
    except (ImportError, OSError):  # OSError: the PortAudio library itself is missing
        return False
    return True


def _concat(chunks: list[Any]) -> Any:
    """Join the captured blocks into one 1-D float32 array."""
    import numpy as np

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).reshape(-1).astype(np.float32, copy=False)


class Recorder:
    """One push-to-talk capture at a time."""

    def __init__(self, max_seconds: float = 60.0, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self.max_frames = int(max_seconds * sample_rate)
        self.truncated = False
        self._chunks: list[Any] = []
        self._frames = 0
        self._lock = threading.Lock()
        self._stream: Any | None = None

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        """Open the default input device and start collecting samples."""
        if self._stream is not None:
            return
        import sounddevice as sd

        with self._lock:
            self._chunks = []
            self._frames = 0
            self.truncated = False
        stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            callback=self._on_audio,
        )
        stream.start()
        self._stream = stream

    def _on_audio(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        """PortAudio callback: keep a copy of the block, up to ``max_frames``."""
        if status:
            log.debug("input status: %s", status)
        with self._lock:
            room = self.max_frames - self._frames
            if room <= 0:
                self.truncated = True
                return
            if frames > room:
                self.truncated = True
                self._chunks.append(indata[:room].copy())
                self._frames += room
            else:
                self._chunks.append(indata.copy())
                self._frames += frames

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()

    def stop(self) -> tuple[Any, float]:
        """Stop capturing; return ``(samples, seconds)`` and forget the samples."""
        self._close_stream()
        with self._lock:
            chunks, self._chunks = self._chunks, []
            frames, self._frames = self._frames, 0
        return _concat(chunks), frames / self.sample_rate

    def discard(self) -> None:
        """Stop capturing and drop whatever was collected."""
        self._close_stream()
        with self._lock:
            self._chunks = []
            self._frames = 0
