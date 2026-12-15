"""With ``executor.dry_run`` on, the executor reports and sends nothing."""

from __future__ import annotations

import copy
import subprocess
import sys
import threading
from unittest.mock import patch

import pytest

from lucid.agent.execute_mode import ExecuteMode
from lucid.capture import ContextSnapshot
from lucid.executor.actions import DRY_RUN_PREFIX, Actions, dry_run_result
from lucid.llm.schemas import ActionBlock

from .test_execute_stream_protocol import _FakeSnapshot, _ScriptedProvider

ACTIONS = [
    ("left_click", {"coordinate": [10, 20]}),
    ("right_click", {"coordinate": [10, 20]}),
    ("middle_click", {}),
    ("double_click", {"coordinate": [10, 20]}),
    ("triple_click", {"coordinate": [10, 20]}),
    ("left_click_drag", {"start_coordinate": [1, 2], "coordinate": [30, 40]}),
    ("mouse_move", {"coordinate": [10, 20]}),
    ("type", {"text": "hello"}),
    ("key", {"keys": ["ctrl", "w"]}),
    ("hold_key", {"keys": ["shift"], "duration_ms": 5000}),
    ("scroll", {"scroll_direction": "down", "scroll_amount": 3}),
    ("wait", {"duration_ms": 60000}),
    ("focus_window", {"window_title": "anything"}),
    ("click_element", {"element_name": "Send"}),
    ("scroll_into_view", {"element_name": "Send"}),
    ("file_dialog_paste", {"file_path": "C:\\file.txt"}),
    ("solve_captcha", {}),
    ("screenshot_to_clipboard", {}),
    ("run_shell", {"command": "dir"}),
    ("focus_monitor", {"index": 1}),
    ("open_app", {"app": "notepad"}),
    ("not_a_real_action", {}),
]


@pytest.mark.parametrize(("name", "params"), ACTIONS, ids=[name for name, _ in ACTIONS])
def test_no_action_reaches_the_desktop(tmp_settings, desktop_spy, monkeypatch, name, params):
    # Anything that slipped past the dry-run return would end up in one of
    # these handlers; make each of them fail loudly instead of acting.
    for handler in [attr for attr in vars(Actions) if attr.startswith("_") and attr != "__init__"]:
        if callable(getattr(Actions, handler)) and not handler.startswith("__"):
            monkeypatch.setattr(
                Actions,
                handler,
                lambda *_args, _handler=handler, **_kwargs: pytest.fail(f"{_handler} ran"),
            )
    tmp_settings.executor.dry_run = True

    result = Actions(tmp_settings).run(ActionBlock(id="t", action=name, params=params))

    assert result.startswith(f"{DRY_RUN_PREFIX} would run {name}")
    assert desktop_spy == []


def test_dry_run_is_off_by_default(tmp_settings) -> None:
    assert tmp_settings.executor.dry_run is False


def test_typed_text_is_not_repeated_in_the_report() -> None:
    report = dry_run_result("type", {"text": "correct horse battery"})
    assert "correct horse" not in report
    assert "21 chars" in report


def test_report_names_the_parameters_but_not_the_reason() -> None:
    report = dry_run_result("key", {"keys": ["ctrl", "t"], "reason": "open a tab"})
    assert report == "[dry-run] would run key (keys=['ctrl', 't'])"


def test_without_dry_run_the_action_runs(tmp_settings, desktop_spy) -> None:
    result = Actions(tmp_settings).run(
        ActionBlock(id="t", action="key", params={"keys": ["ctrl", "t"]})
    )
    assert result == "key ctrl+t"
    assert desktop_spy == [("hotkey", ("ctrl", "t"), {})]


def test_execute_previews_one_step_and_leaves_nothing_behind(
    tmp_path, monkeypatch, desktop_spy
) -> None:
    monkeypatch.setenv("LUCID_DATA_DIR", str(tmp_path))
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()
    settings = settings_mod.get_settings()
    settings.memory.enabled = False
    settings.safety.pause_seconds = 0.0
    settings.executor.max_steps = 3
    settings.executor.dry_run = True
    provider = _ScriptedProvider()
    execute = ExecuteMode(settings, provider)

    with patch.object(ExecuteMode, "_final_proof", side_effect=AssertionError("proof taken")):
        chunks = execute.run("Click the Send button.", _FakeSnapshot(), threading.Event())
        blob = "".join(chunks)

    # One model turn, and the loop stops: a second step would be planned from
    # a screen the first one never changed.
    assert provider.turns == 1
    assert "[dry-run] would run left_click" in blob
    assert "stopped after the first planned step" in blob
    assert "[step]" not in blob
    assert desktop_spy == []
    assert execute._messages == []
    for folder in ("journals", "proofs"):
        assert not (tmp_path / folder).exists() or not any((tmp_path / folder).iterdir())


def test_a_preview_keeps_the_conversation_and_sweeps_nothing_away(
    tmp_path, monkeypatch, desktop_spy
) -> None:
    from lucid.llm.provider import Message

    monkeypatch.setenv("LUCID_DATA_DIR", str(tmp_path))
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()
    settings = settings_mod.get_settings()
    settings.memory.enabled = False
    settings.safety.pause_seconds = 0.0
    settings.executor.max_steps = 3
    settings.executor.dry_run = True
    execute = ExecuteMode(settings, _ScriptedProvider())
    earlier = [Message(role="user", content=[{"type": "text", "text": "the task before"}])]
    as_it_was = copy.deepcopy(earlier)
    execute._messages = earlier

    # Retention deletes old journals and proofs; a preview must not.
    with patch.object(ExecuteMode, "_apply_retention", side_effect=AssertionError("swept")):
        with patch.object(ExecuteMode, "_final_proof", side_effect=AssertionError("proof taken")):
            # A follow-up looks at the screen again; give it the made-up one.
            with patch.object(ContextSnapshot, "capture", return_value=_FakeSnapshot()):
                "".join(execute.run("Click the Send button.", _FakeSnapshot(), threading.Event()))

    # The loop wrote the preview into the very message it was handed...
    assert earlier != as_it_was
    # ...and none of that is in the conversation the next prompt continues.
    assert execute._messages == as_it_was
    assert desktop_spy == []


def test_headless_flag_switches_the_setting_on(monkeypatch) -> None:
    from lucid import headless

    monkeypatch.setattr("lucid.llm.provider.create_provider", lambda _settings: object())
    settings = headless._load_dependencies(headless.HeadlessOptions(prompt="x"))[0]
    assert settings.executor.dry_run is False

    options = headless.HeadlessOptions(prompt="x", dry_run=True)
    settings = headless._load_dependencies(options)[0]
    assert settings.executor.dry_run is True


def test_exec_offers_the_flag() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "lucid", "exec", "--help"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 0
    assert "--dry-run" in result.stdout
