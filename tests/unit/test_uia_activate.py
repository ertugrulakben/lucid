"""Pressing a control through its UI Automation pattern, with the mouse as the last resort.

The controls are stand-ins; nothing real is pressed and the mouse never moves.
"""

from __future__ import annotations

import contextlib
import sys
import threading
from types import SimpleNamespace

import pytest

from lucid.executor import actions as actions_mod
from lucid.executor import uia_activate as uia
from lucid.executor.actions import Actions
from lucid.llm.schemas import ActionBlock


class _Pattern:
    def __init__(
        self,
        calls: list[str],
        ok: object = True,
        state: int | None = None,
        default_action: str = "",
        gate: threading.Event | None = None,
    ) -> None:
        self.calls = calls
        self.ok = ok
        self.state = state
        self.default_action = default_action
        self.gate = gate

    def _do(self, what: str) -> object:
        self.calls.append(what)
        if self.gate is not None:
            self.gate.wait(5)
        if isinstance(self.ok, Exception):
            raise self.ok
        return self.ok

    def Invoke(self, waitTime: float) -> object:
        return self._do("Invoke")

    def Toggle(self, waitTime: float) -> object:
        return self._do("Toggle")

    def Select(self, waitTime: float) -> object:
        return self._do("Select")

    def Expand(self, waitTime: float) -> object:
        return self._do("Expand")

    def DoDefaultAction(self, waitTime: float) -> object:
        return self._do("DoDefaultAction")

    @property
    def ExpandCollapseState(self) -> int | None:
        return self.state

    @property
    def DefaultAction(self) -> str:
        return self.default_action


class _Control:
    def __init__(
        self,
        calls: list[str],
        patterns: dict[int, _Pattern] | None = None,
        kind: str = "ButtonControl",
        name: str = "Save",
        rect: tuple[int, int, int, int] = (0, 0, 40, 20),
    ) -> None:
        self.calls = calls
        self.patterns = dict(patterns or {})
        self.ControlTypeName = kind
        self.Name = name
        self.BoundingRectangle = SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3]
        )

    def GetPattern(self, pattern_id: int) -> _Pattern | None:
        return self.patterns.get(pattern_id)

    def SetFocus(self) -> bool:
        self.calls.append("SetFocus")
        return True

    def GetChildren(self) -> list:
        return []


@pytest.fixture(autouse=True)
def _no_com(monkeypatch) -> None:
    # The worker thread would set up COM for UI Automation; the stand-ins need none.
    monkeypatch.setattr(uia, "_com_for_this_thread", contextlib.nullcontext)


def _mouse(calls: list[str]):
    def click() -> str:
        calls.append("mouse")
        return "clicked 'Save' at 20,10"

    return click


def test_invoke_comes_first() -> None:
    calls: list[str] = []
    control = _Control(
        calls,
        {
            uia.INVOKE: _Pattern(calls),
            uia.TOGGLE: _Pattern(calls),
            uia.LEGACY_IACCESSIBLE: _Pattern(calls, default_action="Press"),
        },
    )
    assert uia.activate(control, "Save", _mouse(calls)) == "invoked 'Save' (Invoke)"
    assert calls == ["Invoke"]


@pytest.mark.parametrize(
    ("pattern_id", "kind", "said", "done"),
    [
        (uia.TOGGLE, "CheckBoxControl", "toggled 'Save' (Toggle)", "Toggle"),
        (uia.SELECTION_ITEM, "TabItemControl", "selected 'Save' (SelectionItem)", "Select"),
    ],
)
def test_the_pattern_the_control_offers_is_used(pattern_id, kind, said, done) -> None:
    calls: list[str] = []
    control = _Control(calls, {pattern_id: _Pattern(calls)}, kind=kind)
    assert uia.activate(control, "Save", _mouse(calls)) == said
    assert calls == [done]


def test_only_a_collapsed_control_is_expanded() -> None:
    calls: list[str] = []
    closed = _Control(calls, {uia.EXPAND_COLLAPSE: _Pattern(calls, state=uia.COLLAPSED)})
    assert uia.activate(closed, "Save", _mouse(calls)) == "expanded 'Save' (ExpandCollapse)"
    assert calls == ["Expand"]

    calls.clear()
    opened = _Control(calls, {uia.EXPAND_COLLAPSE: _Pattern(calls, state=1)})
    assert uia.activate(opened, "Save", _mouse(calls)) == "clicked 'Save' at 20,10"
    assert calls == ["mouse"]


def test_a_text_field_gets_the_focus() -> None:
    calls: list[str] = []
    field = _Control(calls, kind="EditControl")
    assert uia.activate(field, "Name", _mouse(calls)) == "focused the field 'Name' (SetFocus)"
    assert calls == ["SetFocus"]


def test_the_legacy_default_action_needs_a_name() -> None:
    calls: list[str] = []
    silent = _Control(calls, {uia.LEGACY_IACCESSIBLE: _Pattern(calls, default_action=" ")})
    assert uia.activate(silent, "Save", _mouse(calls)) == "clicked 'Save' at 20,10"
    assert calls == ["mouse"]

    calls.clear()
    pressable = _Control(calls, {uia.LEGACY_IACCESSIBLE: _Pattern(calls, default_action="Press")})
    assert uia.activate(pressable, "Save", _mouse(calls)) == "activated 'Save' (LegacyIAccessible)"
    assert calls == ["DoDefaultAction"]


def test_a_refusal_moves_on_to_the_next_pattern() -> None:
    calls: list[str] = []
    control = _Control(
        calls,
        {
            uia.INVOKE: _Pattern(calls, ok=OSError("not enabled")),
            uia.TOGGLE: _Pattern(calls, ok=False),
            uia.SELECTION_ITEM: _Pattern(calls),
        },
    )
    assert uia.activate(control, "Save", _mouse(calls)) == "selected 'Save' (SelectionItem)"
    assert calls == ["Invoke", "Toggle", "Select"]


def test_a_control_that_cannot_be_asked_is_clicked() -> None:
    calls: list[str] = []
    control = _Control(calls, kind="TextControl")

    def broken(_pattern_id: int) -> None:
        raise OSError("element gone")

    control.GetPattern = broken  # type: ignore[method-assign]
    assert uia.activate(control, "Save", _mouse(calls)) == "clicked 'Save' at 20,10"
    assert calls == ["mouse"]


def test_an_invoke_that_does_not_return_is_not_pressed_again() -> None:
    calls: list[str] = []
    gate = threading.Event()
    control = _Control(
        calls,
        {uia.INVOKE: _Pattern(calls, gate=gate), uia.TOGGLE: _Pattern(calls)},
    )
    try:
        said = uia.activate(control, "Save", _mouse(calls), invoke_timeout=0.05)
    finally:
        gate.set()
    assert said.startswith("invoked 'Save' (Invoke); no answer within 0.05 s")
    assert "not pressed again" in said
    assert calls == ["Invoke"]


# ------------------------ Execute's click_element ------------------------- #


def _desktop(monkeypatch, control: _Control) -> list[tuple]:
    """A foreground window holding ``control``, and a mouse that only takes notes."""
    root = SimpleNamespace(Name="window", ControlTypeName="WindowControl")
    root.GetChildren = lambda: [control]
    auto = SimpleNamespace(GetFocusedControl=lambda: root, GetRootControl=lambda: root)
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setattr(actions_mod.sys, "platform", "win32")
    mouse: list[tuple] = []
    fake = SimpleNamespace(
        moveTo=lambda x, y, duration=0: mouse.append(("moveTo", x, y)),
        click=lambda button="left", clicks=1: mouse.append(("click", button, clicks)),
    )
    monkeypatch.setattr(actions_mod, "pyautogui", fake)
    return mouse


def _click(settings, **params) -> str:
    settings.executor.dry_run = False
    return Actions(settings).run(ActionBlock(id="t", action="click_element", params=params))


def test_execute_presses_a_button_without_the_mouse(tmp_settings, monkeypatch) -> None:
    calls: list[str] = []
    mouse = _desktop(monkeypatch, _Control(calls, {uia.INVOKE: _Pattern(calls)}))
    assert _click(tmp_settings, element_name="save") == "invoked 'Save' (Invoke)"
    assert calls == ["Invoke"]
    assert mouse == []


def test_execute_falls_back_to_the_mouse(tmp_settings, monkeypatch) -> None:
    calls: list[str] = []
    mouse = _desktop(monkeypatch, _Control(calls, kind="TextControl"))
    assert _click(tmp_settings, element_name="Save") == "clicked 'Save' at 20,10"
    assert mouse == [("moveTo", 20, 10), ("click", "left", 1)]


@pytest.mark.parametrize(("button", "clicks"), [("right", 1), ("left", 2)])
def test_execute_right_and_double_clicks_stay_mouse_clicks(
    tmp_settings, monkeypatch, button, clicks
) -> None:
    calls: list[str] = []
    mouse = _desktop(monkeypatch, _Control(calls, {uia.INVOKE: _Pattern(calls)}))
    result = _click(tmp_settings, element_name="Save", button=button, clicks=clicks)
    assert result == "clicked 'Save' at 20,10"
    assert calls == []
    assert mouse == [("moveTo", 20, 10), ("click", button, clicks)]
