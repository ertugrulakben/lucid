"""Stand-ins for the desktop, so instant-command tests never touch a real one."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence

from lucid.desktop.target import WindowInfo, find_window, pick_target
from lucid.executor.safety import SafetyDecision
from lucid.llm.schemas import ActionBlock

LUCID_PID = 100
OTHER_PID = 200

LUCID_WINDOW = WindowInfo(hwnd=1, title="Lucid", pid=LUCID_PID)
EDITOR_WINDOW = WindowInfo(hwnd=2, title="notes.txt - Editor", pid=OTHER_PID)

Point = tuple[int, int]


class FakeTarget:
    """A ``WindowTarget`` whose windows, pointer and focus are whatever a test says.

    Which window is Lucid's, which one the user was in and which one a name
    refers to are decided by the real functions, on the made-up window list.
    """

    def __init__(
        self,
        *,
        foreground: WindowInfo | None = EDITOR_WINDOW,
        windows: Sequence[WindowInfo] = (LUCID_WINDOW, EDITOR_WINDOW),
        own: Iterable[int] = (LUCID_PID,),
        terminal: Iterable[int] = (),
        pointer: Point | None = (500, 500),
        under: WindowInfo | None = EDITOR_WINDOW,
        under_at: Mapping[Point, WindowInfo | None] | None = None,
        focus_works: bool = True,
        centers: Mapping[int, Point] | None = None,
        elements: Mapping[tuple[int, str], Point] | None = None,
        available: bool = True,
    ) -> None:
        self._foreground = foreground
        self._windows = list(windows)
        self._own = frozenset(own)
        self._terminal = frozenset(terminal)
        self._pointer = pointer
        self._under = under
        self._under_at = dict(under_at or {})
        self._focus_works = focus_works
        self._centers = dict(centers or {})
        self._elements = dict(elements or {})
        self._available = available
        self.focused: list[int] = []
        self.looked_up: list[tuple[int, str]] = []
        self.roles: list[str | None] = []

    def available(self) -> bool:
        return self._available

    def is_ours(self, window: WindowInfo) -> bool:
        return window.pid in self._own or window.hwnd in self._terminal

    def previous(self) -> WindowInfo | None:
        return pick_target(self._windows, self._own, self._terminal)

    def find(self, name: str) -> WindowInfo | None:
        return find_window(self._windows, name, self._own, self._terminal)

    def foreground(self) -> WindowInfo | None:
        return self._foreground

    def set_foreground(self, window: WindowInfo | None) -> None:
        """Something else took (or lost) the keyboard focus."""
        self._foreground = window

    def windows(self) -> list[WindowInfo]:
        return list(self._windows)

    def pointer(self) -> Point | None:
        return self._pointer

    def window_at(self, point: Point) -> WindowInfo | None:
        if point in self._under_at:
            return self._under_at[point]
        return self._under

    def center(self, hwnd: int) -> Point | None:
        return self._centers.get(hwnd)

    def element_center(self, hwnd: int, name: str, role: str | None = None) -> Point | None:
        self.looked_up.append((hwnd, name))
        self.roles.append(role)
        return self._elements.get((hwnd, name))

    def focus(self, hwnd: int, settle_seconds: float = 0.0) -> bool:
        self.focused.append(hwnd)
        if not self._focus_works:
            return False
        for window in self._windows:
            if window.hwnd == hwnd:
                self._foreground = window
        return True


class RecordingActions:
    """Stands in for ``Actions``: notes what it is asked to do and does nothing."""

    def __init__(self, results: Iterable[str] = ()) -> None:
        self.calls: list[ActionBlock] = []
        self._results = list(results)

    def run(self, action: ActionBlock) -> str:
        self.calls.append(action)
        return self._results.pop(0) if self._results else "ok"


class FakeSafety:
    """A ``SafetyGuard`` that asks for confirmation when told to, and answers as told.

    ``on_ask`` runs while the "dialog" is open, for tests about what a real
    dialog does to the keyboard focus.
    """

    def __init__(
        self,
        *,
        confirm_reason: str = "",
        answer: bool | None = True,
        on_ask: Callable[[], None] | None = None,
    ) -> None:
        self.confirm_reason = confirm_reason
        self.answer = answer
        self.on_ask = on_ask
        self.asked: list[str] = []

    def evaluate(self, action: ActionBlock) -> SafetyDecision:
        return SafetyDecision(bool(self.confirm_reason), self.confirm_reason)

    def ask_user(self, action: ActionBlock, reason: str) -> bool | None:
        self.asked.append(reason)
        if self.on_ask is not None:
            self.on_ask()
        return self.answer


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now
