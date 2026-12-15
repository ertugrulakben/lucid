"""A scroll notch is one wheel detent on every platform.

``pyautogui.scroll`` is replaced in every test here, so nothing reaches the
real mouse.
"""

from __future__ import annotations

import pytest

from lucid.executor import actions as actions_mod
from lucid.executor.actions import MAX_SCROLL_NOTCHES, WHEEL_DELTA, Actions, wheel_units
from lucid.llm.schemas import ActionBlock


def test_wheel_units_per_platform() -> None:
    assert wheel_units(3, "win32") == 3 * WHEEL_DELTA
    assert wheel_units(-2, "win32") == -2 * WHEEL_DELTA
    assert wheel_units(3, "linux") == 3
    assert wheel_units(-2, "darwin") == -2


@pytest.fixture
def wheel(monkeypatch: pytest.MonkeyPatch, tmp_settings) -> tuple[Actions, list[int]]:
    sent: list[int] = []
    monkeypatch.setattr(actions_mod.pyautogui, "scroll", lambda delta, *a, **k: sent.append(delta))
    monkeypatch.setattr(actions_mod.pyautogui, "moveTo", lambda *a, **k: None)
    return Actions(tmp_settings), sent


def _scroll(**params: object) -> ActionBlock:
    return ActionBlock(id="s", action="scroll", params=dict(params))


def test_scroll_sends_whole_notches(wheel: tuple[Actions, list[int]]) -> None:
    actions, sent = wheel

    assert actions.run(_scroll(scroll_direction="down", scroll_amount=3)) == "scrolled down x3"
    assert actions.run(_scroll(scroll_direction="up", scroll_amount=2)) == "scrolled up x2"

    assert sent == [wheel_units(-3), wheel_units(2)]


def test_scroll_amount_defaults_to_three_and_is_bounded(wheel: tuple[Actions, list[int]]) -> None:
    actions, sent = wheel

    actions.run(_scroll())
    actions.run(_scroll(scroll_direction="down", scroll_amount=None))
    actions.run(_scroll(scroll_direction="up", scroll_amount=100_000))
    actions.run(_scroll(scroll_direction="up", scroll_amount=-4))

    assert sent == [
        wheel_units(-3),
        wheel_units(-3),
        wheel_units(MAX_SCROLL_NOTCHES),
        wheel_units(4),
    ]
