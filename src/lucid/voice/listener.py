"""Continuous microphone listener for voice mode.

Opens the default input device at 16 kHz mono float32 with one 30 ms frame
per PortAudio callback, measures each frame's level and feeds the
``Segmenter``. When a sentence is finished, ``on_utterance(samples, seconds)``
is called on the PortAudio thread; the caller should only queue the samples
there.

``mute()`` drops everything heard until ``unmute()`` plus ``mute_tail_ms``:
Lucid mutes the listener while it speaks so its own voice is never taken as
a command.

Privacy: only the pre-roll (300 ms) and the sentence in progress are held,
in memory. Nothing is written to disk and no audio reaches the log.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from lucid.voice.recorder import _concat
from lucid.voice.segmenter import Segmenter, SegmenterConfig

log = logging.getLogger("lucid.voice.listener")


def _level(frame: Any) -> float:
    """RMS level of one frame of float32 samples."""
    import numpy as np

    data = np.asarray(frame, dtype=np.float32).reshape(-1)
    if data.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(data))))


class ContinuousListener:
    def __init__(
        self,
        on_utterance: Callable[[Any, float], None],
        config: SegmenterConfig | None = None,
        mute_tail_ms: int = 400,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config or SegmenterConfig()
        self._segmenter = Segmenter(self.config)
        self._on_utterance = on_utterance
        self._mute_tail = mute_tail_ms / 1000
        self._clock = clock
        self._muted = False
        self._unmute_at = 0.0
        self._lock = threading.Lock()
        self._stream: Any | None = None

    @property
    def listening(self) -> bool:
        return self._stream is not None

    @property
    def muted(self) -> bool:
        return self._muted or self._clock() < self._unmute_at

    def start(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        with self._lock:
            self._segmenter.reset()
        stream = sd.InputStream(
            samplerate=self.config.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=self.config.frame_samples,
            callback=self._on_audio,
        )
        stream.start()
        self._stream = stream
        log.info("continuous listening started")

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()
            log.info("continuous listening stopped")
        with self._lock:
            self._segmenter.reset()

    def mute(self) -> None:
        with self._lock:
            self._muted = True
            self._segmenter.reset()

    def unmute(self) -> None:
        with self._lock:
            self._muted = False
            self._unmute_at = self._clock() + self._mute_tail
            self._segmenter.reset()

    def _on_audio(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        """PortAudio callback: one frame in, maybe one finished sentence out."""
        if status:
            log.debug("input status: %s", status)
        with self._lock:
            if self.muted:
                return
            frame = indata.copy()
            finished = self._segmenter.feed(frame, _level(frame))
        if finished:
            audio = _concat(finished)
            self._on_utterance(audio, len(audio) / self.config.sample_rate)
