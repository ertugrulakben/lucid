"""An API key missing from the keyring and the environment is read from ``secrets_env_file``.

Only the variable named for the key is taken from the file, the keyring and the
``LUCID_*`` variables still win, and the value never reaches the log.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml

from lucid.config import secrets
from lucid.config import settings as settings_mod

FILE_VALUE = "value-from-file"  # pragma: allowlist secret


@pytest.fixture
def data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("LUCID_DATA_DIR", str(data))
    for var in ("LUCID_ANTHROPIC_API_KEY", "LUCID_OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("keyring.get_password", lambda service, name: None)
    settings_mod.get_settings.cache_clear()
    yield data
    settings_mod.get_settings.cache_clear()


def _env_file(tmp_path: Path, text: str) -> Path:
    folder = tmp_path / "keys"
    folder.mkdir(exist_ok=True)
    path = folder / "keys.env"
    path.write_text(text, encoding="utf-8")
    return path


def _use(data: Path, **fields: object) -> None:
    (data / "settings.yaml").write_text(yaml.safe_dump(fields), encoding="utf-8")
    settings_mod.get_settings.cache_clear()


# ---------------------------------------------------------------- the file reader


def test_reads_only_the_named_variable(tmp_path: Path) -> None:
    path = _env_file(
        tmp_path,
        "OTHER=nope\nOPENAI_API_KEY=value-from-file\nANTHROPIC_API_KEY=also-nope\n",  # pragma: allowlist secret
    )
    assert secrets.read_env_file_value(path, "OPENAI_API_KEY") == FILE_VALUE


@pytest.mark.parametrize(
    "line",
    [
        'OPENAI_API_KEY="value-from-file"',  # pragma: allowlist secret
        "OPENAI_API_KEY='value-from-file'",  # pragma: allowlist secret
        "export OPENAI_API_KEY=value-from-file",  # pragma: allowlist secret
        "  OPENAI_API_KEY = value-from-file  ",  # pragma: allowlist secret
        "OPENAI_API_KEY=value-from-file # comment",  # pragma: allowlist secret
    ],
    ids=["double-quotes", "single-quotes", "export", "spaces", "comment"],
)
def test_common_dotenv_spellings(tmp_path: Path, line: str) -> None:
    path = _env_file(tmp_path, f"# keys\n\n{line}\n")
    assert secrets.read_env_file_value(path, "OPENAI_API_KEY") == FILE_VALUE


def test_last_definition_wins_and_bom_is_ignored(tmp_path: Path) -> None:
    path = _env_file(tmp_path, "")
    path.write_bytes(
        "﻿OPENAI_API_KEY=old\nOPENAI_API_KEY=value-from-file\n".encode()  # pragma: allowlist secret
    )
    assert secrets.read_env_file_value(path, "OPENAI_API_KEY") == FILE_VALUE


def test_prefix_of_another_name_is_not_a_match(tmp_path: Path) -> None:
    text = "OPENAI_API_KEY_OLD=nope\nX_OPENAI_API_KEY=nope\n"  # pragma: allowlist secret
    path = _env_file(tmp_path, text)
    assert secrets.read_env_file_value(path, "OPENAI_API_KEY") is None


def test_missing_or_empty_value_is_none(tmp_path: Path) -> None:
    path = _env_file(tmp_path, "OPENAI_API_KEY=\n")
    assert secrets.read_env_file_value(path, "OPENAI_API_KEY") is None
    assert secrets.read_env_file_value(tmp_path / "missing.env", "OPENAI_API_KEY") is None


# ---------------------------------------------------------------- get_secret order


def test_file_is_used_when_keyring_and_env_are_empty(data_dir: Path, tmp_path: Path) -> None:
    path = _env_file(tmp_path, "ANTHROPIC_API_KEY=value-from-file\n")  # pragma: allowlist secret
    _use(data_dir, secrets_env_file=str(path))
    assert secrets.get_secret(secrets.ANTHROPIC_KEY) == FILE_VALUE


def test_names_can_be_changed_per_key(data_dir: Path, tmp_path: Path) -> None:
    path = _env_file(
        tmp_path,
        "ANTHROPIC_API_KEY=nope\nANTHROPIC_API_KEY_OTOMASYON=value-from-file\n",  # pragma: allowlist secret
    )
    names = {"anthropic_api_key": "ANTHROPIC_API_KEY_OTOMASYON"}  # pragma: allowlist secret
    _use(data_dir, secrets_env_file=str(path), secrets_env_names=names)
    assert secrets.get_secret(secrets.ANTHROPIC_KEY) == FILE_VALUE


def test_openai_key_has_its_own_variable(data_dir: Path, tmp_path: Path) -> None:
    path = _env_file(
        tmp_path,
        "ANTHROPIC_API_KEY=nope\nOPENAI_API_KEY=value-from-file\n",  # pragma: allowlist secret
    )
    _use(data_dir, secrets_env_file=str(path))
    assert secrets.get_secret(secrets.OPENAI_KEY) == FILE_VALUE


def test_environment_wins_over_the_file(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _env_file(tmp_path, "OPENAI_API_KEY=value-from-file\n")  # pragma: allowlist secret
    _use(data_dir, secrets_env_file=str(path))
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", "from-env")
    assert secrets.get_secret(secrets.OPENAI_KEY) == "from-env"


def test_keyring_wins_over_the_file(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _env_file(tmp_path, "ANTHROPIC_API_KEY=value-from-file\n")  # pragma: allowlist secret
    _use(data_dir, secrets_env_file=str(path))
    monkeypatch.setattr("keyring.get_password", lambda service, name: "from-keyring")
    assert secrets.get_secret(secrets.ANTHROPIC_KEY) == "from-keyring"


def test_no_file_configured_means_no_key(data_dir: Path) -> None:
    _use(data_dir)
    assert secrets.get_secret(secrets.ANTHROPIC_KEY) is None
    assert secrets.get_secret(secrets.OPENAI_KEY) is None


def test_unknown_secret_name_reads_nothing(data_dir: Path, tmp_path: Path) -> None:
    path = _env_file(tmp_path, "OTHER=value-from-file\n")
    _use(data_dir, secrets_env_file=str(path))
    assert secrets.get_secret("other") is None


def test_value_never_reaches_the_log(
    data_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = _env_file(tmp_path, "OPENAI_API_KEY=value-from-file\n")  # pragma: allowlist secret
    _use(data_dir, secrets_env_file=str(path))
    with caplog.at_level(logging.DEBUG):
        assert secrets.get_secret(secrets.OPENAI_KEY) == FILE_VALUE
        assert secrets.get_secret(secrets.ANTHROPIC_KEY) is None  # logs "has no ..."
        _use(data_dir, secrets_env_file=str(tmp_path / "missing.env"))
        assert secrets.get_secret(secrets.OPENAI_KEY) is None  # logs "could not be read"
    assert caplog.records
    assert all(FILE_VALUE not in record.getMessage() for record in caplog.records)


def test_file_is_only_read(data_dir: Path, tmp_path: Path) -> None:
    path = _env_file(tmp_path, "OPENAI_API_KEY=value-from-file\n")  # pragma: allowlist secret
    before = path.read_bytes(), path.stat().st_mtime_ns
    _use(data_dir, secrets_env_file=str(path))
    secrets.get_secret(secrets.OPENAI_KEY)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert [p.name for p in path.parent.iterdir()] == ["keys.env"]
    assert sorted(p.name for p in data_dir.iterdir()) == ["settings.yaml"]
