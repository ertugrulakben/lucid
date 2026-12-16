"""Find where one spoken sentence starts and ends in a live microphone feed.

Pure Python, no audio library: the listener hands in fixed-size frames (30 ms
by default) together with each frame's RMS level, and gets back a finished
utterance once the speaker has been quiet for ``end_silence_ms``.

How a frame is judged: the background noise level follows the quietest recent
frames. Every frame, speech or not, can pull it down at once, and it rises by
at most ``floor_rise`` per frame (0.3 %, about doubling in 7 s), so a steady
hum (fan, air conditioning) stops counting as speech after a few seconds while
the short pauses inside speech keep it low. A frame is speech when its level is
above both ``min_level`` and ``start_ratio`` times that noise level. The floor
never drops below ``min_level / start_ratio``. Speech starts after
``start_frames`` speech frames in a row, and the ``pre_roll_ms`` before it is
kept so the first syllable is not clipped. An utterance with less than
``min_speech_ms`` of speech is dropped as a click or a cough; one that reaches
``max_seconds`` is cut and returned.

The segmenter keeps only the pre-roll and the utterance in progress; finished
utterances belong to the caller.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any


@dataclass
class SegmenterConfig:
    sample_rate: int = 16_000
    frame_ms: int = 30
    end_silence_ms: int = 800
    pre_roll_ms: int = 300
    # A quick one-syllable stop word ("dur", "stop") has only about 150-250 ms
    # of voiced sound; a click or a knock lasts one or two frames.
    min_speech_ms: int = 150
    max_seconds: float = 60.0
    start_frames: int = 2
    start_ratio: float = 3.0
    min_level: float = 0.01
    floor_rise: float = 0.003

    @property
    def frame_samples(self) -> int:
        return self.sample_rate * self.frame_ms // 1000


class Segmenter:
    def __init__(self, config: SegmenterConfig | None = None) -> None:
        self.config = config or SegmenterConfig()
        cfg = self.config
        self._pre_roll: deque[Any] = deque(maxlen=max(1, cfg.pre_roll_ms // cfg.frame_ms))
        self._max_frames = max(1, int(cfg.max_seconds * 1000) // cfg.frame_ms)
        self._end_frames = max(1, cfg.end_silence_ms // cfg.frame_ms)
        self._min_voiced = max(1, cfg.min_speech_ms // cfg.frame_ms)
        self._floor_min = cfg.min_level / cfg.start_ratio
        self.noise_floor = self._floor_min
        self._utterance: list[Any] | None = None
        self._run = 0  # speech frames in a row while waiting to start
        self._silence = 0
        self._voiced = 0

    @property
    def in_speech(self) -> bool:
        return self._utterance is not None

    def threshold(self) -> float:
        return max(self.config.min_level, self.noise_floor * self.config.start_ratio)

    def reset(self) -> None:
        """Drop the pre-roll and any utterance in progress (noise floor is kept)."""
        self._pre_roll.clear()
        self._utterance = None
        self._run = 0
        self._silence = 0
        self._voiced = 0

    def feed(self, frame: Any, level: float) -> list[Any] | None:
        """Add one frame; return the frames of a finished utterance, else None."""
        speech = level > self.threshold()
        rising = self.noise_floor * (1 + self.config.floor_rise)
        self.noise_floor = max(self._floor_min, min(level, rising))
        if self._utterance is None:
            if not speech:
                self._run = 0
                self._pre_roll.append(frame)
                return None
            self._run += 1
            if self._run < self.config.start_frames:
                self._pre_roll.append(frame)
                return None
            self._utterance = [*self._pre_roll, frame]
            self._pre_roll.clear()
            self._voiced = self._run
            self._silence = 0
            self._run = 0
            return self._check_length()

        self._utterance.append(frame)
        if speech:
            self._voiced += 1
            self._silence = 0
        else:
            self._silence += 1
            if self._silence >= self._end_frames:
                return self._finish()
        return self._check_length()

    def flush(self) -> list[Any] | None:
        """End the stream: return the utterance in progress if it is long enough."""
        if self._utterance is None:
            return None
        return self._finish()

    def _check_length(self) -> list[Any] | None:
        if self._utterance is not None and len(self._utterance) >= self._max_frames:
            return self._finish()
        return None

    def _finish(self) -> list[Any] | None:
        frames, voiced = self._utterance, self._voiced
        self.reset()
        if frames is None or voiced < self._min_voiced:
            return None
        return frames
