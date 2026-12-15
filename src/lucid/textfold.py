"""Case and diacritic folding for matching short user phrases.

``fold`` maps every character to exactly one character, so an index into the
folded string is the same index into the original. Callers match on the folded
text and then cut the user's own spelling out of the original.

Python's ``str.lower`` cannot be used on its own: ``"İ".lower()`` is two
characters, and a Turkish keyboard produces ``I`` where English text means
``i`` and ``ı`` where it means a different letter altogether. Folding both to
``i`` lets ``AÇ``, ``aç`` and ``ac`` match the same phrase.
"""

from __future__ import annotations

_FOLD = {
    "İ": "i",
    "I": "i",
    "ı": "i",
    "Ş": "s",
    "ş": "s",
    "Ğ": "g",
    "ğ": "g",
    "Ü": "u",
    "ü": "u",
    "Ö": "o",
    "ö": "o",
    "Ç": "c",
    "ç": "c",
    "Â": "a",
    "â": "a",
    "Î": "i",
    "î": "i",
    "Û": "u",
    "û": "u",
    "“": '"',
    "”": '"',
    "„": '"',
    "«": '"',
    "»": '"',
    "‘": "'",
    "’": "'",
    " ": " ",
    "\t": " ",
}


def fold(text: str) -> str:
    """Lower-case ``text`` and strip Turkish diacritics, one character for one."""
    out: list[str] = []
    for char in text:
        mapped = _FOLD.get(char)
        if mapped is None:
            mapped = char.lower()
            if len(mapped) != 1:
                mapped = char
        out.append(mapped)
    return "".join(out)


def fold_key(text: str) -> str:
    """``fold`` plus whitespace collapsed: the form lookup tables are keyed by."""
    return " ".join(fold(text).split())
