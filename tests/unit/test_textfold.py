"""Folding keeps one character per character, so spans survive it."""

from __future__ import annotations

import pytest

from lucid.textfold import fold, fold_key


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("AÇ", "ac"),
        ("aç", "ac"),
        ("İSTANBUL", "istanbul"),
        ("ISIK", "isik"),
        ("ışık", "isik"),
        ("Görev Yöneticisi", "gorev yoneticisi"),
        ("“quoted”", '"quoted"'),
        ("it’s", "it's"),
    ],
)
def test_fold_lowers_and_strips_turkish_diacritics(text: str, expected: str) -> None:
    assert fold(text) == expected


@pytest.mark.parametrize(
    "text",
    ["İİİ", "ß straße", "ǅ", "AÇ ığüşöç İ", "tab\there", "non breaking"],
)
def test_fold_never_changes_the_length(text: str) -> None:
    assert len(fold(text)) == len(text)


def test_fold_key_collapses_whitespace() -> None:
    assert fold_key("  Not   Defteri \t") == "not defteri"
