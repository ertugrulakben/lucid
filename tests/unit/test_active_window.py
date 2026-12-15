"""Active-window detection must work without psutil, which is not a dependency.

The screenshot blacklist (password managers, private browsing) is decided from
the active window's title, so losing window detection silently turns it off.
"""

from __future__ import annotations

import os
import sys

import pytest

import lucid.capture as capture
from lucid.capture import windows


class _FakeWin32Gui:
    def GetForegroundWindow(self) -> int:
        return 4242

    def GetWindowText(self, hwnd: int) -> str:
        return "Vault - Bitwarden"

    def GetWindowRect(self, hwnd: int) -> tuple[int, int, int, int]:
        return (10, 20, 110, 220)


class _FakeWin32Process:
    def GetWindowThreadProcessId(self, hwnd: int) -> tuple[int, int]:
        return (1, 777)


@pytest.fixture
def no_psutil(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "psutil", None)
    monkeypatch.setattr(windows, "win32gui", _FakeWin32Gui())
    monkeypatch.setattr(windows, "win32process", _FakeWin32Process())
    monkeypatch.setattr(windows, "process_name", lambda pid: f"pid-{pid}.exe")


def test_active_window_is_reported_without_psutil(no_psutil: None) -> None:
    active = windows.ActiveWindow.current()

    assert active is not None
    assert active.title == "Vault - Bitwarden"
    assert active.process == "pid-777.exe"
    assert (active.pid, active.hwnd) == (777, 4242)
    assert active.bounds == (10, 20, 110, 220)


def test_blacklisted_window_is_never_captured(
    no_psutil: None, monkeypatch: pytest.MonkeyPatch, tmp_settings
) -> None:
    def _refuse(*_args, **_kwargs):
        raise AssertionError("a blacklisted window was read")

    monkeypatch.setattr(capture.ScreenshotGrabber, "grab", _refuse)
    monkeypatch.setattr(capture, "capture_a11y_tree", _refuse)
    monkeypatch.setattr(capture, "list_windows", _refuse)

    snapshot = capture.ContextSnapshot.capture(tmp_settings)

    assert snapshot.active is not None
    assert snapshot.image_path is None
    assert snapshot.a11y_tree is None
    assert snapshot.windows == []


def test_process_name_is_unknown_for_a_process_that_cannot_be_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(windows, "psutil", None)

    assert windows.process_name(0) == "unknown"


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows for the image name")
def test_process_name_of_this_process_without_psutil(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "psutil", None)

    assert windows.process_name(os.getpid()).lower().startswith("python")
