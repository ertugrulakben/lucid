"""Read short replies aloud with the operating system's voices.

Uses Qt's own ``QTextToSpeech`` (part of PySide6), so there is no extra
package and nothing leaves the machine. On Windows the ``winrt`` engine
carries the modern voices (for example a Turkish voice) and ``sapi`` the
older desktop ones; the first engine with a voice for the reply's language
wins. When no voice matches, nothing is spoken and ``unavailable`` says
which language was missing.

``speaking_changed`` lets the voice controller mute the microphone while
Lucid talks, so its own voice is never taken as a command.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("lucid.voice.speaker")

ENGINE_ORDER = ("winrt", "sapi")
MAX_SPOKEN_CHARS = 240

_CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`]*`")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")
_MARKUP = re.compile(r"[*_#>|]+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def spoken_summary(reply: str, max_chars: int = MAX_SPOKEN_CHARS) -> str:
    """Short, speakable form of a reply: its first two sentences, no code or links."""
    text = _CODE_BLOCK.sub(" ", reply or "")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("[")]
    text = " ".join(lines)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub(" ", text)
    text = _INLINE_CODE.sub(" ", text)
    text = _MARKUP.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    sentences = _SENTENCE_END.split(text)
    short = " ".join(sentences[:2]).strip()
    if len(short) > max_chars:
        cut = short[:max_chars].rsplit(" ", 1)[0]
        short = cut.rstrip(",;:") + "…"
    return short


def _default_engine(name: str) -> Any:
    from PySide6.QtTextToSpeech import QTextToSpeech

    return QTextToSpeech(name)


def _available_engines() -> list[str]:
    try:
        from PySide6.QtTextToSpeech import QTextToSpeech
    except ImportError:
        return []
    return list(QTextToSpeech.availableEngines())


class Speaker(QObject):
    speaking_changed = Signal(bool)
    unavailable = Signal(str)  # language code with no system voice

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        engine_factory: Callable[[str], Any] = _default_engine,
        engines: Callable[[], list[str]] = _available_engines,
    ) -> None:
        super().__init__(parent)
        self._engine_factory = engine_factory
        self._engines = engines
        self._cache: dict[str, Any] = {}
        self._voices: dict[str, tuple[str, Any]] | None = None
        self._active: Any | None = None

    def _engine(self, name: str) -> Any:
        engine = self._cache.get(name)
        if engine is None:
            engine = self._engine_factory(name)
            engine.stateChanged.connect(self._on_state)
            self._cache[name] = engine
        return engine

    def _voice_map(self) -> dict[str, tuple[str, Any]]:
        """language -> (engine name, locale), first engine in ENGINE_ORDER wins."""
        if self._voices is None:
            found: dict[str, tuple[str, Any]] = {}
            names = [n for n in ENGINE_ORDER if n in self._engines()]
            for name in names:
                try:
                    engine = self._engine(name)
                    for locale in engine.availableLocales():
                        lang = locale.name().split("_")[0].lower()
                        found.setdefault(lang, (name, locale))
                except Exception as exc:
                    log.debug("speech engine %s unusable (%s)", name, type(exc).__name__)
            self._voices = found
            log.info("speech voices: %s", ",".join(sorted(found)) or "none")
        return self._voices

    def can_speak(self, language: str) -> bool:
        return (language or "").lower() in self._voice_map()

    def speak(self, text: str, language: str) -> bool:
        """Say ``text`` in ``language``; False when there is nothing to say or no voice."""
        if not text:
            return False
        choice = self._voice_map().get((language or "").lower())
        if choice is None:
            self.unavailable.emit(language or "?")
            return False
        name, locale = choice
        self.stop()
        engine = self._engine(name)
        engine.setLocale(locale)
        self._active = engine
        engine.say(text)
        log.info("speaking chars=%d language=%s engine=%s", len(text), language, name)
        return True

    def stop(self) -> None:
        if self._active is not None:
            self._active.stop()

    def _on_state(self, state: Any) -> None:
        from PySide6.QtTextToSpeech import QTextToSpeech

        self.speaking_changed.emit(state == QTextToSpeech.State.Speaking)
