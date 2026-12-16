"""Bring the window the given title names to the foreground.

The window is found and focused by :class:`lucid.desktop.target.WindowTarget`,
by the rules instant commands follow: the text has to start at a word of the
window title (case and Turkish diacritics aside), the most recently used of
several matches wins, Lucid's own windows are never picked, and success is
read back from Windows instead of assumed.
"""

from __future__ import annotations

from lucid.actions.registry import ActionContext, ActionError, register_action
from lucid.actions.schemas import FocusWindowParams
from lucid.desktop.target import WindowTarget


@register_action(
    name="focus_window",
    schema=FocusWindowParams,
    summary="Activate the top-level window with a word in its title that starts with the text.",
)
def focus_window(ctx: ActionContext, params: FocusWindowParams) -> str:
    target = WindowTarget()
    if not target.available():
        raise ActionError("focus_window requires Windows")
    window = target.find(params.title)
    if window is None or (params.case_sensitive and params.title not in window.title):
        raise ActionError(f"no window matching {params.title!r}")
    if not target.focus(window.hwnd):
        raise ActionError(f"focus refused by Windows ({window.title!r})")
    return f"focused: {window.title!r}"
