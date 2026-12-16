"""Click a UI element identified by its accessibility name (and optional role).

This is the semantic alternative to pixel-coordinate clicks. The element is
looked up through :class:`lucid.desktop.target.WindowTarget`, by the rules
instant commands follow: only inside the target window (the foreground window,
or the one the user was in before one of Lucid's own took the focus), by its
whole name (case and Turkish diacritics aside), and only when it is there
once. The click goes to the centre of its box, and only when the target window
is what lies at that point.
"""

from __future__ import annotations

from lucid.actions.registry import ActionContext, ActionError, register_action
from lucid.actions.schemas import ClickElementParams
from lucid.desktop.target import WindowTarget


@register_action(
    name="click_element",
    schema=ClickElementParams,
    summary="Click the one UI element in the target window with this name, plus optional role.",
)
def click_element(ctx: ActionContext, params: ClickElementParams) -> str:
    target = WindowTarget()
    if not target.available():
        raise ActionError("click_element requires Windows")
    foreground = target.foreground()
    if foreground is None:
        raise ActionError("could not tell which window has the keyboard focus")
    window = target.previous() if target.is_ours(foreground) else foreground
    if window is None:
        raise ActionError("no other window is open to click in")
    if window.hwnd != foreground.hwnd and not target.focus(window.hwnd):
        raise ActionError(f"could not switch to {window.title!r}")

    spot = target.element_center(window.hwnd, params.name, role=params.role)
    if spot is None:
        raise ActionError(
            f"no single element named {params.name!r} role={params.role!r} in {window.title!r}"
        )
    under = target.window_at(spot)
    if under is None or under.hwnd != window.hwnd:
        raise ActionError(f"{params.name!r} is covered by another window")

    try:
        import pyautogui  # type: ignore
    except ImportError as exc:
        raise ActionError("pyautogui is required for click_element") from exc

    pyautogui.click(spot[0], spot[1])
    return f"clicked: {params.name} at ({spot[0]},{spot[1]})"
