"""Two Esc presses within a second, anywhere on the desktop.

Installed only while voice mode is listening, so Esc is not watched
globally otherwise. The hook never swallows the key: every Esc still
reaches the focused window. ``triggered`` is emitted on the Qt main thread
through a queued connection.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("lucid.hotkey.esc_watch")


class DoubleEscWatcher(QObject):
    triggered = Signal()

    def __init__(
        self,
        window_seconds: float = 1.0,
        parent: QObject | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self.window_seconds = window_seconds
        self._clock = clock
        self._last: float | None = None
        self._hook: object | None = None

    @property
    def active(self) -> bool:
        return self._hook is not None

    def start(self) -> None:
        if self._hook is not None:
            return
        import keyboard

        self._last = None
        self._hook = keyboard.on_press_key("esc", self.press, suppress=False)
        log.info("double-Esc watch on")

    def stop(self) -> None:
        if self._hook is None:
            return
        import keyboard

        try:
            keyboard.unhook(self._hook)
        except (KeyError, ValueError):
            pass
        self._hook = None
        self._last = None
        log.info("double-Esc watch off")

    def press(self, _event: object = None) -> None:
        """One Esc press; the second within ``window_seconds`` fires ``triggered``."""
        now = self._clock()
        if self._last is not None and now - self._last <= self.window_seconds:
            self._last = None
            self.triggered.emit()
            return
        self._last = now
