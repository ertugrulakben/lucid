"""Local speech-to-text for voice mode (faster-whisper).

faster-whisper runs Whisper speech models through CTranslate2, on the CPU by
default. It is the optional ``voice`` extra; without it ``is_available()``
returns False.

The model is not shipped with Lucid. faster-whisper loads it from the Hugging
Face cache; sizes of ``model.bin`` on the Hub: base 145 MB, small 484 MB,
medium 1.53 GB, large-v3-turbo 1.62 GB. With ``allow_download`` false the
model is opened with ``local_files_only=True`` and a missing model raises
``ModelNotAvailable`` instead of starting a download.

Audio is passed to the model as an in-memory array, never as a file path. The
log keeps the text length and language, never the text.

Whisper invents text on noise or silence (video outros, subtitle credits).
Continuous listening would send that as a command, so pieces the model itself
marks as probably not speech are dropped, and so are the well-known invented
sentences.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

from lucid.voice.intents import normalize

log = logging.getLogger("lucid.voice.stt")

UI_LANGUAGES = ("tr", "en")

# A piece is dropped when the model thinks it is probably not speech and is
# also unsure of the words (the thresholds faster-whisper itself uses).
NO_SPEECH_PROB = 0.6
LOW_LOGPROB = -1.0

# Sentences Whisper is known to invent on noise, normalised (see intents.normalize).
INVENTED = frozenset(
    {
        "izlediğiniz için teşekkürler",
        "izlediğiniz için teşekkür ederim",
        "izlediğiniz için teşekkür ederiz",
        "abone olmayı unutmayın",
        "bir sonraki videoda görüşmek üzere",
        "altyazı m k",
        "altyazı mk",
        "thank you for watching",
        "thanks for watching",
        "please subscribe",
        "subtitles by the amara org community",
    }
)


@dataclass
class Transcript:
    text: str
    language: str | None


class ModelNotAvailable(RuntimeError):
    """The speech model is not in the local cache and downloads are off."""


def is_available() -> bool:
    """True when the optional ``faster_whisper`` dependency can be imported."""
    try:
        import faster_whisper  # noqa: F401  (import check only)
    except ImportError:
        return False
    return True


def resolve_language(setting: str, ui_locale: str) -> str | None:
    """Language code for the model, or None to let it detect the language.

    ``setting`` empty follows the UI locale when it is Turkish or English;
    ``auto`` always detects; a list such as ``tr,en`` detects among those
    languages only; anything else is passed through.
    """
    value = (setting or "").replace(" ", "").strip().lower()
    if value == "auto":
        return None
    if value:
        return value
    base = (ui_locale or "").replace("_", "-").split("-")[0].lower()
    return base if base in UI_LANGUAGES else None


def _allowed(language: str | None) -> list[str]:
    """The languages of a ``tr,en`` style list; empty for one language or none."""
    if not language or "," not in language:
        return []
    return [code for code in language.split(",") if code]


def _best_allowed(info: Any, allowed: list[str]) -> str:
    """The allowed language the model found most likely."""
    probs = dict(getattr(info, "all_language_probs", None) or [])
    return max(allowed, key=lambda code: probs.get(code, 0.0))


class Transcriber:
    """Lazily loaded faster-whisper model, shared by every sentence and press."""

    def __init__(
        self,
        model: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        allow_download: bool = False,
    ) -> None:
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.allow_download = allow_download
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                try:
                    self._model = WhisperModel(
                        self.model_name,
                        device=self.device,
                        compute_type=self.compute_type,
                        local_files_only=not self.allow_download,
                    )
                except Exception as exc:
                    if self.allow_download:
                        raise
                    log.info(
                        "speech model %s not loaded from the local cache (%s)",
                        self.model_name,
                        type(exc).__name__,
                    )
                    raise ModelNotAvailable(self.model_name) from exc
                log.info("speech model loaded: %s (%s)", self.model_name, self.compute_type)
            return self._model

    def preload(self) -> None:
        """Load the model now so the first sentence is not slowed by it."""
        self._get_model()

    def transcribe(self, audio: Any, language: str | None) -> str:
        """Turn 16 kHz mono float32 samples into text."""
        return self.transcribe_detail(audio, language).text

    def transcribe_detail(self, audio: Any, language: str | None) -> Transcript:
        """Text plus the language the model used.

        ``language`` None detects the language; a list such as ``tr,en``
        detects and, when the model picks another language (short sentences
        are often taken for a third one), transcribes again in the most likely
        listed language. Only the detection runs twice: the first result is
        never decoded.
        """
        model = self._get_model()
        allowed = _allowed(language)
        if len(allowed) == 1:
            language, allowed = allowed[0], []
        first = None if allowed else language
        segments, info = model.transcribe(audio, language=first, beam_size=5, vad_filter=True)
        if allowed and getattr(info, "language", None) not in allowed:
            best = _best_allowed(info, allowed)
            segments, info = model.transcribe(audio, language=best, beam_size=5, vad_filter=True)
        kept: list[str] = []
        dropped = 0
        for seg in segments:
            piece = (seg.text or "").strip()
            if not piece:
                continue
            no_speech = getattr(seg, "no_speech_prob", 0.0) or 0.0
            logprob = getattr(seg, "avg_logprob", 0.0) or 0.0
            if no_speech > NO_SPEECH_PROB and logprob < LOW_LOGPROB:
                dropped += 1
                continue
            kept.append(piece)
        text = " ".join(kept).strip()
        if text and (not normalize(text) or normalize(text) in INVENTED):
            dropped += 1
            text = ""
        used = getattr(info, "language", None) or (None if allowed else language)
        log.info("transcribed chars=%d language=%s dropped=%d", len(text), used or "?", dropped)
        return Transcript(text=text, language=used)
