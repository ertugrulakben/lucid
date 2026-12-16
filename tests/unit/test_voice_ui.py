"""Voice mode around the UI: reading replies aloud, the double-Esc watch, voice
answers to the confirmation dialog and the default settings."""

from __future__ import annotations

import os
import sys
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from lucid.config.settings import Settings, VoiceSettings
from lucid.hotkey.esc_watch import DoubleEscWatcher
from lucid.ui.confirm_modal import ConfirmBroker, _Pending
from lucid.voice.speaker import Speaker, spoken_summary


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


# ---------- settings ----------


def test_voice_is_off_by_default_and_safe_when_turned_on() -> None:
    voice = Settings().voice
    assert voice.enabled is False
    assert voice.mode == "continuous"
    assert voice.confirm_by_voice is False
    assert voice.auto_send_execute is False
    assert voice.allow_download is False
    assert voice.speak_replies is True
    assert voice.idle_off_minutes == 10
    assert voice.model == "small"


def test_voice_settings_reject_out_of_range_values() -> None:
    with pytest.raises(ValueError):
        VoiceSettings(end_silence_ms=50)
    with pytest.raises(ValueError):
        VoiceSettings(idle_off_minutes=-1)
    assert VoiceSettings(idle_off_minutes=0).idle_off_minutes == 0


# ---------- spoken summary ----------


def test_spoken_summary_keeps_the_first_two_sentences() -> None:
    reply = "Dosya kaydedildi. Üç satır eklendi. Başka bir şey var mı?"
    assert spoken_summary(reply) == "Dosya kaydedildi. Üç satır eklendi."


def test_spoken_summary_drops_code_links_and_log_lines() -> None:
    reply = (
        "[step] x|1|click|a.webp|ok\n"
        "Bitti, [rapor](https://example.com/r) hazır.\n"
        "```python\nprint('x')\n```\n"
        "Bkz. https://example.com ve `kod`."
    )
    spoken = spoken_summary(reply)
    assert "step" not in spoken and "print" not in spoken
    assert "https" not in spoken and "`" not in spoken
    assert spoken.startswith("Bitti, rapor hazır.")


def test_spoken_summary_is_capped() -> None:
    spoken = spoken_summary("kelime " * 200, max_chars=50)
    assert len(spoken) <= 51
    assert spoken.endswith("…")
    assert spoken_summary("") == ""


# ---------- speaker ----------


class _Locale:
    def __init__(self, name: str) -> None:
        self._name = name

    def name(self) -> str:
        return self._name


class _Signal:
    def __init__(self) -> None:
        self.slots: list = []

    def connect(self, slot) -> None:
        self.slots.append(slot)


class _Engine:
    def __init__(self, locales: list[str]) -> None:
        self.locales = [_Locale(n) for n in locales]
        self.stateChanged = _Signal()
        self.said: list[str] = []
        self.locale = None
        self.stops = 0

    def availableLocales(self):  # noqa: N802 -- Qt name
        return self.locales

    def setLocale(self, locale) -> None:  # noqa: N802 -- Qt name
        self.locale = locale

    def say(self, text: str) -> None:
        self.said.append(text)

    def stop(self) -> None:
        self.stops += 1


def _speaker(engines: dict[str, _Engine]) -> Speaker:
    return Speaker(engine_factory=lambda name: engines[name], engines=lambda: list(engines))


def test_speaker_picks_the_first_engine_with_the_language(qt_app) -> None:
    engines = {"sapi": _Engine(["en_US"]), "winrt": _Engine(["tr_TR"]), "mock": _Engine(["tr_TR"])}
    speaker = _speaker(engines)
    assert speaker.speak("Tamam.", "tr")
    assert engines["winrt"].said == ["Tamam."]
    assert engines["winrt"].locale.name() == "tr_TR"
    assert speaker.speak("Done.", "en")
    assert engines["sapi"].said == ["Done."]
    assert engines["mock"].said == [], "the mock engine is never used"


def test_speaker_stays_silent_without_a_voice(qt_app) -> None:
    speaker = _speaker({"winrt": _Engine(["tr_TR"])})
    missing: list[str] = []
    speaker.unavailable.connect(missing.append)
    assert not speaker.speak("Hallo", "de")
    assert missing == ["de"]
    assert not speaker.speak("", "tr")


def test_speaker_reports_when_it_is_talking(qt_app) -> None:
    from PySide6.QtTextToSpeech import QTextToSpeech

    speaker = _speaker({"winrt": _Engine(["tr_TR"])})
    states: list[bool] = []
    speaker.speaking_changed.connect(states.append)
    speaker._on_state(QTextToSpeech.State.Speaking)  # noqa: SLF001
    speaker._on_state(QTextToSpeech.State.Ready)  # noqa: SLF001
    assert states == [True, False]


# ---------- double Esc ----------


class _StrictKeyboard:
    """Stand-in for the ``keyboard`` module that records every call."""

    def __init__(self) -> None:
        self.hooks: list[tuple] = []
        self.unhooked: list = []
        self.other: list[str] = []

    def on_press_key(self, key, callback, suppress=False):
        handle = object()
        self.hooks.append((key, callback, suppress, handle))
        return handle

    def unhook(self, handle) -> None:
        self.unhooked.append(handle)

    def __getattr__(self, name: str):
        # Anything else (hook, block_key, press, write, send, add_hotkey ...)
        # would watch, hold or type other keys. Dunder lookups come from the
        # import system and are not calls.
        if not name.startswith("__"):
            self.other.append(name)
        raise AttributeError(name)


def test_esc_watch_listens_to_esc_only_and_never_holds_or_types_keys(monkeypatch, qt_app) -> None:
    kb = _StrictKeyboard()
    monkeypatch.setitem(sys.modules, "keyboard", kb)
    watcher = DoubleEscWatcher()
    watcher.start()
    watcher.start()  # second start is a no-op
    assert len(kb.hooks) == 1
    key, callback, suppress, handle = kb.hooks[0]
    assert key == "esc"
    assert suppress is False, "Esc must still reach the focused window"
    assert callback == watcher.press
    watcher.stop()
    watcher.stop()
    assert kb.unhooked == [handle]
    assert kb.other == []
    assert not watcher.active


def test_two_esc_within_a_second_fire_once(qt_app) -> None:
    now = [10.0]
    watcher = DoubleEscWatcher(window_seconds=1.0, clock=lambda: now[0])
    fired: list[int] = []
    watcher.triggered.connect(lambda: fired.append(1))
    watcher.press()
    now[0] += 0.4
    watcher.press()
    assert fired == [1]
    now[0] += 0.3
    watcher.press()  # a third press starts a new pair
    assert fired == [1]


def test_esc_presses_too_far_apart_do_nothing(qt_app) -> None:
    now = [10.0]
    watcher = DoubleEscWatcher(window_seconds=1.0, clock=lambda: now[0])
    fired: list[int] = []
    watcher.triggered.connect(lambda: fired.append(1))
    watcher.press()
    now[0] += 1.5
    watcher.press()
    assert fired == []
    now[0] += 0.5
    watcher.press()
    assert fired == [1]


# ---------- confirmation by voice ----------


def test_broker_without_an_open_dialog_answers_nothing(qt_app) -> None:
    broker = ConfirmBroker()
    assert not broker.has_open_dialog()
    assert broker.answer_open_dialog(allow=True) is False


def _run_dialog_answered_by(broker: ConfirmBroker, allow: bool) -> _Pending:
    pending = _Pending(reason="Delete the file?", detail="")
    seen: list[bool] = []

    def answer() -> None:
        seen.append(broker.has_open_dialog())
        broker.answer_open_dialog(allow=allow)

    QTimer.singleShot(0, answer)
    broker._on_show_requested(pending)  # noqa: SLF001 -- runs the real modal dialog
    assert seen == [True]
    assert not broker.has_open_dialog()
    assert pending.done.is_set()
    return pending


def test_voice_can_deny_the_real_dialog(qt_app) -> None:
    pending = _run_dialog_answered_by(ConfirmBroker(), allow=False)
    assert pending.result.allowed is False


def test_voice_allow_is_only_ever_this_once(qt_app) -> None:
    broker = ConfirmBroker()
    pending = _run_dialog_answered_by(broker, allow=True)
    assert pending.result.allowed is True
    assert pending.result.always is False
    assert broker._session_allow == set()  # noqa: SLF001


def test_voice_never_presses_always_this_session(qt_app) -> None:
    calls: list[str] = []
    dialog = types.SimpleNamespace(
        _accept_once=lambda: calls.append("once"),
        reject=lambda: calls.append("deny"),
        _accept_always=lambda: calls.append("always"),
    )
    broker = ConfirmBroker()
    broker._open = dialog  # noqa: SLF001
    broker.answer_open_dialog(allow=True)
    broker.answer_open_dialog(allow=False)
    assert calls == ["once", "deny"]
