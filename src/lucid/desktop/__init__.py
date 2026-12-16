"""The user's windows and the controls inside them.

* :mod:`lucid.desktop.target` - which window a command is meant for, how to
  bring it forward, and how to find a named control in it

This used to live under :mod:`lucid.instant`. It stands apart so that every
path acting on a real window can follow the same rules, not only instant
commands. Importing it does not touch Windows; the Win32 and UI Automation
modules are loaded only when a window is read.
"""

from __future__ import annotations
