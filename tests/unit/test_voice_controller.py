"""Voice mode wiring: the controller (VoiceInput), the overlay's spoken submit
path and the AppController's routing of heard sentences. Microphone, model and
speaker are stand-ins; no audio device is opened."""

from __future__ import annotations

import os
import queue
import threading
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from lucid.config.settings import VoiceSettings
from lucid.i18n import _ as t
from lucid.ui import confirm_modal
from lucid.ui.voice_input import _STOP, VoiceInput
from lucid.voice import stt


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


class _FakeListener:
    def __init__(self, on_utterance, config) -> None:
        self.on_utterance = on_utterance
        self.config = config
        self.listening = False
        self.calls: list[str] = []
        self.fail_start = False

    def start(self) -> None:
        if self.fail_start:
            raise OSError("no input device")
        self.listening = True

    def stop(self) -> None:
        self.listening = False

    def mute(self) -> None:
        self.calls.append("mute")

    def unmute(self) -> None:
        self.calls.append("unmute")


class _FakeTranscriber:
    def __init__(self, text: str = "not defterini aç", language: str = "tr") -> None:
        self.text = text
        self.language = language
        self.error: Exception | None = None
        self.fallback_reason: str | None = None
        self.preloaded = 0

    def preload(self) -> None:
        self.preloaded += 1
        if isinstance(self.error, stt.ModelNotAvailable):
            raise self.error

    def transcribe_detail(self, audio, language):
        if self.error is not None:
            raise self.error
        return stt.Transcript(self.text, self.language)

    def transcribe(self, audio, language):
        return self.transcribe_detail(audio, language).text


class _FakeSpeaker:
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []
        self.stops = 0

    def speak(self, text: str, language: str) -> bool:
        self.said.append((text, language))
        return True

    def stop(self) -> None:
        self.stops += 1


def _settings(**voice) -> types.SimpleNamespace:
    return types.SimpleNamespace(voice=VoiceSettings(enabled=True, **voice))


def _voice(qt_app, **voice):
    holder: dict = {}

    def factory(on_utterance, config):
        holder["listener"] = _FakeListener(on_utterance, config)
        return holder["listener"]

    transcriber = _FakeTranscriber()
    speaker = _FakeSpeaker()
    vi = VoiceInput(
        _settings(**voice), transcriber=transcriber, listener_factory=factory, speaker=speaker
    )
    vi._spawn = lambda work: None  # noqa: SLF001 -- the worker is driven by hand
    events: dict[str, list] = {"utterance": [], "listening": [], "failed": []}
    vi.utterance.connect(lambda text, lang: events["utterance"].append((text, lang)))
    vi.listening_changed.connect(events["listening"].append)
    vi.failed.connect(events["failed"].append)
    return vi, holder, transcriber, speaker, events


AUDIO = np.zeros(16000, dtype=np.float32)


# ---------- controller: continuous ----------


def test_toggle_turns_listening_on_and_off(qt_app) -> None:
    vi, holder, _, speaker, events = _voice(qt_app, end_silence_ms=600, max_seconds=30)
    assert vi.continuous
    assert vi.toggle_listening() is True
    listener = holder["listener"]
    assert listener.listening
    assert listener.config.end_silence_ms == 600 and listener.config.max_seconds == 30
    assert vi.listening
    assert vi.toggle_listening() is False
    assert not listener.listening
    assert events["listening"] == [True, False]
    assert speaker.stops >= 1, "turning listening off also silences Lucid"


def test_each_heard_sentence_comes_back_as_an_utterance(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    vi.handle_sentence(transcriber, AUDIO)
    assert events["utterance"] == [("not defterini aç", "tr")]
    assert vi.last_language == "tr"


def test_the_worker_transcribes_queued_sentences_in_order(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    work: queue.Queue = queue.Queue()
    for _ in range(2):
        work.put(AUDIO)
    work.put(_STOP)
    vi._worker(transcriber, work)  # noqa: SLF001
    assert transcriber.preloaded == 1
    assert len(events["utterance"]) == 2


def test_empty_text_and_text_after_stop_are_ignored(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    transcriber.text = ""
    vi.handle_sentence(transcriber, AUDIO)
    transcriber.text = "geç gelen söz"
    vi.stop_listening()
    vi.handle_sentence(transcriber, AUDIO)
    assert events["utterance"] == []


def test_a_missing_model_turns_listening_off_with_the_reason(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    transcriber.error = stt.ModelNotAvailable("small")
    work: queue.Queue = queue.Queue()
    vi._worker(transcriber, work)  # noqa: SLF001 -- returns at preload
    assert events["failed"] == ["voice-model-missing"]
    assert events["listening"] == [True, False]


def test_a_transcription_error_turns_listening_off(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    transcriber.error = RuntimeError("decoder")
    vi.handle_sentence(transcriber, AUDIO)
    assert events["failed"] == ["voice-stt-error"]
    assert not vi.listening


def test_the_cpu_fallback_is_told_once_and_listening_goes_on(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    transcriber.fallback_reason = "RuntimeError"
    for _ in range(2):
        work: queue.Queue = queue.Queue()
        work.put(AUDIO)
        work.put(_STOP)
        vi._worker(transcriber, work)  # noqa: SLF001
    assert events["failed"] == ["voice-cuda-fallback"]
    assert len(events["utterance"]) == 2
    assert vi.listening
    assert t("voice-cuda-fallback") != "voice-cuda-fallback"


def test_nothing_is_told_while_the_model_runs_where_asked(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app)
    vi.start_listening()
    work: queue.Queue = queue.Queue()
    work.put(AUDIO)
    work.put(_STOP)
    vi._worker(transcriber, work)  # noqa: SLF001
    assert events["failed"] == []


def test_disabled_voice_never_opens_the_microphone(qt_app) -> None:
    created: list = []
    vi = VoiceInput(
        types.SimpleNamespace(voice=VoiceSettings()),
        transcriber=_FakeTranscriber(),
        listener_factory=lambda *a: created.append(a),
    )
    failed: list[str] = []
    vi.failed.connect(failed.append)
    assert vi.start_listening() is False
    assert failed == ["voice-disabled"]
    assert created == []


def test_a_microphone_that_will_not_open_is_reported(qt_app) -> None:
    def factory(on_utterance, config):
        listener = _FakeListener(on_utterance, config)
        listener.fail_start = True
        return listener

    vi = VoiceInput(_settings(), transcriber=_FakeTranscriber(), listener_factory=factory)
    vi._spawn = lambda work: None  # noqa: SLF001
    failed: list[str] = []
    changed: list[bool] = []
    vi.failed.connect(failed.append)
    vi.listening_changed.connect(changed.append)
    assert vi.start_listening() is False
    assert failed == ["voice-mic-error"]
    assert changed == []


class _HangingListener(_FakeListener):
    """A driver that does not return from opening until ``release`` is set."""

    def __init__(self, on_utterance, config) -> None:
        super().__init__(on_utterance, config)
        self.release = threading.Event()
        self.opened = threading.Event()
        self.closed = threading.Event()

    def start(self) -> None:
        self.release.wait(5)
        super().start()
        self.opened.set()

    def stop(self) -> None:
        super().stop()
        self.closed.set()


def test_a_microphone_that_hangs_does_not_freeze_the_overlay(qt_app) -> None:
    holder: dict = {}

    def factory(on_utterance, config):
        holder["listener"] = _HangingListener(on_utterance, config)
        return holder["listener"]

    vi = VoiceInput(_settings(), transcriber=_FakeTranscriber(), listener_factory=factory)
    vi._spawn = lambda work: None  # noqa: SLF001
    vi._open_timeout = 0.2  # noqa: SLF001
    failed: list[str] = []
    changed: list[bool] = []
    vi.failed.connect(failed.append)
    vi.listening_changed.connect(changed.append)
    started = time.monotonic()
    assert vi.start_listening() is False
    assert time.monotonic() - started < 2
    assert failed == ["voice-mic-error"]
    assert changed == []
    # The driver returns later: the microphone is closed at once, never left on.
    listener = holder["listener"]
    listener.release.set()
    assert listener.opened.wait(2)
    assert listener.closed.wait(2)
    assert listener.listening is False
    assert vi.listening is False


def test_listening_turns_itself_off_after_the_idle_time(qt_app) -> None:
    vi, _, transcriber, _, events = _voice(qt_app, idle_off_minutes=2)
    vi.start_listening()
    assert vi._idle_timer.isActive()  # noqa: SLF001
    assert vi._idle_timer.interval() == 120_000  # noqa: SLF001
    vi._on_idle()  # noqa: SLF001
    assert not vi.listening
    assert events["failed"] == ["voice-idle-off"]


def test_idle_zero_never_turns_listening_off(qt_app) -> None:
    vi, *_ = _voice(qt_app, idle_off_minutes=0)
    vi.start_listening()
    assert not vi._idle_timer.isActive()  # noqa: SLF001


def test_the_microphone_is_muted_while_lucid_speaks(qt_app) -> None:
    vi, holder, transcriber, speaker, _ = _voice(qt_app)
    vi.start_listening()
    vi.handle_sentence(transcriber, AUDIO)  # language heard: tr
    assert vi.speak_reply("Not defteri açıldı.")
    assert speaker.said == [("Not defteri açıldı.", "tr")]
    vi._on_speaking(True)  # noqa: SLF001
    vi._on_speaking(False)  # noqa: SLF001
    assert holder["listener"].calls == ["mute", "unmute"]


def test_replies_are_not_read_aloud_when_turned_off(qt_app) -> None:
    vi, _, _, speaker, _ = _voice(qt_app, speak_replies=False)
    assert vi.speak_reply("Tamam.") is False
    assert speaker.said == []


# ---------- controller: push-to-talk ----------


class _FakeRecorder:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.recording = False
        self.discarded = False

    def start(self) -> None:
        self.recording = True

    def stop(self):
        self.recording = False
        return AUDIO, self.seconds

    def discard(self) -> None:
        self.recording = False
        self.discarded = True


def _ptt(qt_app, seconds: float):
    rec = _FakeRecorder(seconds)
    vi = VoiceInput(
        _settings(mode="push_to_talk"), recorder=rec, transcriber=_FakeTranscriber("merhaba")
    )
    vi._spawn = lambda work: work()  # noqa: SLF001 -- run the transcription inline
    out: dict[str, list] = {"text": [], "failed": [], "state": []}
    vi.text_ready.connect(out["text"].append)
    vi.failed.connect(out["failed"].append)
    vi.state_changed.connect(out["state"].append)
    return vi, rec, out


def test_push_to_talk_returns_text_and_never_submits(qt_app) -> None:
    vi, rec, out = _ptt(qt_app, seconds=1.2)
    assert not vi.continuous
    assert vi.start()
    assert rec.recording
    vi.stop()
    assert out["text"] == ["merhaba"]
    assert out["state"] == ["listening", "transcribing", "idle"]
    assert not vi.busy


def test_push_to_talk_too_short_is_reported(qt_app) -> None:
    vi, _, out = _ptt(qt_app, seconds=0.1)
    vi.start()
    vi.stop()
    assert out["text"] == []
    assert out["failed"] == ["voice-too-short"]


def test_push_to_talk_tells_the_cpu_fallback_once(qt_app) -> None:
    vi, _, out = _ptt(qt_app, seconds=1.2)
    vi._transcriber.fallback_reason = "RuntimeError"  # noqa: SLF001
    for _ in range(2):
        assert vi.start()
        vi.stop()
    assert out["text"] == ["merhaba", "merhaba"]
    assert out["failed"] == ["voice-cuda-fallback"]


def test_push_to_talk_cancel_drops_the_audio(qt_app) -> None:
    vi, rec, out = _ptt(qt_app, seconds=2.0)
    vi.start()
    vi.cancel()
    assert rec.discarded
    assert out["text"] == []


# ---------- overlay ----------


@pytest.fixture
def overlay(qt_app, tmp_settings):
    from lucid.ui.overlay import OverlayWindow

    win = OverlayWindow(tmp_settings)
    sent: list[tuple] = []
    win.submitted.connect(lambda text, mode, att: sent.append((text, mode)))
    spoken: list[str] = []
    win.voice.speak_reply = lambda text: spoken.append(text) or True
    win.sent = sent
    win.spoken = spoken
    yield win
    win.hide()
    win.deleteLater()


def test_a_spoken_sentence_is_sent_and_shown_as_spoken(overlay) -> None:
    assert overlay.submit_spoken("toplantı ne zaman")
    assert overlay.sent == [("toplantı ne zaman", "answer")]
    assert f"{t('voice-user-label')}: toplantı ne zaman" in overlay.result.toPlainText()


def test_execute_mode_waits_for_enter_by_default(overlay) -> None:
    overlay.mode_picker.select("execute")
    assert overlay.submit_spoken("masaüstündeki dosyayı sil") is False
    assert overlay.sent == []
    assert overlay.prompt.text() == "masaüstündeki dosyayı sil"
    assert overlay.status.text() == t("voice-execute-needs-enter")


def test_execute_mode_sends_when_the_setting_is_on(overlay) -> None:
    overlay.settings.voice.auto_send_execute = True
    overlay.mode_picker.select("execute")
    assert overlay.submit_spoken("not defterini aç")
    assert overlay.sent == [("not defterini aç", "execute")]


def test_the_reply_to_a_spoken_prompt_is_read_aloud_in_short(overlay) -> None:
    overlay.submit_spoken("özetle")
    overlay.append_result("[step] s|1|click|a.webp|ok\n")
    overlay.append_result("Birinci cümle. İkinci cümle. Üçüncü cümle.")
    overlay.mark_done()
    assert overlay.spoken == ["Birinci cümle. İkinci cümle."]


def test_the_reply_to_a_typed_prompt_is_not_read_aloud(overlay) -> None:
    overlay._on_submit("yazılı soru")  # noqa: SLF001
    overlay.append_result("Yanıt.")
    overlay.mark_done()
    assert overlay.spoken == []


def test_an_error_cancels_reading_the_reply(overlay) -> None:
    overlay.submit_spoken("özetle")
    overlay.append_result("Yarım yanıt.")
    overlay.show_error("bağlantı koptu")
    overlay.mark_done()
    assert overlay.spoken == []


def test_push_to_talk_text_lands_in_the_prompt_only(overlay) -> None:
    overlay.prompt.setText("dosyayı")
    overlay.prompt.setCursorPosition(len("dosyayı"))
    overlay._on_voice_text("kaydet")  # noqa: SLF001
    assert overlay.prompt.text() == "dosyayı kaydet"
    assert overlay.sent == []


def test_mic_button_is_disabled_while_voice_is_off(overlay) -> None:
    assert not overlay.mic_button.isEnabled()
    assert overlay.mic_button.toolTip() == t("voice-disabled")


# ---------- routing in the AppController ----------


class _Router:
    def __init__(self, busy: bool = False, teach: bool = False) -> None:
        self.busy = busy
        self.teach = teach

    def is_busy(self) -> bool:
        return self.busy

    def is_teach_recording(self) -> bool:
        return self.teach


class _Broker:
    def __init__(self, open_dialog: bool) -> None:
        self.open = open_dialog
        self.answers: list[bool] = []

    def has_open_dialog(self) -> bool:
        return self.open

    def answer_open_dialog(self, allow: bool) -> bool:
        self.answers.append(allow)
        return True


def _controller(busy=False, teach=False, visible=True, confirm_by_voice=False):
    calls: list = []
    overlay = types.SimpleNamespace(
        isVisible=lambda: visible,
        submit_spoken=lambda text: calls.append(("submit", text)),
        note_spoken_command=lambda text: calls.append(("note", text)),
        voice=types.SimpleNamespace(
            stop_speaking=lambda: calls.append(("hush",)),
            stop_listening=lambda reason="": calls.append(("off", reason)),
            confirm_by_voice=confirm_by_voice,
        ),
    )
    ctrl = types.SimpleNamespace(
        router=_Router(busy=busy, teach=teach),
        overlay=overlay,
        _stop_run=lambda source: calls.append(("stop", source)),
        _present_overlay=lambda: calls.append(("present",)),
    )
    return ctrl, calls


@pytest.fixture
def broker(monkeypatch):
    def install(open_dialog: bool) -> _Broker:
        fake = _Broker(open_dialog)
        monkeypatch.setattr(confirm_modal, "_broker", fake)
        return fake

    install(False)
    return install


def _heard(ctrl, text: str) -> None:
    from lucid.app import AppController

    AppController._on_voice_heard(ctrl, text, "tr")


def test_a_normal_sentence_goes_to_the_submit_path(broker) -> None:
    ctrl, calls = _controller()
    _heard(ctrl, "not defterini aç")
    assert calls == [("submit", "not defterini aç")]


def test_the_overlay_is_brought_up_when_hidden(broker) -> None:
    ctrl, calls = _controller(visible=False)
    _heard(ctrl, "toplantı ne zaman")
    assert calls == [("present",), ("submit", "toplantı ne zaman")]


def test_a_stop_word_presses_stop_while_busy(broker) -> None:
    ctrl, calls = _controller(busy=True)
    _heard(ctrl, "Dur!")
    assert ("stop", "voice") in calls
    assert ("note", "Dur!") in calls
    assert not any(c[0] == "submit" for c in calls)


def test_a_stop_word_when_idle_only_silences(broker) -> None:
    ctrl, calls = _controller(busy=False)
    _heard(ctrl, "iptal")
    assert not any(c[0] == "stop" for c in calls)
    assert ("hush",) in calls


def test_sentences_during_teach_recording_are_dropped(broker) -> None:
    ctrl, calls = _controller(teach=True)
    _heard(ctrl, "dur")
    _heard(ctrl, "kaydet")
    assert calls == []


def test_room_audio_cannot_confirm_a_risky_action(broker) -> None:
    fake = broker(True)
    ctrl, calls = _controller(busy=True)
    for text in ("evet", "Yes.", "onayla", "izin ver"):
        _heard(ctrl, text)
    assert fake.answers == []
    assert calls == [], "nothing else is sent while the dialog waits"


def test_voice_can_always_deny_a_confirmation(broker) -> None:
    fake = broker(True)
    ctrl, calls = _controller(busy=False)
    _heard(ctrl, "hayır")
    assert fake.answers == [False]
    assert calls == []


def test_stop_word_denies_the_dialog_and_stops_the_run(broker) -> None:
    fake = broker(True)
    ctrl, calls = _controller(busy=True)
    _heard(ctrl, "durdur")
    assert fake.answers == [False]
    assert calls == [("stop", "voice")]


def test_confirm_by_voice_allows_once_when_turned_on(broker) -> None:
    fake = broker(True)
    ctrl, calls = _controller(confirm_by_voice=True)
    _heard(ctrl, "evet")
    _heard(ctrl, "bunu sil gitsin")
    assert fake.answers == [True]
    assert calls == []


def test_double_esc_turns_listening_off_and_stops_the_run() -> None:
    from lucid.app import AppController

    ctrl, calls = _controller(busy=True)
    AppController._on_double_esc(ctrl)
    assert calls == [("off", "voice-esc-off"), ("stop", "esc")]
