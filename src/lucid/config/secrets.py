"""Secret storage via the OS keyring.

We never persist API keys to disk in plaintext. A key is looked up in this
order: the OS keyring, then an environment variable (``LUCID_ANTHROPIC_API_KEY``,
``LUCID_OPENAI_API_KEY``), then, when ``secrets_env_file`` in settings.yaml names
a dotenv file you already keep, the one variable named for that key in it.
Lucid only reads that file; nothing is written to it or copied elsewhere, and
the value is never logged.
"""

from __future__ import annotations

import getpass
import logging
import os
from pathlib import Path

import keyring

log = logging.getLogger("lucid.config.secrets")

SERVICE = "lucid"
ANTHROPIC_KEY = "anthropic_api_key"
OPENAI_KEY = "openai_api_key"
ENV_FALLBACK = {
    "anthropic_api_key": "LUCID_ANTHROPIC_API_KEY",  # pragma: allowlist secret
    "openai_api_key": "LUCID_OPENAI_API_KEY",  # pragma: allowlist secret
}
# Variable read from ``secrets_env_file`` per key; ``secrets_env_names`` overrides.
ENV_FILE_NAMES = {
    "anthropic_api_key": "ANTHROPIC_API_KEY",  # pragma: allowlist secret
    "openai_api_key": "OPENAI_API_KEY",  # pragma: allowlist secret
}


def get_secret(name: str) -> str | None:
    try:
        value = keyring.get_password(SERVICE, name)
        if value:
            return value
    except keyring.errors.KeyringError as exc:
        log.warning("keyring read failed for %s: %s", name, exc)
    env_var = ENV_FALLBACK.get(name)
    if env_var:
        value = os.environ.get(env_var)
        if value:
            return value
    return _from_env_file(name)


def _from_env_file(name: str) -> str | None:
    """The key from ``secrets_env_file``, or None when it is not configured or not there."""
    try:
        from lucid.config.settings import get_settings

        cfg = get_settings()
    except Exception as exc:  # noqa: BLE001 -- a broken settings file must not hide the key error
        log.debug("secrets_env_file lookup skipped (%s)", type(exc).__name__)
        return None
    path = str(getattr(cfg, "secrets_env_file", "") or "").strip()
    if not path:
        return None
    names = {**ENV_FILE_NAMES, **(getattr(cfg, "secrets_env_names", None) or {})}
    var = str(names.get(name) or "").strip()
    if not var:
        return None
    return read_env_file_value(Path(path), var)


def read_env_file_value(path: Path, var: str) -> str | None:
    """The value of ``var`` in the dotenv file ``path``, or None.

    One ``NAME=value`` per line; blank lines, ``#`` comments and an ``export``
    prefix are allowed, quotes around the value are removed, and the last
    definition wins. Lines for other names are skipped unread. The value is
    never logged.
    """
    found: str | None = None
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as handle:
            for line in handle:
                text = line.strip()
                if text.startswith("export "):
                    text = text[len("export ") :].lstrip()
                key, sep, value = text.partition("=")
                if not sep or key.strip() != var:
                    continue
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                else:
                    value = value.split(" #", 1)[0].rstrip()
                found = value or None
    except OSError as exc:
        log.warning("secrets_env_file %s could not be read (%s)", path, type(exc).__name__)
        return None
    if found is None:
        log.info("secrets_env_file %s has no %s", path, var)
    return found


def set_secret(name: str, value: str) -> None:
    keyring.set_password(SERVICE, name, value)


def delete_secret(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass


def run_setup_wizard() -> int:
    print("Lucid setup — configure API keys.\n")
    existing = get_secret(ANTHROPIC_KEY)
    if existing:
        masked = existing[:6] + "..." + existing[-4:] if len(existing) > 10 else "***"
        print(f"Anthropic key already set ({masked}).")
        choice = input("Replace? [y/N]: ").strip().lower()
        if choice != "y":
            print("Keeping existing key.")
            return 0
    key = getpass.getpass("Anthropic API key: ").strip()
    if not key:
        print("No key entered, aborting.")
        return 1
    set_secret(ANTHROPIC_KEY, key)
    print("Saved to OS keyring.")
    return 0
