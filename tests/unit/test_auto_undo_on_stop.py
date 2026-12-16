"""Stop sends Ctrl+Z only for a running Execute task, never on a spoken stop, never into Lucid.

The setting is the top-level ``auto_undo_on_stop``. No real key is sent: ``pyautogui`` is a
stand-in module and the foreground window owner is patched.
"""

from __future__ import annotations

import logging
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("fluent.runtime")

from lucid import app as app_module  # noqa: E402
from lucid.agent.state_machine import Mode  # noqa: E402
from lucid.config.settings import Settings  # noqa: E402
from lucid.ui import confirm_modal  # noqa: E402

OTHER_APP_PID = os.getpid() + 1


class _Overlay:
    def __init__(self) -> None:
        self.results: list[str] = []
        self.calls: list[tuple[str, ...]] = []
        self.voice = SimpleNamespace(
            stop_speaking=lambda: self.calls.append(("hush",)),
            stop_listening=lambda reason="": self.calls.append(("off", reason)),
            confirm_by_voice=False,
        )

    def set_running(self, value: bool) -> None:
        self.calls.append(("running", str(value)))

    def setProperty(self, name: str, value: object) -> None:  # noqa: N802 - Qt name
        self.calls.append(("prop", name))

    def append_result(self, text: str) -> None:
        self.results.append(text)

    def note_spoken_command(self, text: str) -> None:
        self.calls.append(("note", text))


class _Router:
    def __init__(self, busy: bool, mode: Mode | None) -> None:
        self.busy = busy
        self.active_mode = mode if busy else None
        self.cancelled = 0

    def is_busy(self) -> bool:
        return self.busy

    def is_teach_recording(self) -> bool:
        return False

    def cancel(self) -> None:
        self.cancelled += 1
        self.busy = False
        self.active_mode = None


class _Broker:
    def __init__(self) -> None:
        self.answers: list[bool] = []

    def has_open_dialog(self) -> bool:
        return True

    def answer_open_dialog(self, allow: bool) -> bool:
        self.answers.append(allow)
        return True


def _controller(
    tmp_path: Path, *, on: bool = True, busy: bool = True, mode: Mode | None = Mode.EXECUTE
) -> SimpleNamespace:
    fake = SimpleNamespace(
        router=_Router(busy, mode),
        overlay=_Overlay(),
        settings=Settings(data_dir=tmp_path, auto_undo_on_stop=on),
        _set_tray_tooltip=lambda **_kw: None,
        _present_overlay=lambda: None,
    )
    fake._stop_run = lambda source: app_module.AppController._stop_run(fake, source)  # type: ignore[arg-type]
    return fake


@pytest.fixture
def hotkeys(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """A stand-in pyautogui; by default another app's window is in front."""
    sent: list[tuple[str, ...]] = []
    fake = types.ModuleType("pyautogui")
    fake.hotkey = lambda *keys: sent.append(keys)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyautogui", fake)
    monkeypatch.setattr(app_module, "_foreground_pid", lambda: OTHER_APP_PID, raising=False)
    monkeypatch.setattr(confirm_modal, "_broker", None)
    return sent


def _press_stop(fake: SimpleNamespace) -> None:
    app_module.AppController._on_stop(fake)  # type: ignore[arg-type]


def _hear(fake: SimpleNamespace, text: str) -> None:
    app_module.AppController._on_voice_heard(fake, text, "tr")  # type: ignore[arg-type]


def test_stop_button_undoes_a_running_execute_task(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path)
    _press_stop(fake)
    assert fake.router.cancelled == 1
    assert hotkeys == [("ctrl", "z")]
    assert any("[auto-undo] Ctrl+Z sent" in r for r in fake.overlay.results)


def test_nothing_is_sent_by_default(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path, on=False)
    _press_stop(fake)
    assert fake.router.cancelled == 1
    assert hotkeys == []
    assert fake.overlay.results == []


def test_a_value_under_executor_is_not_the_setting(tmp_path: Path, hotkeys: list) -> None:
    settings = Settings.model_validate(
        {"data_dir": str(tmp_path), "executor": {"auto_undo_on_stop": True}}
    )
    assert settings.auto_undo_on_stop is False
    fake = _controller(tmp_path)
    fake.settings = settings
    _press_stop(fake)
    assert hotkeys == []


def test_an_undo_failure_is_logged_not_raised(
    tmp_path: Path, hotkeys: list, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_keys: str) -> None:
        raise RuntimeError("no display")

    monkeypatch.setattr(sys.modules["pyautogui"], "hotkey", broken)
    fake = _controller(tmp_path)
    with caplog.at_level(logging.WARNING, logger="lucid.app"):
        _press_stop(fake)
    assert "auto_undo_on_stop failed" in caplog.text
    assert fake.overlay.results == []


def test_a_spoken_stop_stops_the_task_but_never_undoes(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path)
    _hear(fake, "dur")
    assert fake.router.cancelled == 1
    assert hotkeys == []
    assert fake.overlay.results == []


def test_a_stop_word_at_a_confirmation_denies_without_undo(
    tmp_path: Path, hotkeys: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = _Broker()
    monkeypatch.setattr(confirm_modal, "_broker", broker)
    fake = _controller(tmp_path)
    _hear(fake, "durdur")
    assert broker.answers == [False]
    assert fake.router.cancelled == 1
    assert hotkeys == []


def test_double_esc_undoes_a_running_execute_task(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path)
    app_module.AppController._on_double_esc(fake)  # type: ignore[arg-type]
    assert ("off", "voice-esc-off") in fake.overlay.calls
    assert fake.router.cancelled == 1
    assert hotkeys == [("ctrl", "z")]


def test_stop_with_no_task_running_sends_nothing(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path, busy=False)
    _press_stop(fake)
    assert hotkeys == []
    assert fake.overlay.results == []


def test_stop_during_an_answer_sends_nothing(tmp_path: Path, hotkeys: list) -> None:
    fake = _controller(tmp_path, mode=Mode.ANSWER)
    _press_stop(fake)
    assert fake.router.cancelled == 1
    assert hotkeys == []


@pytest.mark.parametrize("owner", ["lucid", "unknown"])
def test_no_undo_when_lucid_or_no_known_app_is_in_front(
    tmp_path: Path, hotkeys: list, monkeypatch: pytest.MonkeyPatch, owner: str
) -> None:
    monkeypatch.setattr(
        app_module, "_foreground_pid", lambda: os.getpid() if owner == "lucid" else None
    )
    fake = _controller(tmp_path)
    _press_stop(fake)
    assert fake.router.cancelled == 1
    assert hotkeys == []
    assert any("[auto-undo] skipped" in r for r in fake.overlay.results)
