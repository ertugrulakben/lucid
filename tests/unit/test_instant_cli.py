"""``lucid do`` and ``lucid timings`` from the command line.

Only commands that touch nothing are run for real: listings, text that is not
a command, and ``--dry-run`` on commands that need no window.
"""

from __future__ import annotations

import json
import subprocess
import sys

from lucid.instant.cli import run_do


def _run_cli(*args: str) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "lucid", *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return result.returncode, result.stdout


def test_do_is_listed_in_help() -> None:
    rc, out = _run_cli("--help")
    assert rc == 0
    assert "do" in out.split()


def test_do_list_shows_both_languages() -> None:
    rc, out = _run_cli("do", "--list")
    assert rc == 0
    assert "[en]" in out and "[tr]" in out
    assert "scroll_down" in out
    assert "aşağı kaydır" in out


def test_do_list_as_json_for_one_language() -> None:
    rc, out = _run_cli("do", "--list", "--locale", "tr", "--json")
    assert rc == 0
    commands = json.loads(out)["commands"]
    assert commands
    assert {row["locale"] for row in commands} == {"tr"}
    assert {"intent", "example", "locale"} <= set(commands[0])


def test_text_that_is_not_a_command_exits_with_2() -> None:
    rc, out = _run_cli("do", "please reorganise my whole desktop")
    assert rc == 2
    assert "not an instant command" in out


def test_no_text_exits_with_2() -> None:
    rc, out = _run_cli("do")
    assert rc == 2
    assert "give a command" in out


def test_dry_run_reports_what_would_run() -> None:
    rc, out = _run_cli("do", "--dry-run", "--json", "open notepad")
    payload = json.loads(out)
    summary = (rc, payload["ok"], payload["dry_run"], payload["intent"])
    assert summary == (0, True, True, "open_app")
    assert payload["actions"] == [{"action": "open_app", "params": {"app": "notepad"}}]
    assert payload["results"] == ["[dry-run] would run open_app (app='notepad')"]


def test_dry_run_in_plain_text() -> None:
    rc, out = _run_cli("do", "--dry-run", "ekran görüntüsü al")
    assert rc == 0
    assert "[instant] screenshot to the clipboard" in out
    assert "[done] dry run: nothing was sent to the desktop" in out


def test_run_do_in_process_never_prints_typed_text(capsys, desktop_spy, monkeypatch) -> None:
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()
    rc = run_do('type "hunter2 is the code word"', dry_run=True, json_output=True)
    # Reduce the output to a yes/no first: it can name a window of this machine.
    leaked = "hunter2" in capsys.readouterr().out

    assert rc in (0, 1)  # 1 when this machine has no foreground window to report
    assert leaked is False
    assert desktop_spy == []
    settings_mod.get_settings.cache_clear()


def test_delay_is_skipped_in_a_dry_run(capsys, desktop_spy, monkeypatch) -> None:
    from types import SimpleNamespace

    from lucid.config import settings as settings_mod
    from lucid.instant import cli as cli_mod

    slept: list[float] = []
    settings_mod.get_settings.cache_clear()
    monkeypatch.setattr(cli_mod, "time", SimpleNamespace(sleep=slept.append))
    rc = run_do("open notepad", dry_run=True, delay=30.0)
    capsys.readouterr()

    assert rc == 0
    assert slept == []
    assert desktop_spy == []
    settings_mod.get_settings.cache_clear()


def test_delay_is_capped(capsys, desktop_spy, monkeypatch) -> None:
    from types import SimpleNamespace

    from lucid.instant import cli as cli_mod

    from .instant_fakes import FakeTarget

    slept: list[float] = []
    made = _stand_ins(monkeypatch, FakeTarget())
    monkeypatch.setattr(cli_mod, "time", SimpleNamespace(sleep=slept.append))
    rc = run_do("new tab", delay=999.0)
    capsys.readouterr()

    assert rc == 0
    assert slept == [cli_mod.MAX_DELAY_SECONDS]
    assert [call.action for call in made[0].calls] == ["key"]
    assert desktop_spy == []


def _stand_ins(monkeypatch, target, asked: list[bool] | None = None) -> list:
    """Make ``run_do`` build its runner on a made-up desktop; returns the executors it made."""
    from lucid.desktop import target as target_mod
    from lucid.instant import runner as runner_mod

    from .instant_fakes import FakeSafety, RecordingActions

    made: list[RecordingActions] = []
    real_runner = runner_mod.InstantRunner

    def _target(from_terminal: bool = False):
        if asked is not None:
            asked.append(from_terminal)
        return target

    def _runner(settings, target=None, **_ignored):
        actions = RecordingActions()
        made.append(actions)
        return real_runner(settings, actions=actions, safety=FakeSafety(), target=target)

    monkeypatch.setattr(target_mod, "WindowTarget", _target, raising=True)
    monkeypatch.setattr(runner_mod, "InstantRunner", _runner, raising=True)
    return made


def test_the_terminal_the_command_was_typed_into_is_told_apart(
    capsys, desktop_spy, monkeypatch
) -> None:
    from .instant_fakes import FakeTarget

    asked: list[bool] = []
    _stand_ins(monkeypatch, FakeTarget(), asked)
    rc = run_do("new tab")
    capsys.readouterr()

    assert rc == 0
    assert asked == [True]


def test_a_named_window_gets_the_command(capsys, desktop_spy, monkeypatch) -> None:
    from lucid.desktop.target import WindowInfo

    from .instant_fakes import EDITOR_WINDOW, LUCID_WINDOW, FakeTarget

    browser = WindowInfo(hwnd=4, title="Docs - Google Chrome", pid=400)
    target = FakeTarget(foreground=EDITOR_WINDOW, windows=(EDITOR_WINDOW, browser, LUCID_WINDOW))
    made = _stand_ins(monkeypatch, target)
    rc = run_do("new tab", window="chrome")
    capsys.readouterr()

    assert rc == 0
    assert target.focused == [browser.hwnd]
    assert [call.action for call in made[0].calls] == ["key"]
    assert desktop_spy == []


def test_a_named_window_that_is_not_open_stops_the_command(
    capsys, desktop_spy, monkeypatch
) -> None:
    from .instant_fakes import FakeTarget

    target = FakeTarget()
    made = _stand_ins(monkeypatch, target)
    rc = run_do("new tab", window="no such window")
    out = capsys.readouterr().out

    assert rc == 1
    assert "no window matching 'no such window'" in out
    assert target.focused == []
    assert made[0].calls == []
    assert desktop_spy == []
