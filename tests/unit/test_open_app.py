"""``open_app`` opens names from the table and nothing else."""

from __future__ import annotations

import os
import sys

import pytest

from lucid.executor.actions import Actions
from lucid.known_apps import BUILTIN_APPS, app_table, launch_target, resolve_app
from lucid.llm.schemas import ActionBlock
from lucid.textfold import fold_key


def _open(actions: Actions, **params) -> str:
    return actions.run(ActionBlock(id="t", action="open_app", params=params))


def test_builtin_keys_are_already_folded() -> None:
    for key in BUILTIN_APPS:
        assert key == fold_key(key), key


@pytest.mark.parametrize(
    ("name", "target"),
    [
        ("notepad", "notepad.exe"),
        ("Notepad", "notepad.exe"),
        ("NOTEPAD.EXE", "notepad.exe"),
        ("Not Defteri", "notepad.exe"),
        ("görev yöneticisi", "taskmgr.exe"),
        ("  hesap   makinesi ", "calc.exe"),
        ("downloads", "shell:Downloads"),
    ],
)
def test_known_names_resolve(name: str, target: str) -> None:
    resolved = resolve_app(name)
    assert resolved is not None
    assert resolved[1] == target


@pytest.mark.parametrize(
    "name",
    [
        "",
        "cmd /c calc",
        "notepad.exe C:\\secret.txt",
        "powershell -Command Get-Process",
        "C:\\Windows\\System32\\calc.exe",
        "..\\..\\evil",
        "https://example.com",
        "the pod bay doors",
    ],
)
def test_anything_else_is_refused(name: str) -> None:
    assert resolve_app(name) is None


def test_user_apps_extend_and_override_the_table() -> None:
    custom = {"Editör": "C:\\Tools\\editor.exe", "notepad": "C:\\Tools\\np.exe", "blank": " "}
    table = app_table(custom)
    assert table["editor"] == "C:\\Tools\\editor.exe"
    assert table["notepad"] == "C:\\Tools\\np.exe"
    assert "blank" not in table
    assert resolve_app("EDİTÖR", custom) == ("editor", "C:\\Tools\\editor.exe")


def _windows_folder(tmp_path, monkeypatch, *programs: str) -> str:
    """A made-up Windows folder holding ``programs``; nothing else is searched."""
    from lucid import known_apps

    folder = tmp_path / "System32"
    folder.mkdir()
    for program in programs:
        (folder / program).write_bytes(b"")
    monkeypatch.setattr(known_apps, "_windows_folders", lambda: [str(folder)])
    monkeypatch.setattr(known_apps, "_app_path", lambda name: None)
    monkeypatch.setenv("PATH", "")
    return str(folder)


@pytest.mark.skipif(sys.platform != "win32", reason="open_app is Windows only")
def test_action_starts_the_program_by_its_full_path_with_no_arguments(
    tmp_settings, desktop_spy, tmp_path, monkeypatch
) -> None:
    folder = _windows_folder(tmp_path, monkeypatch, "notepad.exe")
    result = _open(Actions(tmp_settings), app="Not Defteri")
    assert result.startswith("opened not defteri")
    assert desktop_spy == [("startfile", (os.path.join(folder, "notepad.exe"),), {})]


@pytest.mark.skipif(sys.platform != "win32", reason="open_app is Windows only")
def test_action_says_so_when_the_program_is_not_installed(
    tmp_settings, desktop_spy, tmp_path, monkeypatch
) -> None:
    _windows_folder(tmp_path, monkeypatch)
    result = _open(Actions(tmp_settings), app="chrome")
    assert result == "error: could not find chrome on this computer"
    assert desktop_spy == []


def test_a_program_name_becomes_a_full_path(tmp_path, monkeypatch) -> None:
    from lucid import known_apps

    folder = _windows_folder(tmp_path, monkeypatch, "calc.exe")
    assert launch_target("calc.exe") == os.path.join(folder, "calc.exe")
    assert launch_target("chrome.exe") is None

    # Programs outside the Windows folders register themselves under App Paths.
    monkeypatch.setattr(
        known_apps,
        "_app_path",
        lambda name: "C:\\Apps\\chrome.exe" if name == "chrome.exe" else None,
    )
    assert launch_target("chrome.exe") == "C:\\Apps\\chrome.exe"

    # Last, the folders on PATH.
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "wt.exe").write_bytes(b"")
    monkeypatch.setenv("PATH", os.pathsep.join(["", str(tools)]))
    assert launch_target("wt.exe") == os.path.join(str(tools), "wt.exe")


def test_the_current_folder_is_never_searched(tmp_path, monkeypatch) -> None:
    _windows_folder(tmp_path, monkeypatch)
    planted = tmp_path / "started_here"
    planted.mkdir()
    (planted / "notepad.exe").write_bytes(b"")
    monkeypatch.chdir(planted)
    # "." and other relative entries mean "wherever Lucid was started".
    monkeypatch.setenv("PATH", os.pathsep.join([".", "started_here", ""]))

    assert launch_target("notepad.exe") is None
    # The same for what a user's ``apps`` entry may hold.
    (planted / "code.cmd").write_bytes(b"")
    (planted / "notes.txt").write_bytes(b"")
    assert launch_target("code") is None
    assert launch_target("code.cmd") is None
    assert launch_target("notes.txt") is None


def test_a_name_with_no_extension_is_tried_as_a_program(tmp_path, monkeypatch) -> None:
    _windows_folder(tmp_path, monkeypatch)
    tools = tmp_path / "bin"
    tools.mkdir()
    # Next to code.cmd sits a shell script called just "code"; Windows cannot open that.
    (tools / "code").write_bytes(b"")
    (tools / "code.cmd").write_bytes(b"")
    (tools / "notes.txt").write_bytes(b"")
    monkeypatch.setenv("PATH", str(tools))

    assert launch_target("code") == os.path.join(str(tools), "code.cmd")
    assert launch_target("notes.txt") == os.path.join(str(tools), "notes.txt")
    assert launch_target("missing") is None


@pytest.mark.parametrize(
    "target",
    [
        "ms-settings:",
        "shell:Downloads",
        "https://example.com/docs",
        "C:\\Tools\\tool.exe",
        "C:/Tools/tool.exe",
        "\\\\server\\share\\tool.exe",
        "\\\\server\\share",
        # Apps register protocols named like their package.
        "com.example.launcher://open",
        "microsoft.windows.camera:",
    ],
)
def test_protocols_folders_and_full_paths_go_through_unchanged(target: str) -> None:
    assert launch_target(target) == target


@pytest.mark.parametrize(
    "target",
    [
        "",
        "tools\\editor.exe",
        "./editor.exe",
        "..\\editor.exe",
        # On whatever drive, in whatever folder, Lucid was started from.
        "C:editor.exe",
        "\\Tools\\editor.exe",
        "notepad.exe C:\\notes.txt",
        # Files in the current folder under another spelling, not protocols.
        "tool.exe:stream",
        "tool.cmd://run",
        "file:tool.exe",
        "FILE:..\\tool.exe",
    ],
)
def test_a_relative_path_is_refused(target: str) -> None:
    assert launch_target(target) is None


@pytest.mark.skipif(sys.platform != "win32", reason="drive letters are a Windows matter")
def test_a_path_folder_with_no_drive_is_skipped(tmp_path, monkeypatch) -> None:
    _windows_folder(tmp_path, monkeypatch)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "wt.exe").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    # "\tools" is a different folder on every drive Lucid may be started from.
    no_drive = os.path.splitdrive(str(tools))[1]
    assert os.path.isfile(os.path.join(no_drive, "wt.exe"))

    monkeypatch.setenv("PATH", no_drive)
    assert launch_target("wt.exe") is None

    monkeypatch.setenv("PATH", os.pathsep.join([no_drive, str(tools)]))
    assert launch_target("wt.exe") == os.path.join(str(tools), "wt.exe")


def test_the_music_folder_needs_its_noun_in_turkish() -> None:
    # "müzik aç" asks for music to be played; it must not open a folder.
    assert resolve_app("müzik") is None
    assert resolve_app("müzik klasörü") == ("muzik klasoru", "shell:My Music")


def test_action_refuses_an_unknown_name(tmp_settings, desktop_spy) -> None:
    result = _open(Actions(tmp_settings), app="cmd /c calc")
    assert result.startswith("error: unknown app")
    assert desktop_spy == []


def test_action_needs_a_name(tmp_settings, desktop_spy) -> None:
    assert _open(Actions(tmp_settings)) == "error: no app name"
    assert desktop_spy == []


@pytest.mark.skipif(sys.platform != "win32", reason="open_app is Windows only")
def test_action_uses_the_apps_setting(tmp_settings, desktop_spy) -> None:
    tmp_settings.apps = {"my tool": "C:\\Tools\\tool.exe"}
    assert _open(Actions(tmp_settings), app="My Tool").startswith("opened my tool")
    assert desktop_spy == [("startfile", ("C:\\Tools\\tool.exe",), {})]


@pytest.mark.skipif(sys.platform != "win32", reason="open_app is Windows only")
def test_action_does_not_open_a_relative_path_from_the_apps_setting(
    tmp_settings, desktop_spy
) -> None:
    tmp_settings.apps = {"my tool": "tools\\tool.exe"}
    assert _open(Actions(tmp_settings), app="My Tool") == (
        "error: could not find my tool on this computer"
    )
    assert desktop_spy == []


def test_the_model_is_offered_the_action() -> None:
    from lucid.llm.anthropic_client import build_computer_tool

    schema = build_computer_tool(1280, 800)["input_schema"]["properties"]
    assert "open_app" in schema["action"]["enum"]
    assert schema["app"]["type"] == "string"
