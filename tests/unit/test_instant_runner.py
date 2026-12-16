"""Running instant commands: where they land, when they are refused, what repeats.

Nothing here reaches the desktop: the executor, the safety guard and the
window list are the stand-ins from ``instant_fakes``.
"""

from __future__ import annotations

from lucid.desktop.target import WindowInfo
from lucid.executor.actions import Actions
from lucid.instant.runner import InstantRunner, failed

from .instant_fakes import (
    EDITOR_WINDOW,
    LUCID_WINDOW,
    FakeClock,
    FakeSafety,
    FakeTarget,
    RecordingActions,
)

TERMINAL_WINDOW = WindowInfo(hwnd=3, title="Terminal", pid=300)
BROWSER_WINDOW = WindowInfo(hwnd=4, title="Docs - Google Chrome", pid=400)


def _runner(settings, *, target=None, actions=None, safety=None, clock=None) -> InstantRunner:
    return InstantRunner(
        settings,
        actions=actions if actions is not None else RecordingActions(),
        safety=safety if safety is not None else FakeSafety(),
        target=target if target is not None else FakeTarget(),
        clock=clock if clock is not None else FakeClock(),
    )


def _sent(runner: InstantRunner) -> list[tuple[str, dict]]:
    return [(call.action, call.params) for call in runner.actions.calls]


def _text(outcome) -> str:
    return "".join(outcome.lines)


# ------------------------------ window hand-over ------------------------------ #


def test_keys_go_to_the_window_in_use(tmp_settings) -> None:
    runner = _runner(tmp_settings, target=FakeTarget(foreground=EDITOR_WINDOW))
    outcome = runner.try_run("new tab")

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [("key", {"keys": ["ctrl", "t"]})]
    assert runner.target.focused == []
    text = _text(outcome)
    assert "[instant] new tab (ctrl+t)" in text
    assert "[action-log] key ctrl+t" in text
    assert "[done] instant command" in text and "no model call" in text


def test_focus_goes_back_to_the_previous_window_when_lucid_has_it(tmp_settings) -> None:
    runner = _runner(tmp_settings, target=FakeTarget(foreground=LUCID_WINDOW))
    outcome = runner.try_run("close tab")

    assert outcome is not None and outcome.ok
    assert runner.target.focused == [EDITOR_WINDOW.hwnd]
    assert _sent(runner) == [("key", {"keys": ["ctrl", "w"]})]


def test_nothing_is_sent_when_the_focus_cannot_be_handed_over(tmp_settings) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW, focus_works=False)
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("close tab")

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert "[error] instant command not run: could not switch to" in _text(outcome)
    assert "[done]" not in _text(outcome)


def test_nothing_is_sent_when_lucid_is_the_only_window(tmp_settings) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW, windows=(LUCID_WINDOW,))
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("paste")

    assert outcome is not None and not outcome.ok
    assert _sent(runner) == []
    assert "no other window is open" in _text(outcome)


def test_nothing_is_sent_when_the_foreground_window_is_unknown(tmp_settings) -> None:
    runner = _runner(tmp_settings, target=FakeTarget(foreground=None))
    outcome = runner.try_run("paste")

    assert outcome is not None and not outcome.ok
    assert _sent(runner) == []
    assert "could not tell which window has the keyboard focus" in _text(outcome)


def test_where_windows_cannot_be_seen_the_request_is_left_to_the_model(tmp_settings) -> None:
    target = FakeTarget(foreground=None, available=False)
    runner = _runner(tmp_settings, target=target)

    assert runner.try_run("paste") is None
    assert _sent(runner) == []


def test_where_windows_cannot_be_seen_a_direct_run_sends_nothing(tmp_settings) -> None:
    target = FakeTarget(foreground=None, available=False)
    runner = _runner(tmp_settings, target=target)
    command = runner.match("paste")
    assert command is not None
    outcome = runner.run(command)

    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert "cannot see which window has the keyboard focus" in _text(outcome)


def test_commands_that_need_no_window_skip_the_checks(tmp_settings) -> None:
    target = FakeTarget(foreground=None, windows=(), available=False)
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("open notepad")

    assert outcome is not None and outcome.ok
    assert target.focused == []
    assert _sent(runner) == [("open_app", {"app": "notepad"})]


def test_the_window_lucid_was_started_from_is_an_ordinary_target(tmp_settings) -> None:
    # A terminal or editor that launched the overlay is not Lucid's window:
    # the user may be working in it, and the keys belong there.
    target = FakeTarget(
        foreground=TERMINAL_WINDOW, windows=(TERMINAL_WINDOW, LUCID_WINDOW, EDITOR_WINDOW)
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("paste")

    assert outcome is not None and outcome.ok
    assert target.focused == []
    assert _sent(runner) == [("key", {"keys": ["ctrl", "v"]})]


def test_the_terminal_of_a_command_line_run_is_passed_over(tmp_settings) -> None:
    target = FakeTarget(
        foreground=TERMINAL_WINDOW,
        windows=(TERMINAL_WINDOW, EDITOR_WINDOW),
        terminal=(TERMINAL_WINDOW.hwnd,),
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("paste")

    assert outcome is not None and outcome.ok
    assert target.focused == [EDITOR_WINDOW.hwnd]
    assert _sent(runner) == [("key", {"keys": ["ctrl", "v"]})]


def test_a_named_window_is_used_instead_of_the_one_in_front(tmp_settings) -> None:
    target = FakeTarget(
        foreground=EDITOR_WINDOW, windows=(EDITOR_WINDOW, BROWSER_WINDOW, LUCID_WINDOW)
    )
    runner = _runner(tmp_settings, target=target)
    command = runner.match("new tab")
    assert command is not None
    outcome = runner.run(command, window=BROWSER_WINDOW)

    assert outcome.ok
    assert target.focused == [BROWSER_WINDOW.hwnd]
    assert _sent(runner) == [("key", {"keys": ["ctrl", "t"]})]


def _named(target: FakeTarget, tmp_settings, text: str, window: WindowInfo = BROWSER_WINDOW):
    """Run ``text`` for a window asked for by name, as ``lucid do --window`` does."""
    runner = _runner(tmp_settings, target=target)
    command = runner.match(text)
    assert command is not None
    return runner, runner.run(command, window=window)


def test_a_click_for_a_named_window_needs_the_pointer_over_it(tmp_settings) -> None:
    windows = (EDITOR_WINDOW, BROWSER_WINDOW, LUCID_WINDOW)
    # The pointer rests on the editor; the click was asked for the browser.
    target = FakeTarget(foreground=EDITOR_WINDOW, windows=windows, under=EDITOR_WINDOW)
    runner, outcome = _named(target, tmp_settings, "click")

    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert "the pointer is not over 'Docs - Google Chrome'; move it there first" in _text(outcome)

    target = FakeTarget(foreground=EDITOR_WINDOW, windows=windows, under=BROWSER_WINDOW)
    runner, outcome = _named(target, tmp_settings, "click")

    assert outcome.ok
    assert _sent(runner) == [("left_click", {})]


def test_a_scroll_for_a_named_window_is_moved_onto_it(tmp_settings) -> None:
    target = FakeTarget(
        foreground=EDITOR_WINDOW,
        windows=(EDITOR_WINDOW, BROWSER_WINDOW, LUCID_WINDOW),
        under=EDITOR_WINDOW,
        centers={BROWSER_WINDOW.hwnd: (900, 500)},
        under_at={(900, 500): BROWSER_WINDOW},
    )
    runner, outcome = _named(target, tmp_settings, "scroll down 2")

    assert outcome.ok
    assert target.focused == [BROWSER_WINDOW.hwnd]
    assert _sent(runner) == [
        ("scroll", {"scroll_direction": "down", "scroll_amount": 2, "coordinate": [900, 500]})
    ]


def test_a_preview_for_a_named_window_does_not_judge_by_the_pointer(tmp_settings) -> None:
    # The window was not brought forward, so what covers it now says nothing.
    tmp_settings.executor.dry_run = True
    target = FakeTarget(
        foreground=EDITOR_WINDOW,
        windows=(EDITOR_WINDOW, BROWSER_WINDOW, LUCID_WINDOW),
        under=EDITOR_WINDOW,
    )
    runner, outcome = _named(target, tmp_settings, "click")

    assert outcome.ok and outcome.dry_run
    assert target.focused == []
    assert "[dry-run] would switch to: Docs - Google Chrome" in _text(outcome)


# --------------------------------- the pointer -------------------------------- #


def test_a_click_is_refused_while_the_pointer_is_over_lucid(tmp_settings) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW, under=LUCID_WINDOW)
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("click")

    assert outcome is not None and not outcome.ok
    assert _sent(runner) == []
    assert "the pointer is over Lucid's own window" in _text(outcome)


def test_a_click_is_refused_when_what_is_under_the_pointer_is_unknown(tmp_settings) -> None:
    for target in (FakeTarget(under=None), FakeTarget(pointer=None)):
        runner = _runner(tmp_settings, target=target)
        outcome = runner.try_run("click")

        assert outcome is not None and not outcome.ok
        assert _sent(runner) == []
        assert "could not tell which window is under the pointer" in _text(outcome)


def test_a_scroll_goes_to_the_target_window_when_the_pointer_is_unknown(tmp_settings) -> None:
    target = FakeTarget(
        under=None,
        centers={EDITOR_WINDOW.hwnd: (640, 400)},
        under_at={(640, 400): EDITOR_WINDOW},
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("scroll down 2")

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [
        ("scroll", {"scroll_direction": "down", "scroll_amount": 2, "coordinate": [640, 400]})
    ]


def test_a_click_elsewhere_is_sent_and_shown(tmp_settings) -> None:
    target = FakeTarget(foreground=EDITOR_WINDOW, under=EDITOR_WINDOW, pointer=(640, 360))
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("double click")

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [("double_click", {})]
    assert "[halo] double_click|640,360" in _text(outcome)


def test_a_scroll_is_moved_off_lucid_onto_the_target_window(tmp_settings) -> None:
    target = FakeTarget(
        foreground=LUCID_WINDOW,
        under=LUCID_WINDOW,
        centers={EDITOR_WINDOW.hwnd: (640, 400)},
        under_at={(640, 400): EDITOR_WINDOW},
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("scroll down 4")

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [
        ("scroll", {"scroll_direction": "down", "scroll_amount": 4, "coordinate": [640, 400]})
    ]


def test_a_moved_scroll_is_refused_when_the_middle_of_the_window_is_covered(tmp_settings) -> None:
    # A video pinned on top sits over the middle of the editor, or nothing can be told.
    for over_the_middle in (BROWSER_WINDOW, LUCID_WINDOW, None):
        target = FakeTarget(
            foreground=LUCID_WINDOW,
            under=LUCID_WINDOW,
            centers={EDITOR_WINDOW.hwnd: (640, 400)},
            under_at={(640, 400): over_the_middle},
        )
        runner = _runner(tmp_settings, target=target)
        outcome = runner.try_run("scroll down")

        assert outcome is not None
        assert (outcome.ok, outcome.fall_through) == (False, False)
        assert _sent(runner) == []
        assert "another window covers the middle of the target window" in _text(outcome)


def test_a_scroll_stays_at_the_pointer_when_it_is_not_over_lucid(tmp_settings) -> None:
    target = FakeTarget(foreground=LUCID_WINDOW, under=EDITOR_WINDOW)
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("scroll up")

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [("scroll", {"scroll_direction": "up", "scroll_amount": 3})]


def test_a_scroll_is_refused_when_there_is_nowhere_to_move_it(tmp_settings) -> None:
    target = FakeTarget(foreground=EDITOR_WINDOW, under=LUCID_WINDOW, centers={})
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("scroll down")

    assert outcome is not None and not outcome.ok
    assert _sent(runner) == []


def test_the_default_scroll_amount_is_a_setting(tmp_settings) -> None:
    tmp_settings.instant.scroll_notches = 6
    runner = _runner(tmp_settings)
    runner.try_run("scroll down")

    assert _sent(runner)[0][1]["scroll_amount"] == 6


# ---------------------------------- safety ------------------------------------ #


def test_a_denied_confirmation_stops_the_command(tmp_settings) -> None:
    safety = FakeSafety(confirm_reason="typing into password field", answer=False)
    runner = _runner(tmp_settings, safety=safety)
    outcome = runner.try_run('type "abc"')

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert safety.asked == ["typing into password field"]
    assert "[error] instant command not run (denied)" in _text(outcome)


def test_without_a_dialog_the_answer_is_no(tmp_settings) -> None:
    safety = FakeSafety(confirm_reason="destructive key combo", answer=None)
    runner = _runner(tmp_settings, safety=safety)
    outcome = runner.try_run("press ctrl+shift+delete")

    assert outcome is not None and not outcome.ok
    assert _sent(runner) == []
    assert "no confirmation dialog here" in _text(outcome)


def test_an_approved_confirmation_lets_the_command_run(tmp_settings) -> None:
    safety = FakeSafety(confirm_reason="typing into password field", answer=True)
    runner = _runner(tmp_settings, safety=safety)
    outcome = runner.try_run('type "abc"')

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [("type", {"text": "abc"})]
    assert "[approved by user] typing into password field" in _text(outcome)


def test_the_focus_is_given_back_after_a_confirmation(tmp_settings) -> None:
    # The confirm dialog is Lucid's own window: once it closes, the keys
    # would otherwise go wherever the focus was left.
    target = FakeTarget(foreground=EDITOR_WINDOW)
    safety = FakeSafety(
        confirm_reason="typing into password field",
        answer=True,
        on_ask=lambda: target.set_foreground(LUCID_WINDOW),
    )
    runner = _runner(tmp_settings, target=target, safety=safety)
    outcome = runner.try_run('type "abc"')

    assert outcome is not None and outcome.ok
    assert target.focused == [EDITOR_WINDOW.hwnd]
    assert _sent(runner) == [("type", {"text": "abc"})]


def test_nothing_is_sent_when_the_focus_is_lost_during_a_confirmation(tmp_settings) -> None:
    target = FakeTarget(foreground=EDITOR_WINDOW, focus_works=False)
    safety = FakeSafety(
        confirm_reason="typing into password field",
        answer=True,
        on_ask=lambda: target.set_foreground(LUCID_WINDOW),
    )
    runner = _runner(tmp_settings, target=target, safety=safety)
    outcome = runner.try_run('type "abc"')

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert "the keyboard focus moved while the confirmation was open" in _text(outcome)


def test_the_real_guard_asks_before_a_destructive_key_combination(
    tmp_settings, monkeypatch
) -> None:
    # With no confirm dialog to ask, the real guard's answer is "no".
    from lucid.executor.safety import SafetyGuard

    monkeypatch.setattr("lucid.ui.confirm_modal.get_broker", lambda: None)
    actions = RecordingActions()
    runner = InstantRunner(
        tmp_settings,
        actions=actions,
        safety=SafetyGuard(tmp_settings),
        target=FakeTarget(),
    )
    outcome = runner.try_run("press ctrl+shift+delete")

    assert outcome is not None and not outcome.ok
    assert actions.calls == []


# ------------------------------ failures and logs ------------------------------ #


def test_a_first_action_that_did_nothing_hands_the_request_on(tmp_settings) -> None:
    actions = RecordingActions(results=["error: could not find notepad on this computer"])
    runner = _runner(tmp_settings, actions=actions)
    outcome = runner.try_run("open notepad")

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, True)
    assert "[instant] could not do that directly: error: could not find notepad" in _text(outcome)
    assert "[done]" not in _text(outcome)
    assert "[error]" not in _text(outcome)


# ------------------------------ windows by name -------------------------------- #


def test_switch_to_brings_the_named_window_forward(tmp_settings) -> None:
    target = FakeTarget(
        foreground=LUCID_WINDOW, windows=(LUCID_WINDOW, EDITOR_WINDOW, BROWSER_WINDOW)
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("switch to chrome")

    assert outcome is not None and outcome.ok
    assert target.focused == [BROWSER_WINDOW.hwnd]
    # The runner picks the window itself; nothing is left for the executor to guess.
    assert _sent(runner) == []
    text = _text(outcome)
    assert "[action-log] focus_window window_title='chrome'" in text
    assert "focused: Docs - Google Chrome" in text


def test_switch_to_a_window_that_is_not_open_hands_the_request_on(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    outcome = runner.try_run("switch to zzz")

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, True)
    assert runner.target.focused == []
    assert _sent(runner) == []
    assert "[instant] could not do that directly: no window matching 'zzz'" in _text(outcome)
    assert "[done]" not in _text(outcome)
    assert "[error]" not in _text(outcome)


def test_switch_to_never_picks_one_of_lucids_own_windows(tmp_settings) -> None:
    runner = _runner(tmp_settings, target=FakeTarget(foreground=EDITOR_WINDOW))
    outcome = runner.try_run("switch to lucid")

    assert outcome is not None and outcome.fall_through
    assert runner.target.focused == []


def test_switch_to_says_so_when_the_window_would_not_come_forward(tmp_settings) -> None:
    target = FakeTarget(
        foreground=LUCID_WINDOW,
        windows=(LUCID_WINDOW, EDITOR_WINDOW, BROWSER_WINDOW),
        focus_works=False,
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run("chrome'a geç")

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert "[error] instant command not run: could not switch to" in _text(outcome)


# ------------------------------ clicking by name ------------------------------- #


def test_click_by_name_looks_only_inside_the_target_window(tmp_settings) -> None:
    target = FakeTarget(
        foreground=LUCID_WINDOW,
        elements={(EDITOR_WINDOW.hwnd, "Save"): (700, 420), (LUCID_WINDOW.hwnd, "Save"): (10, 10)},
        under_at={(700, 420): EDITOR_WINDOW},
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run('click "Save"')

    assert outcome is not None and outcome.ok
    assert target.focused == [EDITOR_WINDOW.hwnd]
    assert target.looked_up == [(EDITOR_WINDOW.hwnd, "Save")]
    assert _sent(runner) == [("left_click", {"coordinate": [700, 420]})]
    text = _text(outcome)
    assert "[halo] left_click|700,420" in text
    assert "[action-log] click_element element_name='Save'" in text


def test_click_by_name_does_not_reach_lucids_own_buttons(tmp_settings) -> None:
    # "Stop" exists, but only on Lucid's overlay.
    target = FakeTarget(elements={(LUCID_WINDOW.hwnd, "Stop"): (10, 10)})
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run('click "Stop"')

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, True)
    assert _sent(runner) == []
    assert "no single control named 'Stop' in the target window" in _text(outcome)


def test_click_by_name_is_refused_when_another_window_covers_the_spot(tmp_settings) -> None:
    target = FakeTarget(
        elements={(EDITOR_WINDOW.hwnd, "Save"): (700, 420)},
        under_at={(700, 420): BROWSER_WINDOW},
    )
    runner = _runner(tmp_settings, target=target)
    outcome = runner.try_run('click "Save"')

    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    assert _sent(runner) == []
    assert "'Save' is covered by another window" in _text(outcome)


def test_what_counts_as_a_failure() -> None:
    for result in (
        "error: no keys",
        "Error: boom",
        "unsupported action: nope",
        "no window matching 'x'",
        "no element matching 'x'",
        "focus failed: denied",
        "[timeout] action took too long",
    ):
        assert failed(result) is True, result
    for result in ("key ctrl+t", "scrolled down x3", "focused: Editor", "opened notepad", ""):
        assert failed(result) is False, result


def test_typed_text_never_appears_in_what_is_shown(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    outcome = runner.try_run('type "hunter2 is the code word"')

    assert outcome is not None and outcome.ok
    assert _sent(runner) == [("type", {"text": "hunter2 is the code word"})]
    assert "hunter2" not in _text(outcome)
    assert "[redacted: 24 chars]" in _text(outcome)


def test_no_halo_when_it_is_switched_off(tmp_settings) -> None:
    tmp_settings.overlay.cursor_halo = False
    runner = _runner(tmp_settings)
    outcome = runner.try_run("click")

    assert outcome is not None and outcome.ok
    assert "[halo]" not in _text(outcome)


def test_text_that_is_not_a_command_is_left_alone(tmp_settings) -> None:
    runner = _runner(tmp_settings)

    assert runner.try_run("summarise this page for me") is None
    assert _sent(runner) == []


# ---------------------------------- follow-ups --------------------------------- #


def test_again_repeats_the_last_command(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("scroll down 4")
    outcome = runner.try_run("again")

    assert outcome is not None and outcome.ok
    assert [params["scroll_amount"] for _name, params in _sent(runner)] == [4, 4]


def test_a_little_more_repeats_it_gently(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("aşağı kaydır")
    runner.try_run("biraz daha")
    runner.try_run("tekrar")

    # The gentle scroll is now the last command, so "again" repeats that one.
    assert [params["scroll_amount"] for _name, params in _sent(runner)] == [3, 1, 1]


def _refused_as_nothing_to_repeat(outcome) -> bool:
    """ "again" was answered here, with nothing sent and nothing left for the model."""
    return (
        outcome is not None
        and (outcome.ok, outcome.fall_through) == (False, False)
        and "[error] instant command not run: nothing to repeat" in _text(outcome)
        and "[done]" not in _text(outcome)
    )


def test_again_with_nothing_before_it_is_not_a_command(tmp_settings) -> None:
    # Nothing was handled here, so "again" is about the model's work.
    runner = _runner(tmp_settings)

    assert runner.try_run("again") is None
    assert runner.try_run("biraz daha") is None
    assert _sent(runner) == []


def test_again_expires(tmp_settings) -> None:
    clock = FakeClock()
    tmp_settings.instant.repeat_window_seconds = 15
    runner = _runner(tmp_settings, clock=clock)
    runner.try_run("scroll down")
    clock.now += 14
    assert runner.try_run("again").ok
    clock.now += 16

    assert _refused_as_nothing_to_repeat(runner.try_run("again"))
    assert len(_sent(runner)) == 2


def test_only_repeatable_commands_repeat(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("close tab")
    outcome = runner.try_run("again")

    # Not None: the model never saw "close tab", so "again" must not reach it.
    assert _refused_as_nothing_to_repeat(outcome)
    assert "the last command was 'close tab (ctrl+w)'" in _text(outcome)
    assert _sent(runner) == [("key", {"keys": ["ctrl", "w"]})]


def test_one_key_may_be_pressed_again_but_a_combination_may_not(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("press down")
    assert runner.try_run("again").ok
    runner.try_run("press alt+f4")

    # "again" after alt+f4 would close one more window each time.
    assert _refused_as_nothing_to_repeat(runner.try_run("tekrar"))
    assert [params["keys"] for _name, params in _sent(runner)] == [
        ["down"],
        ["down"],
        ["alt", "f4"],
    ]


def test_a_command_that_did_not_run_is_not_repeated(tmp_settings) -> None:
    target = FakeTarget(foreground=None)
    runner = _runner(tmp_settings, target=target)
    runner.try_run("scroll down")

    assert _refused_as_nothing_to_repeat(runner.try_run("again"))
    assert _sent(runner) == []


def test_again_after_a_refused_command_does_not_reach_back_to_an_older_one(tmp_settings) -> None:
    target = FakeTarget()
    safety = FakeSafety()
    runner = _runner(tmp_settings, target=target, safety=safety)

    runner.try_run("undo")
    target.set_foreground(None)  # the next command cannot tell where it belongs
    assert not runner.try_run("paste").ok
    outcome = runner.try_run("again")
    assert _refused_as_nothing_to_repeat(outcome)
    assert "the last command was 'paste (ctrl+v)'" in _text(outcome)

    target.set_foreground(EDITOR_WINDOW)
    runner.try_run("geri al")
    safety.confirm_reason, safety.answer = "destructive key combo", False
    assert not runner.try_run("press ctrl+shift+delete").ok
    assert _refused_as_nothing_to_repeat(runner.try_run("tekrar"))

    # Two undos were asked for by name; neither "again" added a third.
    assert [params["keys"] for _name, params in _sent(runner)] == [["ctrl", "z"], ["ctrl", "z"]]


def test_a_repeat_that_fails_is_refused_and_not_left_to_the_model(tmp_settings) -> None:
    actions = RecordingActions(results=["scrolled down x3", "error: PyAutoGUI fail-safe triggered"])
    runner = _runner(tmp_settings, actions=actions)
    runner.try_run("scroll down")
    outcome = runner.try_run("again")

    # Said for the first time, the same failure would go on to the model.
    # "again" cannot: the model never saw the scroll.
    assert outcome is not None
    assert (outcome.ok, outcome.fall_through) == (False, False)
    text = _text(outcome)
    assert "[error] instant command not run: error: PyAutoGUI fail-safe triggered" in text
    assert "could not do that directly" not in text
    assert _refused_as_nothing_to_repeat(runner.try_run("again"))


def test_a_refused_again_does_not_change_what_came_before(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("close tab")
    first = runner.try_run("again")
    second = runner.try_run("a little more")

    for outcome in (first, second):
        assert _refused_as_nothing_to_repeat(outcome)
        assert "the last command was 'close tab (ctrl+w)'" in _text(outcome)


def test_again_after_a_request_left_to_the_model_is_the_models(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("scroll down")
    left = runner.try_run('click "Nowhere"')
    assert left is not None and left.fall_through

    # Not the scroll from before it, and not a refusal either.
    assert runner.try_run("again") is None
    assert len(_sent(runner)) == 1


def test_forget_drops_the_last_command(tmp_settings) -> None:
    runner = _runner(tmp_settings)
    runner.try_run("scroll down")
    runner.forget()
    assert runner.try_run("again") is None

    runner.try_run("close tab")
    runner.forget()
    assert runner.try_run("again") is None


# ----------------------------------- dry run ----------------------------------- #


def test_dry_run_reports_and_sends_nothing(tmp_settings, desktop_spy) -> None:
    tmp_settings.executor.dry_run = True
    target = FakeTarget(foreground=LUCID_WINDOW)
    runner = InstantRunner(
        tmp_settings, actions=Actions(tmp_settings), safety=FakeSafety(), target=target
    )
    outcome = runner.try_run("close tab")

    assert outcome is not None and outcome.ok and outcome.dry_run
    assert desktop_spy == []
    assert target.focused == []
    text = _text(outcome)
    assert "[dry-run] would switch to: notes.txt - Editor" in text
    assert "[dry-run] would run key (keys=['ctrl', 'w'])" in text
    assert "[done] dry run: nothing was sent to the desktop" in text


def test_dry_run_mentions_a_confirmation_it_would_need(tmp_settings, desktop_spy) -> None:
    tmp_settings.executor.dry_run = True
    safety = FakeSafety(confirm_reason="destructive key combo", answer=False)
    runner = InstantRunner(
        tmp_settings, actions=Actions(tmp_settings), safety=safety, target=FakeTarget()
    )
    outcome = runner.try_run("press ctrl+shift+delete")

    assert outcome is not None and outcome.ok
    assert safety.asked == []
    assert desktop_spy == []
    assert "[dry-run] would ask for confirmation: destructive key combo" in _text(outcome)


def test_a_dry_run_is_not_something_again_repeats(tmp_settings, desktop_spy) -> None:
    tmp_settings.executor.dry_run = True
    runner = InstantRunner(
        tmp_settings, actions=Actions(tmp_settings), safety=FakeSafety(), target=FakeTarget()
    )
    runner.try_run("scroll down")

    assert _refused_as_nothing_to_repeat(runner.try_run("again"))
    assert desktop_spy == []
