"""The instant-command parser: whole phrases in, planned actions out."""

from __future__ import annotations

import pytest

from lucid.instant import SKIP_PREFIX, ParseOptions, examples, parse
from lucid.instant.parser import MAX_LENGTH, parse_keys, smaller


def _one(text: str, options: ParseOptions | None = None) -> tuple[str, dict]:
    command = parse(text, options)
    assert command is not None, text
    assert len(command.actions) == 1, text
    return command.actions[0]


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("new tab", ["ctrl", "t"]),
        ("Open a new tab.", ["ctrl", "t"]),
        ("close tab", ["ctrl", "w"]),
        ("reopen closed tab", ["ctrl", "shift", "t"]),
        ("copy", ["ctrl", "c"]),
        ("paste here", ["ctrl", "v"]),
        ("undo", ["ctrl", "z"]),
        ("go back", ["alt", "left"]),
        ("refresh the page", ["f5"]),
        ("zoom in", ["ctrl", "add"]),
        ("show desktop", ["win", "d"]),
        ("yeni sekme aç", ["ctrl", "t"]),
        ("YENİ SEKME AÇ", ["ctrl", "t"]),
        ("yeni sekme ac", ["ctrl", "t"]),
        ("sekmeyi kapat", ["ctrl", "w"]),
        ("kopyala", ["ctrl", "c"]),
        ("seçimi kes", ["ctrl", "x"]),
        ("geri al", ["ctrl", "z"]),
        ("sayfayı yenile", ["f5"]),
        ("yakınlaştır", ["ctrl", "add"]),
        ("masaüstünü göster", ["win", "d"]),
        ("hepsini seç!", ["ctrl", "a"]),
    ],
)
def test_shortcut_phrases(text: str, keys: list[str]) -> None:
    assert _one(text) == ("key", {"keys": keys})


@pytest.mark.parametrize(
    ("text", "direction", "amount"),
    [
        ("scroll down", "down", 3),
        ("scroll down 5", "down", 5),
        ("scroll up 12 times", "up", 12),
        ("scroll down a little", "down", 1),
        ("scroll up a lot", "up", 10),
        ("aşağı kaydır", "down", 3),
        ("yukarı kaydır 3", "up", 3),
        ("5 kez aşağı kaydır", "down", 5),
        ("biraz yukarı çık", "up", 1),
        ("çok aşağı in", "down", 10),
    ],
)
def test_scroll_phrases(text: str, direction: str, amount: int) -> None:
    assert _one(text) == ("scroll", {"scroll_direction": direction, "scroll_amount": amount})


def test_default_scroll_amount_comes_from_the_options() -> None:
    name, params = _one("scroll down", ParseOptions(scroll_notches=7))
    assert params["scroll_amount"] == 7


@pytest.mark.parametrize("text", ["scroll down 0", "scroll down 101", "scroll down 999"])
def test_scroll_amount_out_of_range_is_not_a_command(text: str) -> None:
    assert parse(text) is None


def test_typed_text_keeps_the_users_own_spelling() -> None:
    assert _one('type "Merhaba DÜNYA, ıİşŞ"') == ("type", {"text": "Merhaba DÜNYA, ıİşŞ"})
    assert _one('"İyi akşamlar" yaz') == ("type", {"text": "İyi akşamlar"})
    assert _one("type “curly quotes”") == ("type", {"text": "curly quotes"})


def test_typed_text_stays_out_of_the_label() -> None:
    command = parse('type "the code word is hunter2"')
    assert command is not None
    assert "hunter2" not in command.label
    assert "24 chars" in command.label


def test_text_without_quotes_is_not_typed() -> None:
    # Free text after "type" could be a task for the model ("type up my notes").
    assert parse("type hello world") is None
    assert parse("yaz merhaba") is None


def test_click_by_name_needs_quotes() -> None:
    assert _one('click "Save"') == ("click_element", {"element_name": "Save"})
    assert _one('click on the "Sign in" button') == ("click_element", {"element_name": "Sign in"})
    assert _one('"Kaydet" düğmesine tıkla') == ("click_element", {"element_name": "Kaydet"})
    assert parse("click the Send button") is None


def test_pointer_clicks() -> None:
    click = parse("click")
    assert click is not None
    assert click.actions == (("left_click", {}),)
    assert click.at_pointer is True
    assert _one("double click") == ("double_click", {})
    assert _one("sağ tıkla") == ("right_click", {})


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("press enter", ["enter"]),
        ("press ctrl+shift+t", ["ctrl", "shift", "t"]),
        ("hit shift ctrl t", ["ctrl", "shift", "t"]),
        ("press Escape", ["esc"]),
        ("ctrl+s bas", ["ctrl", "s"]),
        ("enter tuşuna bas", ["enter"]),
        ("f5'e bas", ["f5"]),
    ],
)
def test_press_keys(text: str, keys: list[str]) -> None:
    assert _one(text) == ("key", {"keys": keys})


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "ctrl+",
        "+s",
        "ctrl++s",
        "banana",
        "a+b",
        "ctrl+ctrl",
        "ctrl+alt+shift+win+a",
        "ctrl+enter+tab",
    ],
)
def test_unknown_key_combinations_are_rejected(raw: str) -> None:
    assert parse_keys(raw) is None
    assert parse(f"press {raw}") is None


@pytest.mark.parametrize(
    "text",
    ["ctrl+ş bas", "alt+ö tuşlarına bas", "press ctrl+ü", "press ı", "press İ", "hit ctrl+ç"],
)
def test_a_turkish_letter_is_not_the_ascii_key_it_folds_to(text: str) -> None:
    # Ctrl+Ş is not Ctrl+S: where that key is depends on the keyboard layout.
    assert parse(text) is None


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("boşluk tuşuna bas", ["space"]),
        ("BOŞLUK tuşuna bas", ["space"]),
        ("sağ tuşuna bas", ["right"]),
        ("ctrl+aşağı bas", ["ctrl", "down"]),
        ("giriş tuşuna bas", ["enter"]),
    ],
)
def test_turkish_key_names_are_understood(text: str, keys: list[str]) -> None:
    assert _one(text) == ("key", {"keys": keys})


def test_only_a_single_key_may_be_pressed_again() -> None:
    for text, repeatable in [
        ("press enter", True),
        ("press f5", True),
        ("aşağı tuşuna bas", True),
        ("press alt+f4", False),
        ("ctrl+w bas", False),
    ]:
        command = parse(text)
        assert command is not None, text
        assert command.repeatable is repeatable, text


def test_two_quoted_texts_are_not_one_command() -> None:
    assert parse('type "a" then "b"') is None
    assert parse('"a" yaz "b"') is None
    assert parse('click "Save" and "Close"') is None


def test_open_app_only_for_known_names() -> None:
    assert _one("open notepad") == ("open_app", {"app": "notepad"})
    assert _one("launch the calculator app") == ("open_app", {"app": "calculator"})
    assert _one("not defterini aç") == ("open_app", {"app": "not defteri"})
    assert _one("chrome'u aç") == ("open_app", {"app": "chrome"})
    assert _one("indirilenler aç") == ("open_app", {"app": "indirilenler"})
    assert parse("open the pod bay doors") is None
    assert parse("open cmd /c calc") is None
    assert parse("faturayı aç") is None


def test_open_app_uses_the_users_own_table() -> None:
    options = ParseOptions(apps={"Muhasebe": "C:\\Tools\\m.exe"})
    assert _one("muhasebe aç", options) == ("open_app", {"app": "muhasebe"})
    assert parse("muhasebe aç") is None


def test_switch_to_a_window() -> None:
    command = parse("switch to Chrome")
    assert command is not None
    assert command.actions == (("focus_window", {"window_title": "Chrome"}),)
    assert command.needs_target is False
    assert _one("chrome'a geç") == ("focus_window", {"window_title": "chrome"})
    assert _one("Excel penceresine geç") == ("focus_window", {"window_title": "Excel"})
    assert _one("chrome uygulamasına geç") == ("focus_window", {"window_title": "chrome"})
    assert _one("switch to the Chrome app") == ("focus_window", {"window_title": "Chrome"})
    assert _one("focus on the Excel window") == ("focus_window", {"window_title": "Excel"})


@pytest.mark.parametrize(
    "text",
    [
        "switch to it",
        "switch to that window",
        "focus on this",
        "switch to x",
        "buna geç",
        "şuna geç",
        "ona geç",
        "oraya geç",
        "bunlara geç",
    ],
)
def test_a_word_that_points_is_not_a_window_name(text: str) -> None:
    assert parse(text) is None


@pytest.mark.parametrize("text", ["reklamı geç", "videoyu geç", "bunu geç", "geç"])
def test_skipping_something_is_not_switching_windows(text: str) -> None:
    # "... geç" without the dative ending means "skip it".
    assert parse(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "what is the weather today",
        "scroll down until you see the pricing table",
        "scroll down and close the tab",
        "close the window",
        "delete all my files",
        "send the email",
        "kes",
        "dosyayı sil",
        "e-postayı gönder",
        "new tab\nclose tab",
    ],
)
def test_everything_else_goes_to_the_model(text: str) -> None:
    assert parse(text) is None


def test_long_requests_are_never_instant() -> None:
    quoted = "x" * MAX_LENGTH
    assert parse(f'type "{quoted}"') is None


def test_the_skip_prefix_is_not_a_phrase() -> None:
    assert parse(f"{SKIP_PREFIX} new tab") is None


@pytest.mark.parametrize(
    "text", ["again", "once more", "repeat that", "tekrar", "bir daha", "yine"]
)
def test_follow_ups_are_recognised(text: str) -> None:
    command = parse(text)
    assert command is not None
    assert command.is_follow_up is True
    assert command.actions == ()


def test_smaller_turns_a_scroll_into_one_notch() -> None:
    scroll = parse("scroll down 8")
    assert scroll is not None
    gentle = smaller(scroll)
    assert gentle.actions == (("scroll", {"scroll_direction": "down", "scroll_amount": 1}),)
    assert scroll.actions[0][1]["scroll_amount"] == 8
    tab = parse("next tab")
    assert tab is not None
    assert smaller(tab) is tab


def test_flags_tell_the_runner_what_a_command_needs() -> None:
    scroll, tab, shot = parse("scroll down"), parse("new tab"), parse("take a screenshot")
    assert scroll is not None and tab is not None and shot is not None
    assert (scroll.at_pointer, scroll.needs_target, scroll.repeatable) == (True, True, True)
    assert (tab.at_pointer, tab.needs_target, tab.repeatable) == (False, True, False)
    assert shot.needs_target is False


@pytest.mark.parametrize("locale", ["en", "tr"])
def test_every_listed_example_parses_to_its_own_intent(locale: str) -> None:
    rows = examples(locale)
    assert rows
    for code, intent, example in rows:
        command = parse(example)
        assert command is not None, example
        assert (command.locale, command.intent) == (code, intent), example


def test_both_languages_cover_the_same_intents() -> None:
    english = {intent for _code, intent, _example in examples("en")}
    turkish = {intent for _code, intent, _example in examples("tr")}
    assert english == turkish
