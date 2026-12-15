"""Applications and folders Lucid may open by name.

``open_app`` never runs a command line and never passes arguments. A name is
looked up in the table below and in the user's own ``apps`` setting. A name
that is in neither table is refused, so neither a prompt nor a model can turn
this action into "run this".

What a table holds is a program name (``chrome.exe``), a protocol
(``ms-settings:``), a ``shell:`` folder or, in the user's own entries, a full
path. A bare name is turned into a full path before it is opened and a
relative path is refused (see :func:`launch_target`), so that which file runs
never depends on the folder Lucid happened to be started in.

The list includes the command prompt, PowerShell and Windows Terminal. Opening
one only shows its window; nothing is typed into it by this action.
"""

from __future__ import annotations

import ntpath
import os
import re
import sys
from collections.abc import Mapping

from lucid.textfold import fold_key

# What the Windows shell tries, in this order, for a name with no extension.
_PROGRAM_EXTENSIONS = (".exe", ".com", ".bat", ".cmd")
# "ms-settings:", "shell:Downloads", "https://...", "microsoft.windows.camera:".
# One letter and a colon is a drive.
_PROTOCOL = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]+):")

# Keys are already folded (see lucid.textfold): lower case, ASCII, single spaces.
BUILTIN_APPS: dict[str, str] = {
    # Windows accessories
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "settings": "ms-settings:",
    "snipping tool": "snippingtool.exe",
    "control panel": "control.exe",
    # Browsers and Office, when installed
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "outlook": "outlook.exe",
    # Known folders
    "downloads": "shell:Downloads",
    "documents": "shell:Personal",
    "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures",
    "music": "shell:My Music",
    "videos": "shell:My Video",
    "recycle bin": "shell:RecycleBinFolder",
    # Turkish names for the same targets
    "not defteri": "notepad.exe",
    "hesap makinesi": "calc.exe",
    "dosya gezgini": "explorer.exe",
    "gorev yoneticisi": "taskmgr.exe",
    "komut istemi": "cmd.exe",
    "ayarlar": "ms-settings:",
    "ekran alintisi araci": "snippingtool.exe",
    "denetim masasi": "control.exe",
    "indirilenler": "shell:Downloads",
    "belgeler": "shell:Personal",
    "masaustu": "shell:Desktop",
    "resimler": "shell:My Pictures",
    # "müzik aç" asks for music to be played, so the folder needs its noun.
    "muzik klasoru": "shell:My Music",
    "videolar": "shell:My Video",
    "geri donusum kutusu": "shell:RecycleBinFolder",
}


def app_table(custom: Mapping[str, str] | None = None) -> dict[str, str]:
    """Built-in names merged with the user's ``apps`` setting, which wins."""
    table = dict(BUILTIN_APPS)
    for name, target in (custom or {}).items():
        key = fold_key(str(name))
        if key and str(target).strip():
            table[key] = str(target).strip()
    return table


def resolve_app(name: str, custom: Mapping[str, str] | None = None) -> tuple[str, str] | None:
    """Return ``(known name, shell target)`` for ``name``, or None when it is not allowed."""
    key = fold_key(name)
    if key.endswith(".exe"):
        key = key[: -len(".exe")].rstrip()
    target = app_table(custom).get(key)
    return (key, target) if target else None


def launch_target(target: str) -> str | None:
    """What to hand to the Windows shell for ``target``, or None if it must not be opened.

    A bare name (``notepad.exe``, or ``code`` in the user's ``apps`` setting)
    is looked up in the Windows folders, then in the App Paths registry
    (where Chrome and Office register), then in the folders on PATH, and
    comes back as a full path. The current folder is never searched: left to
    the shell, a file of the same name lying there would run instead. For
    the same reason a relative path (``tools\\editor.exe``) is refused.
    Protocols, ``shell:`` folders and full paths go through unchanged.
    """
    name = target.strip()
    if not name:
        return None
    if not any(mark in name for mark in "\\/:"):
        return _find_program(name)
    if _is_protocol(name) or _is_full_path(name):
        return name
    return None


def _is_protocol(name: str) -> bool:
    """``ms-settings:`` and ``https://...``; not what is a file under another spelling.

    ``file:tool.exe`` is a path again, and ``tool.exe:x`` is a part of the
    file ``tool.exe``: both would be looked for in the folder Lucid was
    started in.
    """
    match = _PROTOCOL.match(name)
    if match is None:
        return False
    scheme = match.group(1).lower()
    return scheme != "file" and ntpath.splitext(scheme)[1] not in _PROGRAM_EXTENSIONS


def _is_full_path(name: str) -> bool:
    """``C:\\Tools\\tool.exe`` or ``\\\\server\\share``; not ``C:tool.exe``, not ``\\Tools``."""
    drive, rest = ntpath.splitdrive(name)
    if not drive:
        return False
    return rest[:1] in ("\\", "/") or drive[:2] in ("\\\\", "//")


def _is_anchored(path: str) -> bool:
    """Absolute and, on Windows, with its drive.

    ``\\bin`` is on whatever drive Lucid was started from.
    """
    if os.name == "nt":
        return _is_full_path(path)
    return os.path.isabs(path)


def _find_program(name: str) -> str | None:
    """Full path of the bare ``name``, from the places Windows itself keeps programs."""
    extension = ntpath.splitext(name)[1].lower()
    if extension in _PROGRAM_EXTENSIONS:
        names = [name]
    else:
        names = [name + tried for tried in _PROGRAM_EXTENSIONS]
        if extension:
            # A document ("notes.txt"); a file with no extension cannot be opened.
            names.append(name)
    for candidate in names:
        for folder in _windows_folders():
            path = os.path.join(folder, candidate)
            if os.path.isfile(path):
                return path
    for candidate in names:
        if candidate.lower().endswith(".exe"):
            registered = _app_path(candidate)
            if registered:
                return registered
    for candidate in names:
        found = _on_path(candidate)
        if found:
            return found
    return None


def _windows_folders() -> list[str]:
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    return [os.path.join(root, "System32"), root]


def _app_path(name: str) -> str | None:
    """The path a program registered for itself under App Paths, if that file exists."""
    if sys.platform != "win32":
        return None
    import winreg

    key_name = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key_name) as key:
                value, _kind = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        path = os.path.expandvars(str(value)).strip().strip('"')
        if _is_anchored(path) and os.path.isfile(path):
            return path
    return None


def _on_path(name: str) -> str | None:
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = os.path.expandvars(folder.strip().strip('"'))
        # A relative entry (".", "bin") means "wherever Lucid was started".
        if not folder or not _is_anchored(folder):
            continue
        candidate = os.path.join(folder, name)
        # lexists: app execution aliases (wt.exe) are links that isfile() cannot follow.
        if os.path.lexists(candidate) and not os.path.isdir(candidate):
            return candidate
    return None
