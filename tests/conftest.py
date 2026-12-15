"""Shared pytest fixtures and env setup."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Redirect settings and screenshot dirs into a tmp folder for every test."""
    # Without this, portable mode resolves <repo>/data and tests read or write
    # the developer's real settings.yaml.
    monkeypatch.setenv("LUCID_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path / "tmp"))
    monkeypatch.setenv("LUCID_ANTHROPIC_API_KEY", "test-key")
    (tmp_path / "tmp").mkdir(parents=True, exist_ok=True)
    from lucid.config import settings as settings_mod

    settings_mod.get_settings.cache_clear()


@pytest.fixture
def desktop_spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Replace the pyautogui calls and ``os.startfile`` with a recorder.

    A test that asks for this fixture can run the real ``Actions`` class for
    mouse, keyboard and launch actions: those calls land in the returned list
    and nowhere else. The clipboard, window focus (``SetForegroundWindow``,
    ``ShowWindow``) and ``subprocess`` are not covered; a test that reaches
    them needs stand-ins of its own.
    """
    import os

    import pyautogui

    sent: list[tuple] = []

    def _record(name: str):
        def call(*args, **kwargs):
            sent.append((name, args, kwargs))

        return call

    for name in (
        "moveTo",
        "click",
        "scroll",
        "hotkey",
        "press",
        "keyDown",
        "keyUp",
        "typewrite",
        "mouseDown",
        "mouseUp",
        "dragTo",
    ):
        monkeypatch.setattr(pyautogui, name, _record(name))
    monkeypatch.setattr(os, "startfile", _record("startfile"), raising=False)
    return sent


@pytest.fixture
def tmp_settings(tmp_path: Path):
    from lucid.config.settings import Settings

    s = Settings(config_path=tmp_path / "settings.yaml", data_dir=tmp_path)
    return s
