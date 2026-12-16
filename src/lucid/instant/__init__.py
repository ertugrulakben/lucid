"""Instant commands: short requests Lucid carries out without asking a model.

"scroll down", "new tab", "sekmeyi kapat" or "open notepad" do not need a
plan, a screenshot or a round trip to a model. The parser maps such a phrase
to ordinary executor actions and the runner sends them through the same
safety checks as every other action.

* :mod:`lucid.instant.parser`  - phrase to planned actions (pure)
* :mod:`lucid.instant.lexicon` - the phrases, per language
* :mod:`lucid.instant.runner`  - safety checks, execution, "again"
* :mod:`lucid.instant.cli`     - ``lucid do``

Which window the command is meant for is decided in
:mod:`lucid.desktop.target`.

Importing this package does not import the executor; the runner does.
"""

from __future__ import annotations

from .parser import SKIP_PREFIX, InstantCommand, ParseOptions, examples, parse

__all__ = ["SKIP_PREFIX", "InstantCommand", "ParseOptions", "examples", "parse"]
