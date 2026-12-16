"""Choosing the window an instant command is meant for (pure logic only)."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from lucid.desktop.target import (
    WindowInfo,
    family_from,
    find_element,
    find_window,
    is_candidate,
    pick_target,
)

OWN = frozenset({100, 101})


def _window(hwnd: int, **overrides) -> WindowInfo:
    fields = {"hwnd": hwnd, "title": f"window {hwnd}", "pid": 200 + hwnd}
    fields.update(overrides)
    return WindowInfo(**fields)


def test_an_ordinary_window_is_a_candidate() -> None:
    assert is_candidate(_window(1), OWN) is True


def test_what_a_person_cannot_be_working_in_is_skipped() -> None:
    assert is_candidate(_window(1, visible=False), OWN) is False
    assert is_candidate(_window(1, minimized=True), OWN) is False
    assert is_candidate(_window(1, tool=True), OWN) is False
    assert is_candidate(_window(1, cloaked=True), OWN) is False
    assert is_candidate(_window(1, title="   "), OWN) is False
    assert is_candidate(_window(1, pid=101), OWN) is False
    assert is_candidate(_window(1, class_name="Progman"), OWN) is False
    assert is_candidate(_window(1, class_name="Shell_TrayWnd"), OWN) is False
    assert is_candidate(_window(1, empty=True), OWN) is False


def test_a_window_named_by_its_handle_is_skipped_too() -> None:
    # The terminal of a command-line run belongs to another process.
    terminal = _window(7, title="Terminal")
    assert is_candidate(terminal, OWN) is True
    assert is_candidate(terminal, OWN, skip={7}) is False
    chosen = pick_target([terminal, _window(8, title="Editor")], OWN, skip={7})
    assert chosen is not None and chosen.hwnd == 8


def test_the_first_ordinary_window_below_lucid_wins() -> None:
    windows = [
        _window(1, pid=100, title="Lucid"),
        _window(2, title=""),
        _window(3, minimized=True),
        _window(4, title="Editor"),
        _window(5, title="Browser"),
    ]
    chosen = pick_target(windows, OWN)
    assert chosen is not None
    assert chosen.hwnd == 4


def test_an_always_on_top_window_is_only_a_last_resort() -> None:
    pinned = _window(2, title="Video pop-out", topmost=True)
    editor = _window(3, title="Editor")
    first = pick_target([pinned, editor], OWN)
    only = pick_target([pinned], OWN)
    assert first is not None and first.hwnd == 3
    assert only is not None and only.hwnd == 2


def test_no_candidate_means_no_target() -> None:
    assert pick_target([], OWN) is None
    assert pick_target([_window(1, pid=100), _window(2, visible=False)], OWN) is None


# Process tree used below: python (10) <- shell (20) <- terminal (30) <- explorer (40)
TREE = {
    10: (20, "python.exe"),
    20: (30, "powershell.exe"),
    30: (40, "WindowsTerminal.exe"),
    40: (4, "explorer.exe"),
    50: (40, "chrome.exe"),
}


def test_the_family_is_the_process_and_what_started_it() -> None:
    assert family_from(TREE, 10) == {10, 20, 30}


def test_the_walk_stops_before_the_windows_shell() -> None:
    # Explorer starts everything; counting it in would make every Explorer
    # window look like Lucid's own.
    assert 40 not in family_from(TREE, 10)
    assert family_from(TREE, 50) == {50}


def test_an_unknown_parent_ends_the_walk() -> None:
    assert family_from({10: (99, "python.exe")}, 10) == {10}
    assert family_from({}, 10) == {10}


def test_system_parents_are_not_followed() -> None:
    assert family_from({10: (4, "python.exe"), 4: (0, "System")}, 10) == {10}
    assert family_from({10: (0, "python.exe")}, 10) == {10}


def test_a_cycle_does_not_loop() -> None:
    assert family_from({10: (20, "a.exe"), 20: (10, "b.exe")}, 10) == {10, 20}


def test_a_reused_process_id_is_not_taken_for_a_parent() -> None:
    # 20 was started after its supposed child 10: the id was reused by a stranger.
    started = {10: 1000, 20: 5000, 30: 100}
    assert family_from(TREE, 10, created=started.get) == {10}


def test_parents_older_than_their_children_are_kept() -> None:
    started = {10: 3000, 20: 2000, 30: 1000}
    assert family_from(TREE, 10, created=started.get) == {10, 20, 30}


def test_a_parent_whose_start_time_cannot_be_read_is_left_out() -> None:
    started = {10: 3000, 20: 2000}
    assert family_from(TREE, 10, created=started.get) == {10, 20}


def test_the_real_window_target_is_inert_off_windows(monkeypatch) -> None:
    from lucid.desktop import target as target_mod

    monkeypatch.setattr(target_mod.sys, "platform", "linux")
    for target in (target_mod.WindowTarget(), target_mod.WindowTarget(from_terminal=True)):
        assert target.available() is False
        assert target.foreground() is None
        assert target.windows() == []
        assert target.previous() is None
        assert target.find("editor") is None
        assert target.pointer() is None
        assert target.window_at((1, 1)) is None
        assert target.center(1) is None
        assert target.element_center(1, "Save") is None
        assert target.focus(1) is False


# ------------------------------ whose window it is ----------------------------- #


def test_only_this_process_and_the_terminal_of_a_command_line_run_are_lucids(
    monkeypatch,
) -> None:
    from lucid.desktop import target as target_mod

    me = os.getpid()
    monkeypatch.setattr(target_mod.WindowTarget, "available", lambda self: True)
    monkeypatch.setattr(target_mod.WindowTarget, "foreground", lambda self: None)
    monkeypatch.setattr(target_mod, "_terminal_windows", lambda foreground: frozenset({77}))
    overlay = target_mod.WindowTarget()
    command_line = target_mod.WindowTarget(from_terminal=True)
    started_lucid = _window(77, pid=me + 1, title="Terminal")

    assert overlay.is_ours(_window(5, pid=me)) is True
    # The window Lucid was started from is the user's, unless the command
    # was typed into it.
    assert overlay.is_ours(started_lucid) is False
    assert command_line.is_ours(started_lucid) is True
    assert command_line.is_ours(_window(6, pid=me + 2)) is False


def test_the_terminal_is_known_by_its_console_and_by_who_started_lucid(monkeypatch) -> None:
    from lucid.desktop import target as target_mod

    monkeypatch.setattr(target_mod, "_console_root_window", lambda: 70)
    monkeypatch.setattr(target_mod, "_launcher_pids", lambda: {300, 301})
    editor_with_terminal = _window(80, pid=301)
    unrelated = _window(81, pid=999)

    assert target_mod._terminal_windows(None) == {70}
    assert target_mod._terminal_windows(editor_with_terminal) == {70, 80}
    assert target_mod._terminal_windows(unrelated) == {70}

    monkeypatch.setattr(target_mod, "_console_root_window", lambda: 0)
    assert target_mod._terminal_windows(unrelated) == frozenset()


# ------------------------------ a window by its name --------------------------- #


def _open_windows() -> list[WindowInfo]:
    return [
        _window(1, pid=100, title="Lucid"),
        _window(2, title="notes.txt - Editor"),
        _window(3, title="Docs - Google Chrome"),
        _window(4, title="GitHub - Mozilla Firefox", minimized=True),
        _window(5, title="Hesap Makinesi"),
        _window(6, title="Inbox - Google Chrome"),
    ]


def test_a_name_finds_the_window_whose_title_has_that_word() -> None:
    windows = _open_windows()
    found = find_window(windows, "editor", OWN)
    assert found is not None and found.hwnd == 2
    # Of two Chrome windows, the one used most recently (higher in Z-order).
    found = find_window(windows, "Chrome", OWN)
    assert found is not None and found.hwnd == 3
    found = find_window(windows, "google chrome", OWN)
    assert found is not None and found.hwnd == 3


def test_a_name_has_to_start_at_a_word() -> None:
    windows = _open_windows()
    # "it" is inside "GitHub" and "Editor"; neither is what was asked for.
    assert find_window(windows, "it", OWN) is None
    assert find_window(windows, "hub", OWN) is None
    found = find_window(windows, "git", OWN)
    assert found is not None and found.hwnd == 4


def test_a_minimized_window_can_be_asked_for_by_name() -> None:
    found = find_window(_open_windows(), "firefox", OWN)
    assert found is not None and found.hwnd == 4 and found.minimized


def test_names_ignore_case_and_turkish_letters() -> None:
    windows = _open_windows()
    for name in ("hesap makinesi", "HESAP", "Hesap  Makinesi"):
        found = find_window(windows, name, OWN)
        assert found is not None and found.hwnd == 5, name
    windows.append(_window(7, title="Görev Yöneticisi"))
    found = find_window(windows, "gorev", OWN)
    assert found is not None and found.hwnd == 7


def test_lucids_own_windows_and_hidden_ones_are_never_found() -> None:
    windows = _open_windows()
    assert find_window(windows, "lucid", OWN) is None
    assert find_window(windows, "editor", OWN, skip={2}) is None
    assert find_window([_window(9, title="Secret", cloaked=True)], "secret", OWN) is None
    assert find_window(windows, "   ", OWN) is None
    # Characters that mean something in a pattern are taken as written.
    assert find_window(windows, "notes.txt", OWN) is not None
    assert find_window(windows, "notes?txt", OWN) is None


# ------------------------------ a control by its name -------------------------- #


def _node(
    name: str = "",
    rect: tuple[int, int, int, int] | None = (0, 0, 10, 10),
    children=(),
    offscreen: bool = False,
    kind: str = "",
):
    box = None
    if rect is not None:
        box = SimpleNamespace(left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
    kids = list(children)
    return SimpleNamespace(
        Name=name,
        BoundingRectangle=box,
        GetChildren=lambda: kids,
        IsOffscreen=offscreen,
        ControlTypeName=kind,
    )


def test_only_the_whole_name_counts() -> None:
    root = _node(
        "window",
        children=[_node("Save as", (0, 0, 20, 20)), _node("Save", (100, 100, 140, 120))],
    )
    assert find_element(root, "save") == (120, 110)
    assert find_element(root, "SAVE AS") == (10, 10)
    assert find_element(root, "Save a") is None


def test_a_name_that_only_contains_the_text_is_never_clicked() -> None:
    # Each of these used to be the nearest control "containing" what was asked for.
    dialog = _node("dialog", children=[_node("OK", (300, 300, 340, 320))])
    mail = _node("window", children=[_node("Outlook - Inbox", (0, 0, 200, 20)), dialog])
    assert find_element(mail, "OK") == (320, 310)

    prompt = _node("window", children=[_node("Don't save", (0, 0, 80, 20))])
    assert find_element(prompt, "Save") is None

    browser = _node("window", children=[_node("Extensions", (0, 0, 80, 20))])
    assert find_element(browser, "x") is None


def test_how_deep_the_control_sits_does_not_matter() -> None:
    deep = _node(
        "toolbar", children=[_node("panel", children=[_node("Save", (300, 300, 320, 320))])]
    )
    root = _node("window", children=[deep, _node("Save as", (0, 0, 40, 20))])
    assert find_element(root, "Save") == (310, 310)


def test_the_same_name_nearer_the_top_does_not_win() -> None:
    # A browser: "Close" in the title bar, and "Close" on a dialog inside the page.
    title_bar = _node("title bar", children=[_node("Close", (960, 0, 1000, 30))])
    buttons = _node("buttons", children=[_node("Close", (500, 400, 580, 430))])
    page = _node("page", children=[_node("dialog", children=[buttons])])
    root = _node("window", children=[title_bar, page])
    assert find_element(root, "Close") is None


def test_the_label_on_a_button_is_the_button() -> None:
    button = _node("Save", (100, 100, 180, 130), children=[_node("Save", (120, 108, 160, 122))])
    assert find_element(_node("window", children=[button]), "Save") == (140, 115)

    # A group named like the one button in it: the button is what gets clicked.
    group = _node(
        "Save",
        (0, 0, 400, 60),
        children=[_node("Save", (10, 10, 50, 50)), _node("Save as", (60, 10, 100, 50))],
    )
    assert find_element(_node("window", children=[group]), "Save") == (30, 30)

    # Two of them in it is a guess again.
    twins = _node(
        "Save",
        (0, 0, 400, 60),
        children=[_node("Save", (10, 10, 50, 50)), _node("Save", (60, 10, 100, 50))],
    )
    assert find_element(_node("window", children=[twins]), "Save") is None


def test_a_row_listed_under_a_row_of_the_same_name_is_another_control() -> None:
    # A folder tree: "Documents" opened, with a folder called "Documents" in it.
    inner = _node("Documents", (20, 20, 200, 40))
    outer = _node("Documents", (0, 0, 200, 20), children=[inner])
    assert find_element(_node("window", children=[outer]), "Documents") is None

    # Closed, there is one row to click.
    closed = _node("Documents", (0, 0, 200, 20), children=[_node("Documents", offscreen=True)])
    assert find_element(_node("window", children=[closed]), "Documents") == (100, 10)


def test_a_name_that_is_there_twice_is_not_guessed_at() -> None:
    root = _node(
        "window",
        children=[
            _node("left pane", children=[_node("Delete", (0, 0, 40, 20))]),
            _node("right pane", children=[_node("Delete", (400, 0, 440, 20))]),
        ],
    )
    assert find_element(root, "Delete") is None

    # The same place twice is one control.
    stacked = _node(
        "window", children=[_node("Delete", (0, 0, 40, 20)), _node("Delete", (0, 0, 40, 20))]
    )
    assert find_element(stacked, "Delete") == (20, 10)


def test_a_role_narrows_the_search_to_controls_of_that_type() -> None:
    root = _node(
        "window",
        children=[
            _node("Save", (0, 0, 40, 20), kind="MenuItemControl"),
            _node("Save", (400, 0, 440, 20), kind="ButtonControl"),
        ],
    )
    assert find_element(root, "Save") is None
    assert find_element(root, "Save", role="button") == (420, 10)
    assert find_element(root, "Save", role=" MenuItem ") == (20, 10)
    assert find_element(root, "Save", role="checkbox") is None
    # An empty role is no role.
    assert find_element(root, "Save", role="") is None

    # The label inside a button is not a button: the button is what is found.
    button = _node(
        "Save",
        (100, 100, 180, 130),
        kind="ButtonControl",
        children=[_node("Save", (120, 108, 160, 122), kind="TextControl")],
    )
    assert find_element(_node("window", children=[button]), "Save", role="button") == (140, 115)


def test_a_control_scrolled_out_of_view_is_passed_over() -> None:
    root = _node(
        "window",
        children=[
            _node("Send", (0, 900, 60, 920), offscreen=True),
            _node("footer", children=[_node("Send", (500, 500, 560, 520))]),
        ],
    )
    assert find_element(root, "Send") == (530, 510)
    assert find_element(_node("window", children=[_node("Send", offscreen=True)]), "Send") is None


def test_the_window_itself_is_never_the_control() -> None:
    root = _node("Save", (0, 0, 800, 600), children=[_node("Cancel")])
    assert find_element(root, "Save") is None


def test_controls_with_no_size_or_no_name_are_passed_over() -> None:
    root = _node(
        "window",
        children=[
            _node("Save", (5, 5, 5, 5)),
            _node("Save", None),
            _node("", (0, 0, 10, 10)),
            _node("Kaydet", (40, 40, 60, 50)),
        ],
    )
    assert find_element(root, "Save") is None
    assert find_element(root, "kaydet") == (50, 45)
    assert find_element(root, "  ") is None


def test_the_search_gives_up_after_a_set_depth_and_number_of_controls() -> None:
    chain = _node("Save", (0, 0, 10, 10))
    for _ in range(5):
        chain = _node("group", children=[chain])
    root = _node("window", children=[chain])
    assert find_element(root, "Save") == (5, 5)
    assert find_element(root, "Save", max_depth=3) is None

    wide = _node("window", children=[_node(f"item {i}") for i in range(50)] + [_node("Save")])
    assert find_element(wide, "Save") == (5, 5)
    assert find_element(wide, "Save", max_elements=20) is None


def test_a_window_too_large_to_read_in_full_is_left_alone() -> None:
    # The name was seen straight away, but what stays unread could hold it again.
    early = _node("window", children=[_node("Save")] + [_node(f"item {i}") for i in range(50)])
    assert find_element(early, "Save") == (5, 5)
    assert find_element(early, "Save", max_elements=20) is None

    rest = _node("pane", children=[_node("pane", children=[_node("pane", children=[_node()])])])
    deep = _node("window", children=[_node("Save"), rest])
    assert find_element(deep, "Save") == (5, 5)
    assert find_element(deep, "Save", max_depth=2) is None

    # One control with a great many children ends the search as soon as it is met.
    crowd = _node("list", children=[_node(f"row {i}") for i in range(500)])
    assert find_element(_node("window", children=[_node("Save"), crowd]), "Save", 40, 100) is None


def test_a_tree_that_cannot_be_read_finds_nothing() -> None:
    def broken():
        raise OSError("element is gone")

    root = SimpleNamespace(Name="window", BoundingRectangle=None, GetChildren=broken)
    assert find_element(root, "Save") is None


class _Silent:
    """A control that fails when asked for ``fails``; otherwise an empty "Close" button.

    The members are spelled the way the accessibility API spells them.
    """

    def __init__(self, fails: str) -> None:
        self._fails = fails

    def _answer(self, what: str, value):
        if what == self._fails:
            raise OSError("element is gone")
        return value

    @property
    def Name(self):
        return self._answer("Name", "Close")

    @property
    def IsOffscreen(self):
        return self._answer("IsOffscreen", False)

    @property
    def BoundingRectangle(self):
        return self._answer("BoundingRectangle", SimpleNamespace(left=0, top=0, right=9, bottom=9))

    def GetChildren(self):
        return self._answer("GetChildren", [])


@pytest.mark.parametrize("fails", ["Name", "IsOffscreen", "BoundingRectangle", "GetChildren"])
def test_a_control_that_does_not_answer_ends_the_search(fails: str) -> None:
    # What it would not say could be a second "Close".
    title_bar = _node("title bar", children=[_node("Close", (960, 0, 1000, 30))])
    root = _node("window", children=[title_bar, _node("page", children=[_Silent(fails)])])
    assert find_element(root, "Close") is None

    assert find_element(_node("window", children=[title_bar]), "Close") == (980, 15)
