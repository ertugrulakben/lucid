"""Prompt input line edit with Enter/Esc handling."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QLineEdit


class PromptBar(QLineEdit):
    submitted = Signal(str)
    cancelled = Signal()
    cycle_mode_requested = Signal()
    # Push-to-talk key held down / let go. Auto-repeat presses are ignored,
    # so holding the key emits one press and one release.
    push_to_talk_pressed = Signal()
    push_to_talk_released = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("LucidPromptBar")
        self.setPlaceholderText("Ask Lucid…  (Ctrl+1/2/3 switch modes, Tab cycles)")
        self.setMinimumWidth(620)
        self.returnPressed.connect(self._emit_submit)
        self._push_to_talk_key: int | None = None

    def set_push_to_talk_key(self, key: int | None) -> None:
        """Key (a ``Qt.Key`` value) that drives push-to-talk; None turns it off."""
        self._push_to_talk_key = key

    def _emit_submit(self) -> None:
        text = self.text().strip()
        if text:
            self.clear()
            self.submitted.emit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            return
        if event.key() == Qt.Key.Key_Tab:
            self.cycle_mode_requested.emit()
            return
        if self._push_to_talk_key is not None and event.key() == self._push_to_talk_key:
            if not event.isAutoRepeat():
                self.push_to_talk_pressed.emit()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._push_to_talk_key is not None and event.key() == self._push_to_talk_key:
            if not event.isAutoRepeat():
                self.push_to_talk_released.emit()
            return
        super().keyReleaseEvent(event)
