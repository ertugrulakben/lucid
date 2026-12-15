"""Turn a short request into planned actions, without touching the desktop.

``parse`` is a pure function: text in, :class:`InstantCommand` (or None) out.
It never imports the executor, so it can be tested and reused anywhere.

A request matches only when the *whole* text is a known phrase. "scroll down"
is an instant command; "scroll down until you see the pricing table" is not
and goes to the model as before.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from lucid.known_apps import resolve_app
from lucid.textfold import fold

from .lexicon import LEXICON

#: Longer requests are never instant commands: they are tasks, not shortcuts.
MAX_LENGTH = 120
#: Prefix that sends a request to the model even if it is a known phrase.
SKIP_PREFIX = "noinstant:"

SMALL_SCROLL = 1
BIG_SCROLL = 10
MAX_SCROLL = 100
MAX_TEXT = 2000

ActionSpec = tuple[str, dict[str, Any]]


@dataclass(frozen=True)
class InstantCommand:
    """A request Lucid can carry out without asking a model.

    ``actions`` are ordinary executor actions (name and parameters); they run
    through the same safety checks as actions planned by a model.
    """

    intent: str
    label: str
    actions: tuple[ActionSpec, ...]
    locale: str = "en"
    #: Keys, text or the wheel go to a window: Lucid's own must not have focus.
    needs_target: bool = True
    #: Acts where the mouse pointer is.
    at_pointer: bool = False
    #: "again" may run it once more.
    repeatable: bool = False

    @property
    def is_follow_up(self) -> bool:
        return self.intent in ("repeat", "repeat_small")


@dataclass(frozen=True)
class ParseOptions:
    scroll_notches: int = 3
    apps: Mapping[str, str] | None = None


_Built = tuple[str, tuple[ActionSpec, ...]]
_Builder = Callable[[dict[str, str], ParseOptions], "_Built | None"]


@dataclass(frozen=True)
class _Intent:
    build: _Builder
    needs_target: bool = True
    at_pointer: bool = False
    repeatable: bool = False


# --------------------------------------------------------------------------- #
# keys
# --------------------------------------------------------------------------- #

_KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "kontrol": "ctrl",
    "option": "alt",
    "windows": "win",
    "cmd": "win",
    "super": "win",
    "escape": "esc",
    "return": "enter",
    "giris": "enter",
    "bosluk": "space",
    "spacebar": "space",
    "del": "delete",
    "sil": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "page-up": "pageup",
    "page-down": "pagedown",
    "yukari": "up",
    "asagi": "down",
    "sol": "left",
    "sag": "right",
    "sekme": "tab",
    "prtsc": "printscreen",
}
_MODIFIERS = ("ctrl", "alt", "shift", "win")
_NAMED_KEYS = frozenset(
    {
        "enter",
        "tab",
        "esc",
        "space",
        "backspace",
        "delete",
        "insert",
        "home",
        "end",
        "pageup",
        "pagedown",
        "up",
        "down",
        "left",
        "right",
        "printscreen",
        *_MODIFIERS,
        *(f"f{number}" for number in range(1, 13)),
    }
)
_SINGLE_KEY = re.compile(r"[a-z0-9]")
MAX_KEYS = 4


def parse_keys(raw: str) -> list[str] | None:
    """``"ctrl+shift+t"`` or ``"ctrl shift t"`` as key names, or None if any is unknown."""
    cleaned = raw.strip()
    # "ctrl+" or "ctrl++s" is a slip of the hand, not a shorter combination.
    if cleaned.startswith("+") or cleaned.endswith("+") or re.search(r"\+\s*\+", cleaned):
        return None
    tokens = [token for token in re.split(r"[+\s]+", cleaned) if token]
    if not tokens or len(tokens) > MAX_KEYS:
        return None
    keys: list[str] = []
    for token in tokens:
        folded = fold(token)
        # A Turkish letter is its own key, not the ASCII letter it folds to:
        # "ctrl+ş" must not turn into Ctrl+S. Whole key names ("boşluk",
        # "sağ") are the only place folding applies.
        if not token.isascii() and folded not in _KEY_ALIASES:
            return None
        key = _KEY_ALIASES.get(folded, folded)
        if key not in _NAMED_KEYS and not _SINGLE_KEY.fullmatch(key):
            return None
        if key in keys:
            return None
        keys.append(key)
    # Modifiers first, in the order people expect to read them.
    modifiers = [key for key in _MODIFIERS if key in keys]
    others = [key for key in keys if key not in _MODIFIERS]
    if len(others) > 1:
        return None
    return modifiers + others


# --------------------------------------------------------------------------- #
# builders
# --------------------------------------------------------------------------- #


def _key(description: str, *keys: str) -> _Builder:
    def build(_slots: dict[str, str], _options: ParseOptions) -> _Built:
        return (f"{description} ({'+'.join(keys)})", (("key", {"keys": list(keys)}),))

    return build


def _scroll(direction: str, size: str = "") -> _Builder:
    def build(slots: dict[str, str], options: ParseOptions) -> _Built | None:
        if slots.get("n"):
            amount = int(slots["n"])
        elif size == "small":
            amount = SMALL_SCROLL
        elif size == "big":
            amount = BIG_SCROLL
        else:
            amount = int(options.scroll_notches)
        if not 1 <= amount <= MAX_SCROLL:
            return None
        params = {"scroll_direction": direction, "scroll_amount": amount}
        return (f"scroll {direction} x{amount}", (("scroll", params),))

    return build


def _click(action: str, description: str) -> _Builder:
    def build(_slots: dict[str, str], _options: ParseOptions) -> _Built:
        return (f"{description} at the pointer", ((action, {}),))

    return build


def _click_element(slots: dict[str, str], _options: ParseOptions) -> _Built | None:
    name = slots.get("text", "").strip()
    if not name or len(name) > 80:
        return None
    return (f"click {name!r}", (("click_element", {"element_name": name}),))


def _type(slots: dict[str, str], _options: ParseOptions) -> _Built | None:
    text = slots.get("text", "")
    if not text or len(text) > MAX_TEXT:
        return None
    # The label goes to logs and to the screen: report the length, not the text.
    return (f"type text ({len(text)} chars)", (("type", {"text": text}),))


def _press(slots: dict[str, str], _options: ParseOptions) -> _Built | None:
    keys = parse_keys(slots.get("keys", ""))
    if keys is None:
        return None
    return (f"press {'+'.join(keys)}", (("key", {"keys": keys}),))


#: Words that point at something instead of naming a window ("switch to it").
#: The Turkish ones are what is left once the case ending is gone: "buna geç"
#: arrives here as "bu", "oraya geç" as "ora".
_NOT_A_WINDOW_NAME = frozenset(
    {
        *("it", "this", "that", "them", "these", "those", "here", "there"),
        *("bu", "su", "bura", "sura", "ora", "bunlar", "sunlar", "onlar"),
    }
)


def _focus_window(slots: dict[str, str], _options: ParseOptions) -> _Built | None:
    name = _strip_suffix(slots.get("name", "").strip())
    if len(name) < 2 or fold(name) in _NOT_A_WINDOW_NAME:
        return None
    return (f"switch to {name!r}", (("focus_window", {"window_title": name}),))


def _open_app(slots: dict[str, str], options: ParseOptions) -> _Built | None:
    raw = slots.get("name", "").strip()
    for candidate in _name_candidates(raw):
        resolved = resolve_app(candidate, options.apps)
        if resolved is not None:
            return (f"open {resolved[0]}", (("open_app", {"app": resolved[0]}),))
    return None


def _screenshot(_slots: dict[str, str], _options: ParseOptions) -> _Built:
    return ("screenshot to the clipboard", (("screenshot_to_clipboard", {}),))


def _follow_up(_slots: dict[str, str], _options: ParseOptions) -> _Built:
    return ("repeat the previous command", ())


_APOSTROPHE_SUFFIX = re.compile(r"'[a-z]{1,4}$")
_CASE_SUFFIX = re.compile(r"[ny]?[iu]$")


def _strip_suffix(name: str) -> str:
    """``chrome'a`` -> ``chrome``: drop a Turkish case ending written after an apostrophe."""
    match = _APOSTROPHE_SUFFIX.search(fold(name))
    return name[: match.start()] if match else name


def _name_candidates(name: str) -> list[str]:
    """Spellings to look an app name up by: as typed, then without a Turkish case ending.

    ``not defterini`` and ``chrome'u`` are how the accusative is written in
    "... aç"; the app table knows ``not defteri`` and ``chrome``.
    """
    folded = fold(name).strip()
    candidates = [folded, _APOSTROPHE_SUFFIX.sub("", folded), _CASE_SUFFIX.sub("", folded)]
    seen: list[str] = []
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate not in seen:
            seen.append(candidate)
    return seen


_INTENTS: dict[str, _Intent] = {
    "scroll_down": _Intent(_scroll("down"), at_pointer=True, repeatable=True),
    "scroll_up": _Intent(_scroll("up"), at_pointer=True, repeatable=True),
    "scroll_down_small": _Intent(_scroll("down", "small"), at_pointer=True, repeatable=True),
    "scroll_up_small": _Intent(_scroll("up", "small"), at_pointer=True, repeatable=True),
    "scroll_down_big": _Intent(_scroll("down", "big"), at_pointer=True, repeatable=True),
    "scroll_up_big": _Intent(_scroll("up", "big"), at_pointer=True, repeatable=True),
    "page_down": _Intent(_key("page down", "pagedown"), repeatable=True),
    "page_up": _Intent(_key("page up", "pageup"), repeatable=True),
    "go_top": _Intent(_key("go to the top", "ctrl", "home")),
    "go_bottom": _Intent(_key("go to the bottom", "ctrl", "end")),
    "new_tab": _Intent(_key("new tab", "ctrl", "t")),
    "close_tab": _Intent(_key("close tab", "ctrl", "w")),
    "reopen_tab": _Intent(_key("reopen closed tab", "ctrl", "shift", "t"), repeatable=True),
    "next_tab": _Intent(_key("next tab", "ctrl", "tab"), repeatable=True),
    "prev_tab": _Intent(_key("previous tab", "ctrl", "shift", "tab"), repeatable=True),
    "select_all": _Intent(_key("select all", "ctrl", "a")),
    "copy": _Intent(_key("copy", "ctrl", "c")),
    "cut": _Intent(_key("cut", "ctrl", "x")),
    "paste": _Intent(_key("paste", "ctrl", "v")),
    "undo": _Intent(_key("undo", "ctrl", "z"), repeatable=True),
    "redo": _Intent(_key("redo", "ctrl", "y"), repeatable=True),
    "save": _Intent(_key("save", "ctrl", "s")),
    "find": _Intent(_key("find", "ctrl", "f")),
    "refresh": _Intent(_key("refresh", "f5")),
    "back": _Intent(_key("back", "alt", "left"), repeatable=True),
    "forward": _Intent(_key("forward", "alt", "right"), repeatable=True),
    # The numeric-pad keys do not depend on the keyboard layout.
    "zoom_in": _Intent(_key("zoom in", "ctrl", "add"), repeatable=True),
    "zoom_out": _Intent(_key("zoom out", "ctrl", "subtract"), repeatable=True),
    "zoom_reset": _Intent(_key("reset zoom", "ctrl", "0")),
    # Win+Down restores a maximized window first; "again" then minimizes it.
    "minimize": _Intent(_key("minimize window", "win", "down"), repeatable=True),
    "maximize": _Intent(_key("maximize window", "win", "up")),
    "show_desktop": _Intent(_key("show desktop", "win", "d"), needs_target=False),
    "switch_window": _Intent(_key("switch window", "alt", "tab"), repeatable=True),
    "screenshot": _Intent(_screenshot, needs_target=False),
    "click": _Intent(_click("left_click", "click"), at_pointer=True, repeatable=True),
    "double_click": _Intent(_click("double_click", "double click"), at_pointer=True),
    "right_click": _Intent(_click("right_click", "right click"), at_pointer=True),
    "middle_click": _Intent(_click("middle_click", "middle click"), at_pointer=True),
    "click_element": _Intent(_click_element),
    "type": _Intent(_type),
    "press": _Intent(_press, repeatable=True),
    "focus_window": _Intent(_focus_window, needs_target=False),
    "open_app": _Intent(_open_app, needs_target=False),
    "repeat": _Intent(_follow_up, needs_target=False),
    "repeat_small": _Intent(_follow_up, needs_target=False),
}

# --------------------------------------------------------------------------- #
# matching
# --------------------------------------------------------------------------- #

_SLOTS = {
    "{n}": r"(?P<n>[0-9]{1,3})",
    # No quote inside: `type "a" then "b"` is two requests, not one text.
    "{text}": r'"(?P<text>[^"]+)"',
    "{name}": r'(?P<name>[^"]{1,60}?)',
    "{keys}": r"(?P<keys>[a-z0-9+\- ]{1,40}?)",
}


@dataclass(frozen=True)
class _Pattern:
    locale: str
    intent: str
    regex: re.Pattern[str]


def _compile(template: str) -> re.Pattern[str]:
    body = fold(template).replace(" ", r"\s+")
    for slot, expression in _SLOTS.items():
        body = body.replace(slot, expression)
    return re.compile(rf"(?:{body})\s*[.!]?", re.DOTALL)


@lru_cache(maxsize=1)
def _patterns() -> tuple[_Pattern, ...]:
    compiled: list[_Pattern] = []
    for locale, entries in LEXICON.items():
        for intent, _example, templates in entries:
            if intent not in _INTENTS:
                raise KeyError(f"lexicon names an unknown intent: {intent}")
            compiled.extend(_Pattern(locale, intent, _compile(template)) for template in templates)
    return tuple(compiled)


def parse(text: str, options: ParseOptions | None = None) -> InstantCommand | None:
    """Return the instant command ``text`` asks for, or None when it is not one."""
    original = text.strip()
    if not original or len(original) > MAX_LENGTH or "\n" in original or "\r" in original:
        return None
    options = options or ParseOptions()
    folded = fold(original)
    for pattern in _patterns():
        match = pattern.regex.fullmatch(folded)
        if match is None:
            continue
        # fold() keeps positions, so a slot's span cuts the user's own
        # spelling (case, diacritics) out of the original text.
        slots = {
            name: original[match.start(name) : match.end(name)]
            for name, value in match.groupdict().items()
            if value is not None
        }
        intent = _INTENTS[pattern.intent]
        built = intent.build(slots, options)
        if built is None:
            continue
        label, actions = built
        repeatable = intent.repeatable
        if pattern.intent == "press":
            # One key may be pressed again; "again" after alt+f4 or ctrl+w
            # would close one more thing each time.
            repeatable = len(actions[0][1]["keys"]) == 1
        return InstantCommand(
            intent=pattern.intent,
            label=label,
            actions=actions,
            locale=pattern.locale,
            needs_target=intent.needs_target,
            at_pointer=intent.at_pointer,
            repeatable=repeatable,
        )
    return None


def smaller(command: InstantCommand) -> InstantCommand:
    """The gentle version of ``command`` for "a little more": one notch for a scroll."""
    if not command.intent.startswith("scroll_"):
        return command
    name, params = command.actions[0]
    direction = params["scroll_direction"]
    return InstantCommand(
        intent=command.intent,
        label=f"scroll {direction} x{SMALL_SCROLL}",
        actions=((name, {**params, "scroll_amount": SMALL_SCROLL}),),
        locale=command.locale,
        needs_target=command.needs_target,
        at_pointer=command.at_pointer,
        repeatable=command.repeatable,
    )


def examples(locale: str | None = None) -> list[tuple[str, str, str]]:
    """``(locale, intent, example phrase)`` for every intent, for ``lucid do --list``."""
    rows: list[tuple[str, str, str]] = []
    for code, entries in LEXICON.items():
        if locale and code != locale:
            continue
        rows.extend((code, intent, example) for intent, example, _templates in entries)
    return rows
