"""Carry out an instant command through the ordinary executor.

The runner adds nothing the Execute loop does not also do to a model-planned
action: every action goes through ``SafetyGuard.evaluate`` (with the confirm
dialog when one is available, and a refusal when none is), and every key
press, click, wheel turn and typed text goes through ``Actions.run``, which
is also where dry-run mode stops everything. What it leaves out is the model
call, the screenshots and the journal session.

A model-planned step has a screenshot to check itself against; an instant
command has none. So the runner settles two things on its own:

* Before the first action it hands the keyboard focus back to the window the
  user was working in (see ``lucid.desktop.target``), and it sends nothing
  when it cannot tell which window that is.
* ``switch to <name>`` is answered from the real window list, and
  ``click "<name>"`` from the accessibility tree of the target window alone,
  so neither can land in a window the user did not mean.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from lucid.config.settings import Settings
from lucid.desktop.target import WindowInfo, WindowTarget
from lucid.executor.actions import DRY_RUN_PREFIX, Actions
from lucid.executor.safety import SafetyGuard
from lucid.llm.schemas import ActionBlock
from lucid.privacy import redact_params

from .parser import InstantCommand, ParseOptions, parse, smaller

log = logging.getLogger("lucid.instant")

# Results that mean "nothing happened", as the executor words them.
_FAILURE_PREFIXES = (
    "error",
    "unsupported action",
    "no window matching",
    "no element matching",
    "focus failed",
    "[timeout]",
)
_POINTER_ACTIONS = frozenset({"left_click", "right_click", "middle_click", "double_click"})
_TITLE_CHARS = 60

# What the safety check said about one action.
_CLEAR, _APPROVED, _STOPPED = "clear", "approved", "stopped"


@dataclass
class InstantOutcome:
    """What happened, as stream lines the overlay and the CLI already understand."""

    command: InstantCommand
    ok: bool
    lines: list[str] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
    #: Nothing was sent and the request may still make sense to a model.
    fall_through: bool = False
    dry_run: bool = False


@dataclass(frozen=True)
class _Landing:
    """Where a command goes: the window, and where to turn the wheel if not at the pointer."""

    window: WindowInfo | None = None
    scroll_at: tuple[int, int] | None = None


class InstantRunner:
    def __init__(
        self,
        settings: Settings,
        actions: Actions | None = None,
        safety: SafetyGuard | None = None,
        target: WindowTarget | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.actions = actions if actions is not None else Actions(settings)
        self.safety = safety if safety is not None else SafetyGuard(settings)
        self.target = target if target is not None else WindowTarget()
        self._clock = clock
        # The command "again" would run once more, and when it ran.
        self._last: tuple[InstantCommand, float] | None = None
        # The latest request answered here and not by the model, whether or
        # not it may be repeated. The model never saw it.
        self._handled: str | None = None

    # ------------------------------ matching ------------------------------ #

    def match(self, prompt: str) -> InstantCommand | None:
        """The instant command ``prompt`` asks for, with "again" resolved, or None."""
        command = self._parse(prompt)
        if command is None or not command.is_follow_up:
            return command
        return self._repeat_of(command)

    def _parse(self, prompt: str) -> InstantCommand | None:
        options = ParseOptions(
            scroll_notches=self.settings.instant.scroll_notches,
            apps=self.settings.apps,
        )
        return parse(prompt, options)

    def _repeat_of(self, follow_up: InstantCommand) -> InstantCommand | None:
        previous = self._previous()
        if previous is None:
            return None
        return smaller(previous) if follow_up.intent == "repeat_small" else previous

    def _previous(self) -> InstantCommand | None:
        if self._last is None:
            return None
        command, at = self._last
        window = float(self.settings.instant.repeat_window_seconds)
        if not command.repeatable or self._clock() - at > window:
            return None
        return command

    def forget(self) -> None:
        """Drop what "again" would refer to here.

        Called when a new conversation starts and whenever a request goes on
        to the model: after that, "again" means the model's work, not an
        instant command from before it.
        """
        self._last = None
        self._handled = None

    # ------------------------------ running ------------------------------- #

    def try_run(self, prompt: str) -> InstantOutcome | None:
        """Run ``prompt`` if it is an instant command; None when it is not one.

        Also None where Lucid cannot see windows at all: a command that needs
        one is then left to the model, which works from a screenshot.
        """
        command = self._parse(prompt)
        if command is None:
            return None
        repeat = command.is_follow_up
        if repeat:
            again = self._repeat_of(command)
            if again is None:
                return self._nothing_to_repeat(command)
            command = again
        if command.needs_target and not self.target.available():
            return None
        return self.run(command, repeat=repeat)

    def _nothing_to_repeat(self, follow_up: InstantCommand) -> InstantOutcome | None:
        """ "again" when there is no instant command it may run once more.

        If the model did the last piece of work, "again" is about that work
        and is the model's to answer (None). If an instant command came last,
        the model never saw it: handed "again", it would repeat whatever it
        did before that. So the request stops here and says why.
        """
        if self._handled is None:
            return None
        outcome = InstantOutcome(command=follow_up, ok=False)
        outcome.lines.append(f"\n[instant] {follow_up.label}\n")
        _refuse(
            outcome,
            f"nothing to repeat (the last command was {self._handled!r}); say the command in full",
        )
        return outcome

    def run(
        self,
        command: InstantCommand,
        window: WindowInfo | None = None,
        *,
        repeat: bool = False,
    ) -> InstantOutcome:
        """Carry ``command`` out.

        ``window`` is the window it is meant for; without one it goes to the
        window the user was in. ``repeat`` says the request was "again": the
        model never saw the command being repeated, so a repeat that cannot
        be carried out is refused, never handed over.
        """
        started = time.perf_counter()
        dry = bool(self.settings.executor.dry_run)
        outcome = InstantOutcome(command=command, ok=True, dry_run=dry)
        outcome.lines.append(f"\n[instant] {command.label}\n")

        if command.intent == "focus_window":
            self._switch_window(command, outcome)
        else:
            landing = self._hand_over(command, outcome, window)
            if outcome.ok:
                self._run_actions(command, outcome, landing, to_model=not repeat)

        outcome.elapsed_ms = (time.perf_counter() - started) * 1000.0
        if outcome.fall_through:
            # Left to the model: from here on "again" is about its work.
            self.forget()
        else:
            # Answered here, done or refused: the model will not hear of it.
            # "again" is about this request from now on, and may run it once
            # more only if it really ran. A refusal or a preview leaves
            # nothing to repeat, not even the command from before it.
            self._handled = command.label
            self._last = (command, self._clock()) if outcome.ok and not dry else None
        if outcome.ok:
            outcome.lines.append(_done_line(outcome))
        return outcome

    def _run_actions(
        self,
        command: InstantCommand,
        outcome: InstantOutcome,
        landing: _Landing,
        to_model: bool = True,
    ) -> None:
        for index, (name, params) in enumerate(command.actions, start=1):
            params = dict(params)
            if name == "scroll" and landing.scroll_at is not None:
                params["coordinate"] = [landing.scroll_at[0], landing.scroll_at[1]]
            action = ActionBlock(id=f"instant-{index}", action=name, params=params)

            verdict = self._safety(action, outcome)
            if verdict == _STOPPED:
                return
            if verdict == _APPROVED and not self._back_on_target(landing, outcome):
                return

            if name == "click_element":
                spot = self._locate(str(params.get("element_name", "")), landing, outcome, index)
                if spot is None:
                    return
                # An ordinary click at the place found. The log keeps the name.
                action = ActionBlock(
                    id=action.id, action="left_click", params={"coordinate": [spot[0], spot[1]]}
                )

            halo = self._halo_point(action.action, action.params, outcome.dry_run)
            result = self.actions.run(action)
            outcome.results.append(result)
            if halo is not None and self.settings.overlay.cursor_halo:
                outcome.lines.append(f"\n[halo] {action.action}|{halo[0]},{halo[1]}\n")
            outcome.lines.append(f"\n[action-log] {_log_line(name, params, result)}\n")

            if failed(result):
                first_line = (result.strip().splitlines() or [""])[0]
                _nothing_done(outcome, first_line, index, to_model=to_model)
                return

    def _safety(self, action: ActionBlock, outcome: InstantOutcome) -> str:
        """Put one action to the safety guard, asking the user when it says so."""
        decision = self.safety.evaluate(action)
        if not decision.requires_confirm:
            return _CLEAR
        if outcome.dry_run:
            outcome.lines.append(
                f"\n{DRY_RUN_PREFIX} would ask for confirmation: {decision.reason}\n"
            )
            return _CLEAR
        answer = self.safety.ask_user(action, decision.reason)
        if not answer:
            why = "denied" if answer is False else "no confirmation dialog here"
            outcome.ok = False
            outcome.lines.append(f"\n[error] instant command not run ({why}): {decision.reason}\n")
            return _STOPPED
        outcome.lines.append(f"\n[approved by user] {decision.reason}\n")
        return _APPROVED

    def _halo_point(self, name: str, params: dict[str, Any], dry: bool) -> tuple[int, int] | None:
        if name not in _POINTER_ACTIONS or dry:
            return None
        coordinate = params.get("coordinate")
        if coordinate:
            return (int(coordinate[0]), int(coordinate[1]))
        return self.target.pointer()

    # --------------------------- window hand-over -------------------------- #

    def _hand_over(
        self, command: InstantCommand, outcome: InstantOutcome, window: WindowInfo | None
    ) -> _Landing:
        """Make sure the command lands in the user's window, not in Lucid's.

        Sets ``outcome.ok`` to False when the command must not run.
        """
        if not command.needs_target:
            return _Landing()
        if not self.target.available():
            _refuse(outcome, "Lucid cannot see which window has the keyboard focus on this system")
            return _Landing()

        foreground = self.target.foreground()
        if foreground is None:
            # Between two activations Windows reports no foreground window.
            # Keys sent now could land anywhere, Lucid's own window included.
            _refuse(outcome, "could not tell which window has the keyboard focus")
            return _Landing()

        chosen = window
        if chosen is None:
            chosen = self.target.previous() if self.target.is_ours(foreground) else foreground
        if chosen is None:
            _refuse(outcome, "no other window is open to send it to")
            return _Landing()

        only_preview = False
        if chosen.hwnd != foreground.hwnd:
            if outcome.dry_run:
                only_preview = True
                outcome.lines.append(
                    f"\n{DRY_RUN_PREFIX} would switch to: {_short(chosen.title)}\n"
                )
            elif not self.target.focus(chosen.hwnd):
                _refuse(outcome, f"could not switch to {_short(chosen.title)!r}")
                return _Landing()

        if not command.at_pointer:
            return _Landing(window=chosen)
        # A window asked for by name is the only place the command may act.
        # In a preview that window was not brought forward, so what lies
        # under the pointer now says nothing about what will.
        only_there = window is not None and not only_preview
        return self._at_pointer(command, outcome, chosen, only_there=only_there)

    def _at_pointer(
        self,
        command: InstantCommand,
        outcome: InstantOutcome,
        chosen: WindowInfo,
        *,
        only_there: bool,
    ) -> _Landing:
        """Clicks and the wheel act where the pointer is; make sure that is the right place.

        Never on Lucid's own window, and, when the caller named a window
        (``only_there``), in no window but that one.
        """
        point = self.target.pointer()
        under = self.target.window_at(point) if point is not None else None
        on_lucid = under is not None and self.target.is_ours(under)
        elsewhere = under is not None and only_there and under.hwnd != chosen.hwnd
        if under is not None and not on_lucid and not elsewhere:
            return _Landing(window=chosen)

        if any(name in _POINTER_ACTIONS for name, _params in command.actions):
            # A click cannot be moved somewhere else: it would press whatever
            # happens to be there.
            if under is None:
                _refuse(outcome, "could not tell which window is under the pointer")
            elif on_lucid:
                _refuse(
                    outcome, "the pointer is over Lucid's own window; move it to the target first"
                )
            else:
                _refuse(
                    outcome,
                    f"the pointer is not over {_short(chosen.title)!r}; move it there first",
                )
            return _Landing()

        # The wheel can: turn it over the middle of the target window, as
        # long as that window is what lies there.
        center = self.target.center(chosen.hwnd)
        if center is None:
            _refuse(outcome, "could not find a place in the target window to scroll at")
            return _Landing()
        if not outcome.dry_run:
            # In a preview the window was not brought forward; see _locate.
            there = self.target.window_at(center)
            if there is None or there.hwnd != chosen.hwnd:
                _refuse(outcome, "another window covers the middle of the target window")
                return _Landing()
        return _Landing(window=chosen, scroll_at=center)

    def _back_on_target(self, landing: _Landing, outcome: InstantOutcome) -> bool:
        """The confirmation dialog took the focus: give it back before anything is sent."""
        if landing.window is None:
            return True
        current = self.target.foreground()
        if current is not None and current.hwnd == landing.window.hwnd:
            return True
        if self.target.focus(landing.window.hwnd):
            return True
        _refuse(outcome, "the keyboard focus moved while the confirmation was open")
        return False

    def _switch_window(self, command: InstantCommand, outcome: InstantOutcome) -> None:
        """``switch to <name>``: pick the window from the real list and bring it forward."""
        name = str(command.actions[0][1].get("window_title", ""))
        params = {"window_title": name}
        action = ActionBlock(id="instant-1", action="focus_window", params=params)
        if self._safety(action, outcome) == _STOPPED:
            return

        found = self.target.find(name)
        if found is None:
            _nothing_done(outcome, f"no window matching {name!r}", 1)
            return
        title = _short(found.title)
        if outcome.dry_run:
            result = f"{DRY_RUN_PREFIX} would switch to: {title}"
        elif self.target.focus(found.hwnd):
            result = f"focused: {title}"
        else:
            _refuse(outcome, f"could not switch to {title!r}")
            return
        outcome.results.append(result)
        outcome.lines.append(f"\n[action-log] {_log_line('focus_window', params, result)}\n")

    def _locate(
        self, name: str, landing: _Landing, outcome: InstantOutcome, index: int
    ) -> tuple[int, int] | None:
        """Where to click for ``click "<name>"``: inside the target window, and in plain view."""
        window = landing.window
        spot = self.target.element_center(window.hwnd, name) if window is not None else None
        if window is None or spot is None:
            # Not there, or there more than once: either way a guess would be
            # a click on something the user did not name.
            _nothing_done(outcome, f"no single control named {name!r} in the target window", index)
            return None
        if outcome.dry_run:
            # The window has not been brought forward, so what covers it now says nothing.
            return spot
        under = self.target.window_at(spot)
        if under is None or under.hwnd != window.hwnd:
            _refuse(outcome, f"{name!r} is covered by another window")
            return None
        return spot


def _refuse(outcome: InstantOutcome, reason: str) -> None:
    outcome.ok = False
    outcome.lines.append(f"\n[error] instant command not run: {reason}\n")


def _nothing_done(outcome: InstantOutcome, reason: str, index: int, to_model: bool = True) -> None:
    """An action could not be carried out.

    Only the first action failing means nothing was sent at all, and only
    then may the request go on to the model. ``to_model`` is False for a
    request the model could make nothing of ("again").
    """
    outcome.ok = False
    outcome.fall_through = index == 1 and to_model
    if outcome.fall_through:
        outcome.lines.append(f"\n[instant] could not do that directly: {reason}\n")
    elif index == 1:
        _refuse(outcome, reason)
    else:
        outcome.lines.append(f"\n[error] instant command stopped: {reason}\n")


def failed(result: str) -> bool:
    """True when the executor reports that the action did nothing."""
    return (result or "").strip().lower().startswith(_FAILURE_PREFIXES)


def _short(title: str) -> str:
    title = " ".join(title.split())
    return title if len(title) <= _TITLE_CHARS else title[: _TITLE_CHARS - 1] + "…"


def _done_line(outcome: InstantOutcome) -> str:
    if outcome.dry_run:
        return "\n[done] dry run: nothing was sent to the desktop\n"
    return f"\n[done] instant command, {outcome.elapsed_ms:.0f} ms, no model call\n"


def _log_line(name: str, params: dict[str, Any], result: str) -> str:
    """One line for the overlay's action log; typed text is masked."""
    shown = redact_params(name, params)
    bits = [name]
    if shown.get("keys"):
        bits.append("+".join(str(key) for key in shown["keys"]))
    for key in ("element_name", "window_title", "app", "text"):
        if shown.get(key):
            bits.append(f"{key}={shown[key]!r}")
            break
    if name == "scroll":
        bits.append(f"{shown.get('scroll_direction')} x{shown.get('scroll_amount')}")
    first_line = ((result or "").strip().splitlines() or [""])[0][:80]
    return f"{' '.join(bits)}  →  {first_line}" if first_line else " ".join(bits)
