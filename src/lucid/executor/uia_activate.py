"""Press a UI control through its own UI Automation pattern instead of the mouse.

A control that says how it is used (a button that can be invoked, a check box
that can be toggled, a tab that can be selected) is used that way. Nothing
then depends on where the pointer lands, on the control being uncovered or on
display scaling, and the mouse does not move under the user's hand. The
patterns are tried in this order; the first one the control offers and
accepts is the one used:

1. Invoke (buttons, links, menu items)
2. Toggle (check boxes, toggle buttons)
3. SelectionItem.Select (tabs, list items, radio buttons)
4. ExpandCollapse.Expand, only while the control is collapsed (combo boxes,
   tree items)
5. SetFocus, for a text field, so that typing goes there
6. LegacyIAccessible.DoDefaultAction, when the control names a default action
   (older controls)

When none of them works the caller's mouse click is used, as before. The
result names the pattern: ``invoked 'Save' (Invoke)``.

Invoke can block until a dialog it opened is closed. It runs on a thread of
its own and is given ``INVOKE_TIMEOUT_SECONDS``; when that passes, the result
says the control was invoked and has not answered yet, and it is not pressed
again.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Iterator
from typing import Any

log = logging.getLogger("lucid.executor.uia_activate")

# UI Automation pattern ids (uiautomation.PatternId; the values are fixed by Windows).
INVOKE = 10000
EXPAND_COLLAPSE = 10005
SELECTION_ITEM = 10010
TOGGLE = 10015
LEGACY_IACCESSIBLE = 10018
COLLAPSED = 0  # uiautomation.ExpandCollapseState.Collapsed

INVOKE_TIMEOUT_SECONDS = 2.0
# How long uiautomation waits after a pattern call (its default is 0.5 s).
SETTLE_SECONDS = 0.1

_TEXT_FIELDS = frozenset({"editcontrol"})


def activate(
    control: Any,
    label: str,
    click: Callable[[], str],
    *,
    invoke_timeout: float = INVOKE_TIMEOUT_SECONDS,
) -> str:
    """Use ``control`` the way it says it is used; ``click()`` when it says nothing.

    ``label`` is the name the result reports. ``click`` performs the mouse
    click and returns its own result.
    """
    invoke = _pattern(control, INVOKE)
    if invoke is not None:
        answered = _on_own_thread(lambda: invoke.Invoke(waitTime=SETTLE_SECONDS), invoke_timeout)
        if answered is None:
            return (
                f"invoked {label!r} (Invoke); no answer within {invoke_timeout:g} s, "
                "it may have opened a dialog, so it was not pressed again"
            )
        if answered:
            return f"invoked {label!r} (Invoke)"

    toggle = _pattern(control, TOGGLE)
    if toggle is not None and _accepted(lambda: toggle.Toggle(waitTime=SETTLE_SECONDS)):
        return f"toggled {label!r} (Toggle)"

    item = _pattern(control, SELECTION_ITEM)
    if item is not None and _accepted(lambda: item.Select(waitTime=SETTLE_SECONDS)):
        return f"selected {label!r} (SelectionItem)"

    expander = _pattern(control, EXPAND_COLLAPSE)
    if (
        expander is not None
        and _read(lambda: expander.ExpandCollapseState) == COLLAPSED
        and _accepted(lambda: expander.Expand(waitTime=SETTLE_SECONDS))
    ):
        return f"expanded {label!r} (ExpandCollapse)"

    kind = str(_read(lambda: control.ControlTypeName) or "").lower()
    if kind in _TEXT_FIELDS and _accepted(control.SetFocus):
        return f"focused the field {label!r} (SetFocus)"

    legacy = _pattern(control, LEGACY_IACCESSIBLE)
    if (
        legacy is not None
        and str(_read(lambda: legacy.DefaultAction) or "").strip()
        and _accepted(lambda: legacy.DoDefaultAction(waitTime=SETTLE_SECONDS))
    ):
        return f"activated {label!r} (LegacyIAccessible)"

    return click()


def _pattern(control: Any, pattern_id: int) -> Any | None:
    try:
        return control.GetPattern(pattern_id)
    except Exception as exc:
        log.debug("pattern %s unavailable: %s", pattern_id, exc)
        return None


def _read(get: Callable[[], Any]) -> Any:
    try:
        return get()
    except Exception as exc:
        log.debug("UI Automation property unreadable: %s", exc)
        return None


def _accepted(call: Callable[[], Any]) -> bool:
    try:
        return bool(call())
    except Exception as exc:
        log.debug("UI Automation call refused: %s", exc)
        return False


def _on_own_thread(call: Callable[[], Any], timeout: float) -> bool | None:
    """``call()`` on a worker thread: its answer, or None while it has not returned."""
    answer: list[bool] = []

    def work() -> None:
        try:
            with _com_for_this_thread():
                answer.append(bool(call()))
        except Exception as exc:
            log.debug("Invoke refused: %s", exc)
            answer.append(False)

    worker = threading.Thread(target=work, name="lucid-uia-invoke", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return None
    return answer[0] if answer else False


@contextlib.contextmanager
def _com_for_this_thread() -> Iterator[None]:
    """UI Automation needs COM set up on every thread that calls it."""
    try:
        import uiautomation as auto
    except ImportError:
        yield
        return
    with auto.UIAutomationInitializerInThread():
        yield
