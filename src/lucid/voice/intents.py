"""Spoken control words: stop, and (only when allowed) confirm or deny.

A heard sentence counts as a control word only when the whole sentence is one
of these phrases, after case folding (Turkish dotted and dotless i included)
and dropping punctuation. "Dur." stops; "dur ve kaydet" is a new instruction.
"""

from __future__ import annotations

import re

STOP_PHRASES = frozenset({"dur", "durdur", "iptal", "stop"})
CONFIRM_PHRASES = frozenset(
    {"evet", "onayla", "onaylıyorum", "izin ver", "yes", "allow", "confirm"}
)
DENY_PHRASES = frozenset({"hayır", "reddet", "no", "deny"}) | STOP_PHRASES

_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lower-case with Turkish i rules, no punctuation, single spaces."""
    folded = (text or "").replace("I", "ı").replace("İ", "i").lower()
    folded = _NON_WORD.sub(" ", folded)
    return _SPACES.sub(" ", folded).strip()


def is_stop(text: str) -> bool:
    return normalize(text) in STOP_PHRASES


def is_confirm(text: str) -> bool:
    return normalize(text) in CONFIRM_PHRASES


def is_deny(text: str) -> bool:
    return normalize(text) in DENY_PHRASES
