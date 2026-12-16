"""Which window a command is meant for.

Instant commands were the first to need this, and the rules below are written
from their side; the module lives in :mod:`lucid.desktop` so that other paths
can use the same rules.

By the time an instant command runs, the keyboard focus is usually on Lucid
itself: the overlay the request was typed into, or the terminal that started
``lucid do``. Keys sent at that moment would land there, so "close tab" would
close a terminal tab. A model-planned task does not have this problem because
the model looks at the screen and picks its window; an instant command has to
be given one.

The rule: if the foreground window is one of Lucid's own (a window of this
process, or the terminal window a command-line run was typed into), the
command goes to the window the user was using before it, which is the next
ordinary window in Z-order. Otherwise the foreground window is the target and
nothing is touched.

Nothing else counts as Lucid's. The terminal or editor that happened to start
the overlay is an ordinary window, and the user may well be working in it.

Everything that reads or changes real windows lives in :class:`WindowTarget`;
the choices themselves (:func:`pick_target`, :func:`find_window`,
:func:`find_element`) are pure functions.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from lucid.textfold import fold_key

log = logging.getLogger("lucid.desktop.target")

# The shell owns the desktop, the taskbar and every File Explorer window. It is
# an ancestor of anything started from the Start menu, so the walk stops there:
# an Explorer window is the user's, not Lucid's.
_SHELL_PROCESSES = frozenset({"explorer.exe"})
_SHELL_CLASSES = frozenset({"progman", "workerw", "shell_traywnd", "shell_secondarytraywnd"})
_MAX_ANCESTORS = 12
# A named element is clicked only when the whole accessibility tree of its
# window was read and the name is in it once. A window with more controls
# than this, or nested deeper, is left to the model.
_MAX_ELEMENT_DEPTH = 40
_MAX_ELEMENTS = 2000


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    class_name: str = ""
    visible: bool = True
    minimized: bool = False
    topmost: bool = False
    tool: bool = False
    cloaked: bool = False
    #: Zero width or height: a helper window nobody can see or work in.
    empty: bool = False


Pids = frozenset[int] | set[int]
Handles = frozenset[int] | set[int]


def _is_open(window: WindowInfo, own_pids: Pids, skip: Handles) -> bool:
    """An app window that is not one of Lucid's; it may be minimized."""
    return (
        window.visible
        and not window.tool
        and not window.cloaked
        and not window.empty
        and bool(window.title.strip())
        and window.pid not in own_pids
        and window.hwnd not in skip
        and window.class_name.lower() not in _SHELL_CLASSES
    )


def is_candidate(window: WindowInfo, own_pids: Pids, skip: Handles = frozenset()) -> bool:
    """A window a person could have been working in, and not one of Lucid's."""
    return _is_open(window, own_pids, skip) and not window.minimized


def pick_target(
    windows: Sequence[WindowInfo], own_pids: Pids, skip: Handles = frozenset()
) -> WindowInfo | None:
    """The window the user was in before Lucid took the focus.

    ``windows`` is in Z-order, top first; ``skip`` holds window handles that
    are Lucid's without belonging to its process (the terminal of a
    command-line run). Always-on-top windows of other apps (video pop-outs,
    widgets) sit above the window in use without being it, so ordinary windows
    are preferred and a topmost one is only a last resort.
    """
    candidates = [window for window in windows if is_candidate(window, own_pids, skip)]
    for window in candidates:
        if not window.topmost:
            return window
    return candidates[0] if candidates else None


def find_window(
    windows: Sequence[WindowInfo], name: str, own_pids: Pids, skip: Handles = frozenset()
) -> WindowInfo | None:
    """The open window ``name`` refers to, or None.

    ``name`` has to start at a word of the title: "chrome" finds "Docs - Google
    Chrome", "it" does not find "GitHub". Of several matches the one used most
    recently wins (``windows`` is in Z-order, top first). Case and Turkish
    diacritics are ignored.
    """
    wanted = fold_key(name)
    if not wanted:
        return None
    starts_a_word = re.compile(rf"(?<!\w){re.escape(wanted)}")
    for window in windows:
        if _is_open(window, own_pids, skip) and starts_a_word.search(fold_key(window.title)):
            return window
    return None


def find_element(
    root: Any,
    name: str,
    max_depth: int = _MAX_ELEMENT_DEPTH,
    max_elements: int = _MAX_ELEMENTS,
    *,
    role: str | None = None,
) -> tuple[int, int] | None:
    """Centre of the one element under ``root`` whose accessible name is ``name``.

    ``root`` is an accessibility node (``Name``, ``BoundingRectangle``,
    ``GetChildren``); it is the window itself and is never the answer.

    The name has to match as a whole, case and Turkish diacritics aside:
    "Save" does not find "Don't save" or "Save as", and "OK" does not find a
    tab called "Outlook". It also has to be there only once, so the whole
    tree is read: a window can have a "Close" button in its title bar and
    another in a dialog, and with no screenshot to look at there is no
    telling which one was meant. A control drawn inside another of the same
    name (the label on a button) is the same control, and the inner one is
    the one used. A control that only sits under another in the tree (a
    folder listed under a folder of the same name) is a second one.

    ``role``, when given, has to be part of the control's type name as well
    ("button" for a ButtonControl), case aside. Only controls of that type
    count, so a name that is there twice can be there once with its role.

    None when the name is not there, when it is there in more than one
    place, and when the tree cannot be read in full: more than
    ``max_elements`` controls or ``max_depth`` levels, or a control that
    does not answer. The caller then leaves the request to the model.
    """
    wanted = fold_key(name)
    if not wanted:
        return None
    kind = (role or "").strip().lower() or None
    try:
        return _only_place(root, wanted, max_depth, max_elements, kind)
    except _UnreadableError:
        # Part of the tree stays unread, so "only once" cannot be said.
        return None


class _UnreadableError(Exception):
    """A control did not say what it is, where it is or what it holds."""


_Box = tuple[int, int, int, int]


def _only_place(
    root: Any, wanted: str, max_depth: int, max_elements: int, kind: str | None = None
) -> tuple[int, int] | None:
    found: list[_Box] = []
    holds_another: set[int] = set()
    # Each node travels with the index of the match it sits under, if any.
    level: list[tuple[Any, int | None]] = [(child, None) for child in _children(root)]
    read = len(level)
    for _depth in range(max_depth):
        if read > max_elements:
            return None
        below: list[tuple[Any, int | None]] = []
        for node, outer in level:
            under = outer
            if fold_key(_node_name(node)) == wanted and (kind is None or kind in _node_kind(node)):
                box = _node_box(node)
                if box is not None:
                    if outer is not None and _within(box, found[outer]):
                        holds_another.add(outer)
                    found.append(box)
                    under = len(found) - 1
            below.extend((child, under) for child in _children(node))
            if read + len(below) > max_elements:
                return None
        if not below:
            places = {_centre(box) for index, box in enumerate(found) if index not in holds_another}
            return places.pop() if len(places) == 1 else None
        read += len(below)
        level = below
    return None


def _children(node: Any) -> list[Any]:
    try:
        return list(node.GetChildren() or [])
    except Exception as exc:
        raise _UnreadableError from exc


def _node_name(node: Any) -> str:
    try:
        return str(getattr(node, "Name", "") or "")
    except Exception as exc:
        raise _UnreadableError from exc


def _node_kind(node: Any) -> str:
    """The control's type name in lower case ("buttoncontrol")."""
    try:
        return str(getattr(node, "ControlTypeName", "") or "").lower()
    except Exception as exc:
        raise _UnreadableError from exc


def _node_box(node: Any) -> _Box | None:
    """Where ``node`` is drawn; None when it has no size or is scrolled out of view."""
    try:
        if getattr(node, "IsOffscreen", False):
            return None
        rect = node.BoundingRectangle
        if rect is None:
            return None
        box = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception as exc:
        raise _UnreadableError from exc
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return box


def _within(inner: _Box, outer: _Box) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def _centre(box: _Box) -> tuple[int, int]:
    return ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)


class WindowTarget:
    """Reads the real window list and hands the focus over. Windows only.

    On other platforms every query returns "nothing", and the runner then
    sends nothing that needs a window.

    ``from_terminal`` is for command-line runs (``lucid do``, ``lucid exec``):
    the terminal window the command was typed into then counts as Lucid's
    own. It is noted right here, while that window still has the focus.
    """

    def __init__(self, from_terminal: bool = False) -> None:
        self._own: frozenset[int] = frozenset({os.getpid()})
        self._terminal: frozenset[int] = frozenset()
        if from_terminal and self.available():
            self._terminal = _terminal_windows(self.foreground())

    # ------------------------------ queries ------------------------------ #

    def available(self) -> bool:
        """Whether this platform lets Lucid see which window has the focus."""
        return sys.platform == "win32"

    def is_ours(self, window: WindowInfo) -> bool:
        """A window of this process, or the terminal a command-line run was typed into."""
        return window.pid in self._own or window.hwnd in self._terminal

    def previous(self) -> WindowInfo | None:
        """The window the user was in before one of ours took the focus."""
        return pick_target(self.windows(), self._own, self._terminal)

    def find(self, name: str) -> WindowInfo | None:
        """The open window ``name`` refers to; never one of ours."""
        return find_window(self.windows(), name, self._own, self._terminal)

    def foreground(self) -> WindowInfo | None:
        if sys.platform != "win32":
            return None
        try:
            import win32gui

            hwnd = win32gui.GetForegroundWindow()
            return _describe(hwnd) if hwnd else None
        except Exception as exc:
            log.debug("foreground query failed: %s", exc)
            return None

    def windows(self) -> list[WindowInfo]:
        """Top-level windows in Z-order, top first."""
        if sys.platform != "win32":
            return []
        found: list[WindowInfo] = []
        try:
            import win32gui

            def _collect(hwnd: int, _extra: object) -> bool:
                info = _describe(hwnd)
                if info is not None:
                    found.append(info)
                return True

            win32gui.EnumWindows(_collect, None)
        except Exception as exc:
            log.debug("window enumeration failed: %s", exc)
        return found

    def pointer(self) -> tuple[int, int] | None:
        if sys.platform != "win32":
            return None
        try:
            import win32api

            x, y = win32api.GetCursorPos()
            return (int(x), int(y))
        except Exception as exc:
            log.debug("pointer query failed: %s", exc)
            return None

    def window_at(self, point: tuple[int, int]) -> WindowInfo | None:
        """The top-level window under a screen point."""
        if sys.platform != "win32":
            return None
        try:
            import win32con
            import win32gui

            hwnd = win32gui.WindowFromPoint(point)
            if not hwnd:
                return None
            root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT) or hwnd
            return _describe(root)
        except Exception as exc:
            log.debug("window_at failed: %s", exc)
            return None

    def center(self, hwnd: int) -> tuple[int, int] | None:
        if sys.platform != "win32":
            return None
        try:
            import win32gui

            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            return ((left + right) // 2, (top + bottom) // 2)
        except Exception as exc:
            log.debug("center query failed: %s", exc)
            return None

    def element_center(
        self, hwnd: int, name: str, role: str | None = None
    ) -> tuple[int, int] | None:
        """Centre of the one element named ``name`` inside the window ``hwnd``.

        The search never leaves that window. An instant command has no
        screenshot to check a match against, so a button with the same name
        in another app, or on Lucid's own overlay, must not be found. None
        when the window has no such element, or more than one. ``role`` as
        in :func:`find_element`.
        """
        if sys.platform != "win32":
            return None
        try:
            import uiautomation as auto

            root = auto.ControlFromHandle(hwnd)
        except Exception as exc:
            log.debug("accessibility root unavailable: %s", exc)
            return None
        return find_element(root, name, role=role) if root is not None else None

    # ------------------------------ actions ------------------------------ #

    def focus(self, hwnd: int, settle_seconds: float = 0.12) -> bool:
        """Bring ``hwnd`` to the foreground; True only once it really is there."""
        if sys.platform != "win32":
            return False
        try:
            import win32con
            import win32gui

            # Only a minimized window is restored: SW_RESTORE on a maximized
            # one would shrink it back to its normal size.
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
        except Exception as exc:
            log.debug("SetForegroundWindow refused: %s", exc)
        deadline = time.monotonic() + max(0.05, settle_seconds * 4)
        while time.monotonic() < deadline:
            current = self.foreground()
            if current is not None and current.hwnd == hwnd:
                time.sleep(settle_seconds)
                return True
            time.sleep(0.02)
        return False


def _describe(hwnd: int) -> WindowInfo | None:
    if sys.platform != "win32":
        return None
    try:
        import win32con
        import win32gui
        import win32process

        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return WindowInfo(
            hwnd=int(hwnd),
            title=win32gui.GetWindowText(hwnd) or "",
            pid=int(pid),
            class_name=win32gui.GetClassName(hwnd) or "",
            visible=bool(win32gui.IsWindowVisible(hwnd)),
            minimized=bool(win32gui.IsIconic(hwnd)),
            topmost=bool(ex_style & win32con.WS_EX_TOPMOST),
            tool=bool(ex_style & win32con.WS_EX_TOOLWINDOW),
            cloaked=_is_cloaked(hwnd),
            empty=right <= left or bottom <= top,
        )
    except Exception as exc:
        log.debug("could not describe window %s: %s", hwnd, exc)
        return None


_DWMWA_CLOAKED = 14


def _is_cloaked(hwnd: int) -> bool:
    """True for windows Windows keeps "visible" but does not show.

    Suspended Store apps and windows on other virtual desktops pass
    ``IsWindowVisible``; the DWM cloak flag is what tells them apart.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    try:
        cloaked = wintypes.DWORD(0)
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
        failed = dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return failed == 0 and cloaked.value != 0
    except Exception:
        return False


def family_from(
    parents: dict[int, tuple[int, str]],
    pid: int,
    created: Callable[[int], int | None] | None = None,
    shell: frozenset[str] = _SHELL_PROCESSES,
) -> set[int]:
    """``pid`` and its ancestors, stopping before the Windows shell.

    ``parents`` maps a process id to ``(parent id, image name)``. Windows
    reuses process ids, so a recorded parent id can by now belong to an
    unrelated program; ``created`` (process id -> start time) lets the walk
    stop at a "parent" that is younger than its child.
    """
    family = {pid}
    current = pid
    for _ in range(_MAX_ANCESTORS):
        entry = parents.get(current)
        if entry is None:
            break
        parent = entry[0]
        if parent in family or parent <= 4:  # 0 and 4 are the idle and system processes
            break
        parent_entry = parents.get(parent)
        if parent_entry is None or parent_entry[1].lower() in shell:
            break
        if created is not None:
            parent_start, child_start = created(parent), created(current)
            if parent_start is None or child_start is None or parent_start > child_start:
                break
        family.add(parent)
        current = parent
    return family


_GA_ROOTOWNER = 3


def _terminal_windows(foreground: WindowInfo | None) -> frozenset[int]:
    """Handles of the terminal window this process runs in.

    Two signs are used because neither covers every terminal. The console
    window's root owner is the terminal window itself, both for the classic
    console and for Windows Terminal. An editor's built-in terminal has no
    such link, but the editor is then one of the processes that started this
    one, and its window has the focus while the command is being typed.
    """
    found: set[int] = set()
    console = _console_root_window()
    if console:
        found.add(console)
    if foreground is not None and foreground.pid in _launcher_pids():
        found.add(foreground.hwnd)
    return frozenset(found)


def _console_root_window() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32.GetConsoleWindow.argtypes = []
        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        console = kernel32.GetConsoleWindow()
        if not console:
            return 0
        return int(user32.GetAncestor(console, _GA_ROOTOWNER) or console)
    except Exception as exc:
        log.debug("console window lookup failed: %s", exc)
        return 0


def _launcher_pids() -> set[int]:
    """The processes that started this one, stopping before the Windows shell."""
    if sys.platform != "win32":
        return set()
    pid = os.getpid()
    try:
        return family_from(_process_table(), pid, created=_process_start) - {pid}
    except Exception as exc:
        log.debug("launcher lookup failed: %s", exc)
        return set()


def _process_start(pid: int) -> int | None:
    """Start time of ``pid`` as a FILETIME integer, or None when it cannot be read."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    query_limited_information = 0x1000
    handle = kernel32.OpenProcess(query_limited_information, False, int(pid))
    if not handle:
        return None
    try:
        start, end, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(start),
            ctypes.byref(end),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        return (int(start.dwHighDateTime) << 32) | int(start.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def _process_table() -> dict[int, tuple[int, str]]:
    """Process id -> (parent id, image name), from a Toolhelp snapshot."""
    if sys.platform != "win32":
        return {}
    import ctypes
    from ctypes import wintypes

    class _Entry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot_processes = 0x00000002
    invalid_handle = ctypes.c_void_p(-1).value
    handle = kernel32.CreateToolhelp32Snapshot(snapshot_processes, 0)
    if not handle or handle == invalid_handle:
        return {}
    table: dict[int, tuple[int, str]] = {}
    try:
        entry = _Entry()
        entry.dwSize = ctypes.sizeof(_Entry)
        more = kernel32.Process32FirstW(handle, ctypes.byref(entry))
        while more:
            table[int(entry.th32ProcessID)] = (
                int(entry.th32ParentProcessID),
                str(entry.szExeFile),
            )
            more = kernel32.Process32NextW(handle, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(handle)
    return table
