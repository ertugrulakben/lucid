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

With ``device`` set to ``cuda`` the model runs on an NVIDIA card. CTranslate2
loads cuBLAS through the process ``PATH``. On Windows the optional
``voice-cuda`` extra installs NVIDIA's cuBLAS (with NVRTC, which it requires)
as Python packages, and their ``bin`` folders (and cuDNN's, if installed by
hand) are put on this process's ``PATH`` before the model loads; nothing
outside the process changes. If the model cannot run on the card, it is
loaded on the CPU with ``int8`` instead (see ``Transcriber.fallback_reason``).
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from typing import Any, NoReturn

from lucid.voice.intents import normalize

log = logging.getLogger("lucid.voice.stt")

UI_LANGUAGES = ("tr", "en")

# NVIDIA packages whose bin folders go on the PATH, as folders under
# site-packages/nvidia: cuBLAS and NVRTC come with the voice-cuda extra, cuDNN
# only when installed by hand (docs/voice.md). Folders that are not there are
# skipped.
CUDA_LIBRARIES = ("cublas", "cudnn", "cuda_nvrtc")

# Used when the model cannot run on the card.
FALLBACK_DEVICE = "cpu"
FALLBACK_COMPUTE_TYPE = "int8"

# One second of silence at 16 kHz: enough to run the encoder once.
_WARM_UP_SAMPLES = 16_000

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


def add_cuda_library_dirs(device: str) -> list[str]:
    """Put the ``bin`` folders of installed NVIDIA packages on this process's PATH.

    Only on Windows with ``device`` ``cuda``, and only folders that exist and
    are not on PATH yet, so calling it again adds nothing. Only
    ``os.environ`` of this process changes. Returns the folders added.
    """
    if sys.platform != "win32" or device != "cuda":
        return []
    try:
        import nvidia
    except ImportError:
        return []
    current = os.environ.get("PATH", "")
    seen = {os.path.normcase(os.path.normpath(p)) for p in current.split(os.pathsep) if p}
    added: list[str] = []
    for root in getattr(nvidia, "__path__", []):
        for name in CUDA_LIBRARIES:
            folder = os.path.join(root, name, "bin")
            key = os.path.normcase(os.path.normpath(folder))
            if key in seen or not os.path.isdir(folder):
                continue
            seen.add(key)
            added.append(folder)
    if added:
        os.environ["PATH"] = os.pathsep.join([*added, current] if current else added)
        log.info("cuda libraries put on this process's path: %d folders", len(added))
    return added


# A library file named in a CUDA error, without its folder: the log keeps no paths.
_LIBRARY_FILE = re.compile(r"[\w.+-]+\.(?:dll|so(?:\.\d+)*)\b", re.IGNORECASE)


def _library_named_in(exc: BaseException) -> str | None:
    """The library file a CUDA error names (``cudnn_ops64_9.dll``), or None."""
    found = _LIBRARY_FILE.findall(str(exc))
    return found[-1] if found else None


def _warm_up(model: Any) -> None:
    """Run the encoder once, so a missing CUDA library fails now and not mid-sentence.

    Without cuBLAS the model still loads onto the card; CTranslate2 looks for
    the library on the first computation.
    """
    import numpy as np

    model.detect_language(np.zeros(_WARM_UP_SAMPLES, dtype=np.float32))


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
        # Name of the error that kept the model off the card; None while it
        # runs where the settings asked. Set once, when the model loads.
        self.fallback_reason: str | None = None
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _get_model(self) -> Any:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            return self._model

    def _load(self) -> Any:
        add_cuda_library_dirs(self.device)
        from faster_whisper import WhisperModel

        def build(device: str, compute_type: str) -> Any:
            return WhisperModel(
                self.model_name,
                device=device,
                compute_type=compute_type,
                local_files_only=not self.allow_download,
            )

        try:
            model = build(self.device, self.compute_type)
            if self.device == "cuda":
                _warm_up(model)
        except Exception as exc:
            if self.device != "cuda":
                self._not_loaded(exc)
            cuda_error = type(exc).__name__
            library = _library_named_in(exc)
            try:
                model = build(FALLBACK_DEVICE, FALLBACK_COMPUTE_TYPE)
            except Exception as cpu_exc:
                self._not_loaded(cpu_exc)
            self.fallback_reason = cuda_error
            self.device, self.compute_type = FALLBACK_DEVICE, FALLBACK_COMPUTE_TYPE
            log.warning(
                "speech model %s could not run on cuda (%s); using cpu int8",
                self.model_name,
                f"{cuda_error}: {library}" if library else cuda_error,
            )
            return model
        log.info(
            "speech model loaded: %s (%s, %s)", self.model_name, self.device, self.compute_type
        )
        return model

    def _not_loaded(self, exc: Exception) -> NoReturn:
        if self.allow_download:
            raise exc
        log.info(
            "speech model %s not loaded from the local cache (%s)",
            self.model_name,
            type(exc).__name__,
        )
        raise ModelNotAvailable(self.model_name) from exc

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
