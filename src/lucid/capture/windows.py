"""Active window detection and window list enumeration on Windows."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("lucid.capture.windows")

try:
    import pygetwindow as gw
except ImportError:
    gw = None  # type: ignore[assignment]

if sys.platform == "win32":
    try:
        import win32gui
        import win32process
    except ImportError:
        win32gui = None  # type: ignore[assignment]
        win32process = None  # type: ignore[assignment]
    # psutil is not a dependency. It only supplies the process name, so its
    # absence must not switch off window detection: the screenshot blacklist
    # (password managers, private browsing) depends on the window title.
    try:
        import psutil
    except ImportError:
        psutil = None  # type: ignore[assignment]
else:
    win32gui = None  # type: ignore[assignment]
    win32process = None  # type: ignore[assignment]
    psutil = None  # type: ignore[assignment]

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_MAX_IMAGE_PATH = 32768


def process_name(pid: int) -> str:
    """Executable name of ``pid`` (``chrome.exe``), or ``"unknown"``.

    Uses psutil when it happens to be installed and asks Windows directly
    otherwise, so the answer does not depend on an optional package.
    """
    if psutil is not None:
        try:
            return str(psutil.Process(pid).name())
        except psutil.Error:
            pass
    if sys.platform != "win32":
        return "unknown"
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return "unknown"
    try:
        size = wintypes.DWORD(_MAX_IMAGE_PATH)
        buffer = ctypes.create_unicode_buffer(_MAX_IMAGE_PATH)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return "unknown"
        return buffer.value.rsplit("\\", 1)[-1] or "unknown"
    finally:
        kernel32.CloseHandle(handle)


@dataclass
class ActiveWindow:
    title: str
    process: str
    pid: int
    hwnd: int
    bounds: tuple[int, int, int, int] | None = None

    @classmethod
    def current(cls) -> ActiveWindow | None:
        if win32gui is None:
            return None
        try:
            hwnd = win32gui.GetForegroundWindow()
            if hwnd == 0:
                return None
            title = win32gui.GetWindowText(hwnd)
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            rect = win32gui.GetWindowRect(hwnd)
            return cls(
                title=title,
                process=process_name(pid),
                pid=pid,
                hwnd=hwnd,
                bounds=rect,
            )
        except Exception as exc:
            log.debug("ActiveWindow.current failed: %s", exc)
            return None

    def center(self) -> tuple[int, int]:
        if not self.bounds:
            return (0, 0)
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    def matches_blacklist(self, patterns: tuple[str, ...]) -> bool:
        title_lower = self.title.lower()
        return any(p.lower() in title_lower for p in patterns)


def list_windows(limit: int = 25) -> list[dict[str, Any]]:
    if gw is None:
        return []
    result: list[dict[str, Any]] = []
    try:
        for w in gw.getAllWindows():
            if not w.title or not w.visible:
                continue
            result.append(
                {
                    "title": w.title,
                    "left": w.left,
                    "top": w.top,
                    "width": w.width,
                    "height": w.height,
                }
            )
            if len(result) >= limit:
                break
    except Exception as exc:
        log.debug("list_windows failed: %s", exc)
    return result
