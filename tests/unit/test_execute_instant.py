"""ExecuteMode: instant commands skip the model, dry runs leave nothing behind.

The provider is scripted, the executor is patched or spied on and the screen
is a made-up one, so no test here sends input to the desktop, looks at it or
calls a model.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from lucid.agent.execute_mode import ExecuteMode
from lucid.capture import ContextSnapshot

from .instant_fakes import LUCID_WINDOW, FakeTarget
from .test_execute_stream_protocol import _FakeSnapshot, _ScriptedProvider


def _execute(tmp_path: Path, monkeypatch, target: FakeTarget | None = None):
    monkeypatch.setenv("LUCID_DATA_DIR", str(tmp_path))
    # The loop looks at the screen again after every action it takes.
    monkeypatch.setattr(ContextSnapshot, "capture", lambda *_args, **_kwargs: _FakeSnapshot())
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()
    settings = settings_mod.get_settings()
    settings.memory.enabled = False
    settings.safety.pause_seconds = 0.0
    settings.executor.max_steps = 3

    provider = _ScriptedProvider()
    execute = ExecuteMode(settings, provider)
    execute._instant.target = target if target is not None else FakeTarget()
    return execute, provider, settings


def _run(execute: ExecuteMode, prompt: str, attachments: list | None = None) -> str:
    chunks = execute.run(prompt, _FakeSnapshot(), threading.Event(), attachments=attachments)
    return "".join(chunks)


def _left_anything(tmp_path: Path) -> list[str]:
    return [
        folder
        for folder in ("journals", "proofs")
        if (tmp_path / folder).exists() and any((tmp_path / folder).iterdir())
    ]


def test_an_instant_command_never_reaches_the_model(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="key ctrl+t") as run:
        blob = _run(execute, "new tab")

    assert provider.turns == 0
    assert run.call_count == 1
    sent = run.call_args.args[0]
    assert (sent.action, sent.params) == ("key", {"keys": ["ctrl", "t"]})
    assert "[instant] new tab (ctrl+t)" in blob
    assert "[done] instant command" in blob
    assert execute._messages == []
    assert _left_anything(tmp_path) == []


def test_focus_is_handed_back_before_the_keys_are_sent(tmp_path, monkeypatch) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW)
    execute, provider, _settings = _execute(tmp_path, monkeypatch, target)

    with patch("lucid.executor.actions.Actions.run", return_value="key ctrl+w"):
        _run(execute, "sekmeyi kapat")

    assert provider.turns == 0
    assert target.focused == [2]


def test_a_refused_instant_command_is_not_handed_to_the_model(tmp_path, monkeypatch) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW, focus_works=False)
    execute, provider, _settings = _execute(tmp_path, monkeypatch, target)

    with patch("lucid.executor.actions.Actions.run", return_value="unused") as run:
        blob = _run(execute, "close tab")

    assert provider.turns == 0
    assert run.call_count == 0
    assert "[error] instant command not run" in blob


def test_the_skip_prefix_sends_the_prompt_to_the_model(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)"):
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            blob = _run(execute, "NoInstant: new tab")

    assert provider.turns >= 1
    assert "[instant]" not in blob
    first_turn = str(execute._messages[0].content)
    assert "new tab" in first_turn
    assert "noinstant" not in first_turn.lower()


def test_a_prompt_with_an_attachment_goes_to_the_model(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)"):
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            blob = _run(execute, "new tab", attachments=[Image.new("RGB", (16, 16))])

    assert provider.turns >= 1
    assert "[instant]" not in blob


def test_instant_commands_can_be_switched_off(tmp_path, monkeypatch) -> None:
    execute, provider, settings = _execute(tmp_path, monkeypatch)
    settings.instant.enabled = False

    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)"):
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            blob = _run(execute, "new tab")

    assert provider.turns >= 1
    assert "[instant]" not in blob


def test_a_command_that_did_nothing_falls_through_to_the_model(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    # No open window is called "zzz": nothing is sent, and the model takes over.
    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)") as run:
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            blob = _run(execute, "switch to zzz")

    assert "[instant] could not do that directly: no window matching 'zzz'" in blob
    assert provider.turns >= 1
    assert run.call_count == 1


def test_a_request_to_the_model_ends_what_again_would_repeat(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="scrolled down x3"):
        _run(execute, "scroll down")
    assert execute._instant.match("again") is not None

    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)"):
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            _run(execute, "summarise what is on this page")

    # "again" now belongs to the model's task, not to the scroll before it.
    assert provider.turns >= 1
    assert execute._instant.match("again") is None


def test_again_after_a_command_that_does_not_repeat_stays_away_from_the_model(
    tmp_path, monkeypatch
) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="clicked (simulated)"):
        with patch.object(ExecuteMode, "_final_proof", return_value=iter(())):
            _run(execute, "summarise what is on this page")
    turns = provider.turns
    conversation = len(execute._messages)
    assert turns >= 1

    with patch("lucid.executor.actions.Actions.run", return_value="key ctrl+w") as run:
        _run(execute, "close tab")
        blob = _run(execute, "again")

    # The model never saw "close tab". Handed "again", it would have gone
    # back to the summary, the last thing it knows about.
    assert run.call_count == 1
    assert provider.turns == turns
    assert len(execute._messages) == conversation
    assert "[error] instant command not run: nothing to repeat" in blob
    assert "the last command was 'close tab (ctrl+w)'" in blob


def test_a_repeat_that_fails_stays_away_from_the_model(tmp_path, monkeypatch) -> None:
    execute, provider, _settings = _execute(tmp_path, monkeypatch)
    results = iter(["scrolled down x3", "error: PyAutoGUI fail-safe triggered"])

    with patch("lucid.executor.actions.Actions.run", side_effect=lambda _action: next(results)):
        _run(execute, "scroll down")
        blob = _run(execute, "again")

    assert provider.turns == 0
    assert execute._messages == []
    assert "[error] instant command not run: error: PyAutoGUI fail-safe triggered" in blob


def _save_workflow(settings, name: str, *aliases: str) -> None:
    """Put one entry in the workflow registry, the way a recording would."""
    settings.workflows_dir.mkdir(parents=True, exist_ok=True)
    entry = {"slug": "weekly_report", "name": name, "aliases": list(aliases), "path": "w.json"}
    (settings.workflows_dir / "_registry.json").write_text(
        json.dumps({"entries": [entry]}), encoding="utf-8"
    )


def test_a_saved_workflow_of_the_same_name_comes_first(tmp_path, monkeypatch) -> None:
    execute, provider, settings = _execute(tmp_path, monkeypatch)
    _save_workflow(settings, "Weekly report", "new tab")
    replay = iter(["[workflow] matched weekly_report\n"])

    with patch("lucid.executor.actions.Actions.run", return_value="unused") as run:
        with patch.object(ExecuteMode, "_maybe_route_to_workflow", return_value=replay):
            blob = _run(execute, "New  Tab")

    assert "[instant]" not in blob
    assert "[workflow] matched weekly_report" in blob
    assert run.call_count == 0
    assert provider.turns == 0


def test_only_the_exact_name_of_a_workflow_sets_an_instant_command_aside(
    tmp_path, monkeypatch
) -> None:
    execute, provider, settings = _execute(tmp_path, monkeypatch)
    assert execute._names_a_workflow("new tab") is False
    # Looking must not leave a folder behind where there was none.
    assert not settings.workflows_dir.exists()

    _save_workflow(settings, "Save the weekly report", "close tab now", "undo")
    for prompt in ("save", "close tab", "new tab"):
        assert execute._names_a_workflow(prompt) is False, prompt
    assert execute._names_a_workflow("UNDO") is True
    assert execute._names_a_workflow("weekly_report") is True

    with patch("lucid.executor.actions.Actions.run", return_value="key ctrl+w") as run:
        blob = _run(execute, "close tab")

    assert "[instant] close tab (ctrl+w)" in blob
    assert run.call_count == 1
    assert provider.turns == 0


def test_a_registry_that_cannot_be_read_does_not_stop_instant_commands(
    tmp_path, monkeypatch
) -> None:
    execute, provider, settings = _execute(tmp_path, monkeypatch)
    settings.workflows_dir.mkdir(parents=True, exist_ok=True)
    registry = settings.workflows_dir / "_registry.json"
    # Edited by hand: an alias that is a number, another that is null.
    odd = {"slug": "weekly", "name": "Weekly", "aliases": [2024, None], "path": "w.json"}

    for content in ("{ not json", json.dumps({"entries": [odd]})):
        registry.write_text(content, encoding="utf-8")
        assert execute._names_a_workflow("new tab") is False

        with patch("lucid.executor.actions.Actions.run", return_value="key ctrl+t") as run:
            blob = _run(execute, "new tab")

        assert "[instant] new tab (ctrl+t)" in blob
        assert run.call_count == 1
        assert provider.turns == 0


def test_a_command_line_run_marks_its_terminal_as_lucids(tmp_path, monkeypatch) -> None:
    from lucid.agent import execute_mode as execute_mod

    monkeypatch.setenv("LUCID_DATA_DIR", str(tmp_path))
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()
    settings = settings_mod.get_settings()
    asked: list[bool] = []

    def fake_target(from_terminal: bool = False) -> FakeTarget:
        asked.append(from_terminal)
        return FakeTarget()

    monkeypatch.setattr(execute_mod, "WindowTarget", fake_target)
    ExecuteMode(settings, _ScriptedProvider())
    ExecuteMode(settings, _ScriptedProvider(), from_terminal=True)

    assert asked == [False, True]


def test_a_new_conversation_forgets_what_again_would_repeat(tmp_path, monkeypatch) -> None:
    execute, _provider, _settings = _execute(tmp_path, monkeypatch)

    with patch("lucid.executor.actions.Actions.run", return_value="scrolled down x3"):
        _run(execute, "scroll down")
    assert execute._instant.match("again") is not None

    execute.reset()
    assert execute._instant.match("again") is None


def test_a_dry_run_of_an_instant_command(tmp_path, monkeypatch, desktop_spy) -> None:
    execute, provider, settings = _execute(tmp_path, monkeypatch)
    settings.executor.dry_run = True

    blob = _run(execute, "new tab")

    assert provider.turns == 0
    assert "[dry-run] would run key (keys=['ctrl', 't'])" in blob
    assert "[done] dry run: nothing was sent to the desktop" in blob
    assert desktop_spy == []
    assert _left_anything(tmp_path) == []
