"""Voice controller between the overlay and ``lucid.voice``.

Two modes (``settings.voice.mode``):

- ``continuous``: ``toggle_listening()`` turns the microphone on and off.
  Every finished sentence is transcribed on a worker thread, one at a time,
  and comes back on the Qt main thread as ``utterance(text, language)``.
  The AppController decides what to do with it (stop word, confirmation
  dialog, or a normal prompt through the overlay's Enter path).
- ``push_to_talk``: ``start()`` / ``stop()`` around one press; the text
  comes back as ``text_ready`` and the overlay puts it in the prompt.

This class never submits anything itself. It also owns the speaker that
reads replies aloud, and mutes the microphone while it talks.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from lucid.i18n import get_locale
from lucid.voice import device as device_mod
from lucid.voice import recorder as recorder_mod
from lucid.voice import stt
from lucid.voice.segmenter import SegmenterConfig

log = logging.getLogger("lucid.ui.voice_input")

# A push-to-talk press shorter than this is treated as an accidental tap.
MIN_SECONDS = 0.3

_STOP = object()


def _spawn_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="lucid-voice-stt", daemon=True).start()


class VoiceInput(QObject):
    # push-to-talk
    text_ready = Signal(str)
    state_changed = Signal(str)  # "idle" | "listening" | "transcribing"
    # continuous
    utterance = Signal(str, str)  # text, language ("" when unknown)
    listening_changed = Signal(bool)
    # both
    failed = Signal(str)  # i18n key of the reason
    _done = Signal(str, str)  # push-to-talk result: text, error key; crosses threads
    _heard = Signal(str, str, str)  # continuous result: text, language, error key
    _notice = Signal(str)  # i18n key for the status line; crosses threads

    def __init__(
        self,
        settings: Any,
        parent: QObject | None = None,
        *,
        recorder: Any | None = None,
        transcriber: Any | None = None,
        listener_factory: Callable[..., Any] | None = None,
        speaker: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._voice = settings.voice
        self._recorder = recorder
        self._transcriber = transcriber
        self._listener_factory = listener_factory
        self._listener: Any | None = None
        self._speaker = speaker
        self._busy = False
        self._queue: queue.Queue[Any] = queue.Queue()
        self._last_language = ""
        self._fallback_told = False
        self._spawn: Callable[[Callable[[], None]], None] = _spawn_thread
        self._open_timeout = device_mod.OPEN_TIMEOUT
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.stop)
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._on_idle)
        self._done.connect(self._on_done)
        self._heard.connect(self._on_heard)
        self._notice.connect(self._on_notice)

    # ---------- state ----------

    @property
    def continuous(self) -> bool:
        return self._voice.mode != "push_to_talk"

    # The two safety switches are read here and nowhere else, from the
    # settings Lucid started with (voice settings need a restart).

    @property
    def auto_send_execute(self) -> bool:
        """Execute mode: send a heard sentence without Enter (off by default)."""
        return bool(self._voice.auto_send_execute)

    @property
    def confirm_by_voice(self) -> bool:
        """A spoken "yes" may allow a confirmation once (off by default)."""
        return bool(self._voice.confirm_by_voice)

    def unavailable_reason(self) -> str | None:
        """i18n key saying why voice input cannot start, or None when it can."""
        if not self._voice.enabled:
            return "voice-disabled"
        if self._voice.engine != "faster-whisper":
            return "voice-engine-unknown"
        if self._recorder is None and self._listener_factory is None:
            if not recorder_mod.is_available():
                return "voice-missing-extra"
        if self._transcriber is None and not stt.is_available():
            return "voice-missing-extra"
        return None

    @property
    def listening(self) -> bool:
        """True while the microphone is open (either mode)."""
        if self._listener is not None and self._listener.listening:
            return True
        return self._recorder is not None and self._recorder.recording

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def last_language(self) -> str:
        return self._last_language

    def _ensure_transcriber(self) -> Any:
        if self._transcriber is None:
            self._transcriber = stt.Transcriber(
                model=self._voice.model,
                device=self._voice.device,
                compute_type=self._voice.compute_type,
                allow_download=self._voice.allow_download,
            )
        return self._transcriber

    def _language(self) -> str | None:
        return stt.resolve_language(self._voice.language, get_locale())

    def _report_fallback(self, transcriber: Any) -> None:
        """Say once that the model runs on the CPU instead of the card (worker thread)."""
        if self._fallback_told or not getattr(transcriber, "fallback_reason", None):
            return
        self._fallback_told = True
        self._notice.emit("voice-cuda-fallback")

    @Slot(str)
    def _on_notice(self, key: str) -> None:
        self.failed.emit(key)

    # ---------- continuous ----------

    def toggle_listening(self) -> bool:
        """Turn continuous listening on or off; returns whether it is now on."""
        if self._listener is not None and self._listener.listening:
            self.stop_listening()
            return False
        return self.start_listening()

    def start_listening(self) -> bool:
        if self._listener is not None and self._listener.listening:
            return True
        reason = self.unavailable_reason()
        if reason:
            self.failed.emit(reason)
            return False
        if self._listener is None:
            config = SegmenterConfig(
                end_silence_ms=self._voice.end_silence_ms,
                max_seconds=float(self._voice.max_seconds),
            )
            factory = self._listener_factory
            if factory is None:
                from lucid.voice.listener import ContinuousListener

                factory = ContinuousListener
            self._listener = factory(self._enqueue, config)
        listener = self._listener
        try:
            # A driver that never returns must not freeze the overlay.
            device_mod.open_within(listener.start, listener.stop, self._open_timeout)
        except Exception as exc:
            log.warning("microphone could not be opened (%s)", type(exc).__name__)
            self.failed.emit("voice-mic-error")
            return False
        self._queue = queue.Queue()
        transcriber = self._ensure_transcriber()
        work_queue = self._queue
        self._spawn(lambda: self._worker(transcriber, work_queue))
        self._restart_idle_timer()
        self.listening_changed.emit(True)
        return True

    def stop_listening(self, reason: str = "") -> None:
        """Close the microphone; ``reason`` (an i18n key) is reported via ``failed``."""
        was_on = self._listener is not None and self._listener.listening
        if self._listener is not None:
            self._listener.stop()
        self._queue.put(_STOP)
        self._idle_timer.stop()
        if self._speaker is not None:
            self._speaker.stop()
        if was_on:
            self.listening_changed.emit(False)
            if reason:
                self.failed.emit(reason)

    def _enqueue(self, audio: Any, seconds: float) -> None:
        """Listener callback (PortAudio thread): hand the sentence to the worker."""
        log.info("sentence captured seconds=%.1f", seconds)
        self._queue.put(audio)

    def _worker(self, transcriber: Any, work_queue: queue.Queue[Any]) -> None:
        try:
            transcriber.preload()
        except stt.ModelNotAvailable:
            self._heard.emit("", "", "voice-model-missing")
            return
        except Exception as exc:
            log.warning("speech model failed to load (%s)", type(exc).__name__)
            self._heard.emit("", "", "voice-stt-error")
            return
        self._report_fallback(transcriber)
        while True:
            item = work_queue.get()
            if item is _STOP:
                return
            self.handle_sentence(transcriber, item)

    def handle_sentence(self, transcriber: Any, audio: Any) -> None:
        """Transcribe one sentence and report it; runs on the worker thread."""
        try:
            result = transcriber.transcribe_detail(audio, self._language())
        except Exception as exc:
            log.warning("speech could not be transcribed (%s)", type(exc).__name__)
            self._heard.emit("", "", "voice-stt-error")
            return
        self._heard.emit(result.text, result.language or "", "")

    @Slot(str, str, str)
    def _on_heard(self, text: str, language: str, error: str) -> None:
        if error:
            if error in ("voice-model-missing", "voice-stt-error") and self.listening:
                self.stop_listening(error)
            else:
                self.failed.emit(error)
            return
        if not text or not (self._listener is not None and self._listener.listening):
            return
        self._restart_idle_timer()
        if language:
            self._last_language = language
        self.utterance.emit(text, language)

    def _restart_idle_timer(self) -> None:
        minutes = self._voice.idle_off_minutes
        if minutes > 0:
            self._idle_timer.start(minutes * 60_000)
        else:
            self._idle_timer.stop()

    @Slot()
    def _on_idle(self) -> None:
        log.info("voice listening turned off after %d idle minutes", self._voice.idle_off_minutes)
        self.stop_listening("voice-idle-off")

    # ---------- speaking ----------

    def speak_reply(self, text: str) -> bool:
        """Read ``text`` aloud in the language last heard; the mic is muted meanwhile."""
        if not self._voice.speak_replies or not text:
            return False
        if self._speaker is None:
            from lucid.voice.speaker import Speaker

            self._speaker = Speaker(self)
            self._speaker.speaking_changed.connect(self._on_speaking)
            self._speaker.unavailable.connect(lambda _lang: self.failed.emit("voice-no-tts-voice"))
        language = self._last_language or self._language() or "en"
        return bool(self._speaker.speak(text, language))

    @Slot(bool)
    def _on_speaking(self, speaking: bool) -> None:
        if self._listener is None:
            return
        if speaking:
            self._listener.mute()
        else:
            self._listener.unmute()

    def stop_speaking(self) -> None:
        if self._speaker is not None:
            self._speaker.stop()

    # ---------- push-to-talk ----------

    def start(self) -> bool:
        """Open the microphone. Returns False (and emits ``failed``) if it cannot."""
        if self._busy or self.listening:
            return False
        reason = self.unavailable_reason()
        if reason:
            self.failed.emit(reason)
            return False
        if self._recorder is None:
            self._recorder = recorder_mod.Recorder(max_seconds=self._voice.max_seconds)
        recorder = self._recorder
        try:
            device_mod.open_within(recorder.start, recorder.discard, self._open_timeout)
        except Exception as exc:
            log.warning("microphone could not be opened (%s)", type(exc).__name__)
            self.failed.emit("voice-mic-error")
            return False
        self._timer.start(int(self._voice.max_seconds * 1000))
        self.state_changed.emit("listening")
        return True

    @Slot()
    def stop(self) -> None:
        """Close the push-to-talk microphone and transcribe what was said."""
        if self._recorder is None or not self._recorder.recording:
            return
        self._timer.stop()
        audio, seconds = self._recorder.stop()
        log.info("voice capture stopped seconds=%.1f", seconds)
        if seconds < MIN_SECONDS:
            self.state_changed.emit("idle")
            self.failed.emit("voice-too-short")
            return
        transcriber = self._ensure_transcriber()
        language = self._language()
        self._busy = True
        self.state_changed.emit("transcribing")

        def work() -> None:
            try:
                text = transcriber.transcribe(audio, language)
            except stt.ModelNotAvailable:
                self._done.emit("", "voice-model-missing")
            except Exception as exc:
                log.warning("speech could not be transcribed (%s)", type(exc).__name__)
                self._done.emit("", "voice-stt-error")
            else:
                self._report_fallback(transcriber)
                self._done.emit(text, "" if text else "voice-no-speech")

        self._spawn(work)

    def cancel(self) -> None:
        """Close the push-to-talk microphone and drop the audio without transcribing it."""
        self._timer.stop()
        if self._recorder is not None and self._recorder.recording:
            self._recorder.discard()
            self.state_changed.emit("idle")

    @Slot(str, str)
    def _on_done(self, text: str, error: str) -> None:
        self._busy = False
        self.state_changed.emit("idle")
        if error:
            self.failed.emit(error)
        else:
            self.text_ready.emit(text)
