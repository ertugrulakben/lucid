"""``lucid do "<command>"``: run one instant command and exit.

No model, no API key and no screenshot are involved, so this is the entry
point to bind to a hotkey tool, a Stream Deck button, a voice shortcut or a
script. Exit codes:

    0 = the command ran (or, with ``--dry-run``, would run)
    1 = the command was recognised but could not run
    2 = the text is not an instant command
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

MAX_DELAY_SECONDS = 30.0


def run_do(
    text: str,
    *,
    dry_run: bool = False,
    json_output: bool = False,
    window: str | None = None,
    delay: float = 0.0,
    list_commands: bool = False,
    locale: str | None = None,
) -> int:
    if list_commands:
        return _print_commands(locale, json_output)

    text = (text or "").strip()
    if not text:
        _say('error: give a command, for example: lucid do "scroll down"', json_output, ok=False)
        return 2

    from lucid.config.settings import get_settings
    from lucid.desktop.target import WindowTarget
    from lucid.privacy import redact_params

    from .runner import InstantRunner

    settings = get_settings()
    if dry_run:
        settings.executor.dry_run = True

    # Made before any delay: the terminal this was typed into still has the
    # focus now, and that is how it is told apart from the user's windows.
    runner = InstantRunner(settings, target=WindowTarget(from_terminal=True))
    command = runner.match(text)
    if command is None:
        _say(
            f"not an instant command: {text!r}. See `lucid do --list`, "
            "or hand the task to a model with `lucid exec`.",
            json_output,
            ok=False,
        )
        return 2

    if delay > 0 and not settings.executor.dry_run:
        time.sleep(min(float(delay), MAX_DELAY_SECONDS))

    named = None
    if window:
        named = runner.target.find(window)
        if named is None:
            _say(f"error: no window matching {window!r}", json_output, ok=False)
            return 1

    outcome = runner.run(command, window=named)
    if json_output:
        payload: dict[str, Any] = {
            "instant": True,
            "ok": outcome.ok,
            "intent": command.intent,
            "label": command.label,
            "locale": command.locale,
            "dry_run": outcome.dry_run,
            "elapsed_ms": round(outcome.elapsed_ms, 1),
            "actions": [
                {"action": name, "params": redact_params(name, params)}
                for name, params in command.actions
            ],
            "results": outcome.results,
            "messages": [line.strip() for line in outcome.lines if line.strip()],
        }
        print(json.dumps(payload, ensure_ascii=False), flush=True)
    else:
        for line in outcome.lines:
            if line.strip():
                print(line.strip(), flush=True)
    return 0 if outcome.ok else 1


def _print_commands(locale: str | None, json_output: bool) -> int:
    from .parser import examples

    rows = examples(locale)
    if json_output:
        payload = [
            {"locale": code, "intent": intent, "example": example} for code, intent, example in rows
        ]
        print(json.dumps({"commands": payload}, ensure_ascii=False), flush=True)
        return 0
    current = ""
    for code, intent, example in rows:
        if code != current:
            current = code
            print(f"[{code}]")
        print(f"  {intent:<20} {example}")
    return 0


def _say(message: str, json_output: bool, *, ok: bool) -> None:
    if json_output:
        print(json.dumps({"instant": False, "ok": ok, "message": message}, ensure_ascii=False))
    else:
        print(message, file=sys.stdout, flush=True)
