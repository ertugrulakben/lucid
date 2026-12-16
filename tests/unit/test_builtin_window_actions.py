"""The registered focus_window and click_element actions follow the shared window rules.

The desktop is the stand-in from ``instant_fakes``; nothing real is focused or clicked.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from lucid.actions.builtin import click_element as click_mod
from lucid.actions.builtin import focus_window as focus_mod
from lucid.actions.registry import ActionContext, ActionError
from lucid.actions.schemas import ClickElementParams, FocusWindowParams
from lucid.desktop.target import WindowInfo

from .instant_fakes import EDITOR_WINDOW, LUCID_WINDOW, OTHER_PID, FakeTarget

BROWSER_WINDOW = WindowInfo(hwnd=3, title="Inbox - Google Chrome", pid=OTHER_PID + 1)
GITHUB_WINDOW = WindowInfo(hwnd=4, title="GitHub Desktop", pid=OTHER_PID + 2)


@pytest.fixture
def clicks(monkeypatch) -> list[tuple[int, int]]:
    done: list[tuple[int, int]] = []
    fake = SimpleNamespace(click=lambda x, y: done.append((x, y)))
    monkeypatch.setitem(sys.modules, "pyautogui", fake)
    return done


def _use(monkeypatch, module, target: FakeTarget) -> FakeTarget:
    monkeypatch.setattr(module, "WindowTarget", lambda: target)
    return target


# ------------------------------- focus_window -------------------------------- #


def _focus(title: str, case_sensitive: bool = False) -> str:
    params = FocusWindowParams(title=title, case_sensitive=case_sensitive)
    return focus_mod.focus_window(ActionContext(), params)


def test_focus_window_brings_the_named_window_forward(monkeypatch) -> None:
    target = _use(
        monkeypatch,
        focus_mod,
        FakeTarget(windows=(LUCID_WINDOW, EDITOR_WINDOW, BROWSER_WINDOW)),
    )
    assert _focus("chrome") == "focused: 'Inbox - Google Chrome'"
    assert target.focused == [BROWSER_WINDOW.hwnd]


def test_focus_window_needs_the_start_of_a_word(monkeypatch) -> None:
    target = _use(monkeypatch, focus_mod, FakeTarget(windows=(EDITOR_WINDOW, GITHUB_WINDOW)))
    with pytest.raises(ActionError, match="no window matching 'it'"):
        _focus("it")
    assert target.focused == []


def test_focus_window_never_picks_lucid(monkeypatch) -> None:
    target = _use(monkeypatch, focus_mod, FakeTarget(windows=(LUCID_WINDOW, EDITOR_WINDOW)))
    with pytest.raises(ActionError, match="no window matching"):
        _focus("Lucid")
    assert target.focused == []


def test_focus_window_reports_a_refusal(monkeypatch) -> None:
    _use(monkeypatch, focus_mod, FakeTarget(windows=(EDITOR_WINDOW,), focus_works=False))
    with pytest.raises(ActionError, match="focus refused by Windows"):
        _focus("notes")


def test_focus_window_keeps_case_when_asked(monkeypatch) -> None:
    target = _use(monkeypatch, focus_mod, FakeTarget(windows=(BROWSER_WINDOW,)))
    with pytest.raises(ActionError, match="no window matching"):
        _focus("chrome", case_sensitive=True)
    assert _focus("Chrome", case_sensitive=True) == "focused: 'Inbox - Google Chrome'"
    assert target.focused == [BROWSER_WINDOW.hwnd]


def test_focus_window_needs_windows(monkeypatch) -> None:
    _use(monkeypatch, focus_mod, FakeTarget(available=False))
    with pytest.raises(ActionError, match="requires Windows"):
        _focus("notes")


# ------------------------------- click_element ------------------------------- #


def _click(name: str, role: str | None = None) -> str:
    return click_mod.click_element(ActionContext(), ClickElementParams(name=name, role=role))


def test_click_element_clicks_inside_the_foreground_window(monkeypatch, clicks) -> None:
    target = _use(
        monkeypatch,
        click_mod,
        FakeTarget(elements={(EDITOR_WINDOW.hwnd, "Save"): (120, 80)}),
    )
    assert _click("Save", role="button") == "clicked: Save at (120,80)"
    assert clicks == [(120, 80)]
    assert target.looked_up == [(EDITOR_WINDOW.hwnd, "Save")]
    assert target.roles == ["button"]
    assert target.focused == []


def test_click_element_goes_back_to_the_users_window_from_lucid(monkeypatch, clicks) -> None:
    target = _use(
        monkeypatch,
        click_mod,
        FakeTarget(
            foreground=LUCID_WINDOW,
            elements={(EDITOR_WINDOW.hwnd, "Save"): (120, 80)},
        ),
    )
    assert _click("Save") == "clicked: Save at (120,80)"
    assert target.focused == [EDITOR_WINDOW.hwnd]
    assert target.looked_up == [(EDITOR_WINDOW.hwnd, "Save")]


def test_click_element_does_not_guess(monkeypatch, clicks) -> None:
    _use(monkeypatch, click_mod, FakeTarget(elements={}))
    with pytest.raises(ActionError, match="no single element named 'Save'"):
        _click("Save")
    assert clicks == []


def test_click_element_refuses_a_covered_control(monkeypatch, clicks) -> None:
    _use(
        monkeypatch,
        click_mod,
        FakeTarget(
            elements={(EDITOR_WINDOW.hwnd, "Save"): (120, 80)},
            under_at={(120, 80): BROWSER_WINDOW},
        ),
    )
    with pytest.raises(ActionError, match="covered by another window"):
        _click("Save")
    assert clicks == []


def test_click_element_refuses_without_a_window(monkeypatch, clicks) -> None:
    _use(monkeypatch, click_mod, FakeTarget(foreground=None))
    with pytest.raises(ActionError, match="which window has the keyboard focus"):
        _click("Save")

    _use(monkeypatch, click_mod, FakeTarget(foreground=LUCID_WINDOW, windows=(LUCID_WINDOW,)))
    with pytest.raises(ActionError, match="no other window"):
        _click("Save")

    _use(monkeypatch, click_mod, FakeTarget(foreground=LUCID_WINDOW, focus_works=False))
    with pytest.raises(ActionError, match="could not switch to"):
        _click("Save")
    assert clicks == []


def test_click_element_needs_windows(monkeypatch, clicks) -> None:
    _use(monkeypatch, click_mod, FakeTarget(available=False))
    with pytest.raises(ActionError, match="requires Windows"):
        _click("Save")
    assert clicks == []
