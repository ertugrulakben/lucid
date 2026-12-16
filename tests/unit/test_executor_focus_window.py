"""Execute's focus_window: the window rules of instant commands, and a read-back focus.

The window list is the stand-in from ``instant_fakes``; ``WindowTarget.focus``
itself runs against stand-in Win32 modules. Nothing real is focused.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

from lucid.desktop import target as target_mod
from lucid.desktop.target import WindowInfo, WindowTarget
from lucid.executor import actions as actions_mod
from lucid.executor.actions import Actions
from lucid.llm.schemas import ActionBlock

from .instant_fakes import EDITOR_WINDOW, LUCID_WINDOW, OTHER_PID, FakeTarget

BROWSER_WINDOW = WindowInfo(hwnd=3, title="Inbox - Google Chrome", pid=OTHER_PID + 1)
GITHUB_WINDOW = WindowInfo(hwnd=4, title="GitHub Desktop", pid=OTHER_PID + 2)


def _focus(settings, monkeypatch, target: FakeTarget, **params) -> str:
    settings.executor.dry_run = False
    monkeypatch.setattr(actions_mod, "WindowTarget", lambda: target)
    action = ActionBlock(id="t", action="focus_window", params=params)
    return Actions(settings).run(action)


def test_the_named_window_is_brought_forward(tmp_settings, monkeypatch) -> None:
    target = FakeTarget(windows=(LUCID_WINDOW, EDITOR_WINDOW, BROWSER_WINDOW))
    result = _focus(tmp_settings, monkeypatch, target, window_title="chrome")
    assert result == "focused: Inbox - Google Chrome"
    assert target.focused == [BROWSER_WINDOW.hwnd]


def test_the_text_has_to_start_a_word(tmp_settings, monkeypatch) -> None:
    # "it" used to find "GitHub Desktop" as a substring.
    target = FakeTarget(windows=(EDITOR_WINDOW, GITHUB_WINDOW))
    assert _focus(tmp_settings, monkeypatch, target, window_title="it") == "no window matching 'it'"
    assert target.focused == []


def test_lucid_is_never_the_window_brought_forward(tmp_settings, monkeypatch) -> None:
    target = FakeTarget(windows=(LUCID_WINDOW, EDITOR_WINDOW))
    result = _focus(tmp_settings, monkeypatch, target, window_title="Lucid")
    assert result == "no window matching 'Lucid'"
    assert target.focused == []


def test_a_refused_focus_is_an_error_not_focused(tmp_settings, monkeypatch) -> None:
    target = FakeTarget(windows=(EDITOR_WINDOW,), focus_works=False)
    result = _focus(tmp_settings, monkeypatch, target, window_title="notes")
    assert result == "error: focus refused by Windows (notes.txt - Editor)"
    assert target.focused == [EDITOR_WINDOW.hwnd]


def test_without_a_title_or_without_windows_nothing_is_tried(tmp_settings, monkeypatch) -> None:
    target = FakeTarget()
    assert _focus(tmp_settings, monkeypatch, target, window_title="  ") == "error: no window_title"
    off = FakeTarget(available=False)
    assert _focus(tmp_settings, monkeypatch, off, window_title="notes") == (
        "error: win32 unavailable"
    )
    assert target.focused == [] and off.focused == []


# ---------------------------- WindowTarget.focus ----------------------------- #


def _win32(monkeypatch, minimized: set[int]) -> list[tuple]:
    calls: list[tuple] = []
    gui = SimpleNamespace(
        IsIconic=lambda hwnd: hwnd in minimized,
        ShowWindow=lambda hwnd, how: calls.append(("ShowWindow", hwnd, how)),
        SetForegroundWindow=lambda hwnd: calls.append(("SetForegroundWindow", hwnd)),
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(SW_RESTORE=9))
    monkeypatch.setattr(target_mod.sys, "platform", "win32")
    return calls


def _in_front(monkeypatch, target: WindowTarget, hwnd: int) -> None:
    window = WindowInfo(hwnd=hwnd, title="front", pid=OTHER_PID)
    monkeypatch.setattr(target, "foreground", lambda: window)


def test_a_maximized_window_is_not_restored(monkeypatch) -> None:
    calls = _win32(monkeypatch, minimized=set())
    target = WindowTarget()
    _in_front(monkeypatch, target, 5)
    assert target.focus(5, settle_seconds=0) is True
    assert calls == [("SetForegroundWindow", 5)]


def test_a_minimized_window_is_restored_first(monkeypatch) -> None:
    calls = _win32(monkeypatch, minimized={5})
    target = WindowTarget()
    _in_front(monkeypatch, target, 5)
    assert target.focus(5, settle_seconds=0) is True
    assert calls == [("ShowWindow", 5, 9), ("SetForegroundWindow", 5)]


def test_focus_is_read_back(monkeypatch) -> None:
    _win32(monkeypatch, minimized=set())
    target = WindowTarget()
    _in_front(monkeypatch, target, 6)  # Windows kept another window in front.
    assert target.focus(5, settle_seconds=0) is False
