"""``lucid doctor`` -- self-diagnostic for the most common install issues.

Each check returns one of three levels:
    OK   -> green, no action needed
    WARN -> yellow, Lucid will probably still work but the user should know
    FAIL -> red, Lucid will not work as expected until the user fixes it

The check list is deliberately short and targets the issues that cause
the bulk of first-run support tickets:
    1. API key for the configured backend is reachable
    2. The global hotkey is not already claimed by another app
    3. Per-monitor DPI awareness is enabled (Windows)
    4. The data directory is writable
    5. The configured execute model can actually be requested
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lucid import i18n

OK = "ok"
WARN = "warn"
FAIL = "fail"


@dataclass
class CheckResult:
    name: str
    label: str
    level: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "label": self.label,
            "level": self.level,
            "detail": self.detail,
        }


def run_doctor(json_output: bool = False) -> int:
    checks: list[CheckResult] = []

    for name, label_key, fn in (
        ("api_key", "doctor-check-api-key", _check_api_key),
        ("hotkey", "doctor-check-hotkey", _check_hotkey),
        ("dpi", "doctor-check-dpi", _check_dpi),
        ("permissions", "doctor-check-permissions", _check_data_dir),
        ("model", "doctor-check-model", _check_model),
    ):
        try:
            level, detail = fn()
        except Exception as exc:  # -- diagnostics must never crash
            level, detail = WARN, f"check raised {type(exc).__name__}: {exc}"
        checks.append(CheckResult(name=name, label=i18n._(label_key), level=level, detail=detail))

    if json_output:
        sys.stdout.write(json.dumps({"checks": [c.to_dict() for c in checks]}, indent=2))
        sys.stdout.write("\n")
    else:
        _print_human(checks)

    failed = sum(1 for c in checks if c.level == FAIL)
    return 0 if failed == 0 else 1


def _print_human(checks: list[CheckResult]) -> None:
    sys.stdout.write(i18n._("doctor-header") + "\n")
    sys.stdout.write("-" * 32 + "\n")
    badge = {
        OK: i18n._("doctor-ok"),
        WARN: i18n._("doctor-warn"),
        FAIL: i18n._("doctor-fail"),
    }
    for c in checks:
        line = f"[{badge[c.level]:>7}]  {c.label}"
        if c.detail:
            line += f"  -- {c.detail}"
        sys.stdout.write(line + "\n")
    failed = any(c.level == FAIL for c in checks)
    sys.stdout.write("-" * 32 + "\n")
    sys.stdout.write(i18n._("doctor-summary-fail" if failed else "doctor-summary-pass") + "\n")


# --------------------------------------------------------------------------- #
# individual checks
# --------------------------------------------------------------------------- #


def _check_api_key() -> tuple[str, str]:
    from lucid.config.settings import get_settings

    cfg = get_settings()
    mode = cfg.backend.mode
    if mode == "cli":
        return OK, "backend=cli (uses Claude Code subscription)"
    if mode == "lm_studio":
        return OK, f"backend=lm_studio at {cfg.backend.lm_studio_url}"
    if mode == "openai":
        # Same source as the OpenAI provider: keyring, LUCID_OPENAI_API_KEY, secrets_env_file.
        from lucid.config.secrets import OPENAI_KEY, get_secret

        if get_secret(OPENAI_KEY):
            return (
                OK,
                "OpenAI API key configured (keyring, LUCID_OPENAI_API_KEY or secrets_env_file)",
            )
        return FAIL, "no OpenAI API key configured (set LUCID_OPENAI_API_KEY or secrets_env_file)"
    if mode == "api":
        # Mirror the Anthropic client: keyring, LUCID_ANTHROPIC_API_KEY, then secrets_env_file.
        from lucid.config.secrets import ANTHROPIC_KEY, get_secret

        if get_secret(ANTHROPIC_KEY):
            return OK, "API key configured (keyring, LUCID_ANTHROPIC_API_KEY or secrets_env_file)"
        return FAIL, "no API key configured (run `lucid setup` or set secrets_env_file)"
    return WARN, f"unknown backend mode: {mode}"


def _check_hotkey() -> tuple[str, str]:
    from lucid.config.settings import get_settings

    hotkey = get_settings().hotkey
    if not hotkey:
        return FAIL, "no hotkey configured"
    try:
        import keyboard  # type: ignore
    except Exception:
        return WARN, "`keyboard` package not installed (used to register hotkey)"
    try:
        handle = keyboard.add_hotkey(hotkey, lambda: None, suppress=False)
        keyboard.remove_hotkey(handle)
        return OK, f"`{hotkey}` is free"
    except Exception as exc:
        return WARN, f"could not test hotkey ({exc})"


def _check_dpi() -> tuple[str, str]:
    if sys.platform != "win32":
        return OK, "non-Windows; DPI awareness not required"
    try:
        import ctypes

        awareness = ctypes.c_int()
        ctypes.windll.shcore.GetProcessDpiAwareness(0, ctypes.byref(awareness))
        if awareness.value >= 1:
            return OK, f"DPI awareness level {awareness.value}"
        return WARN, "process is DPI-unaware; clicks may miss on scaled displays"
    except Exception as exc:
        return WARN, f"could not query DPI awareness ({exc})"


def _check_data_dir() -> tuple[str, str]:
    from lucid.config.settings import get_settings

    data_dir = get_settings().data_dir
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe = data_dir / ".doctor_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return OK, f"writable: {data_dir}"
    except OSError as exc:
        return FAIL, f"cannot write to {data_dir} ({exc})"


def _check_model() -> tuple[str, str]:
    from lucid.config.settings import get_settings

    cfg = get_settings()
    model = cfg.execute_model or cfg.model
    if not model:
        return FAIL, "no model configured"
    if cfg.backend.mode == "openai":
        return _check_openai_model(cfg)
    if cfg.backend.mode in ("cli", "lm_studio"):
        return OK, f"backend={cfg.backend.mode}; model resolution deferred to backend"
    # Third-party / plugin backends manage their own model checks.
    from lucid.llm.registry import available_providers

    if cfg.backend.mode in available_providers() and cfg.backend.mode not in ("api", "anthropic"):
        return OK, f"backend={cfg.backend.mode}; model resolution deferred to backend"
    try:
        from anthropic import Anthropic  # type: ignore

        from lucid.config.secrets import ANTHROPIC_KEY, get_secret

        # Same source as the client and _check_api_key (keyring, environment, secrets_env_file).
        api_key = get_secret(ANTHROPIC_KEY)
        if not api_key:
            return WARN, "skipping model probe (no API key configured)"
        from lucid.llm.anthropic_client import thinking_off

        client = Anthropic(api_key=api_key)
        probe: dict[str, Any] = {
            "model": model,
            "max_tokens": 1,
            "messages": [{"role": "user", "content": "ping"}],
        }
        thinking = thinking_off(model)  # same request shape as the client
        if thinking is not None:
            probe["thinking"] = thinking
        client.messages.create(**probe)
        return OK, f"model `{model}` is reachable"
    except Exception as exc:
        # A probe that cannot confirm the model is a failure: Lucid cannot run on this backend
        # until it is fixed, so the summary must not say "passed".
        return FAIL, _model_probe_failure(model, exc)


def _model_probe_failure(model: str, exc: Exception) -> str:
    """One line: what failed, then the single step that fixes it."""
    kind = type(exc).__name__
    status = getattr(exc, "status_code", None)
    if status in (401, 403):
        return (
            f"API key rejected ({kind}); fix: run `lucid setup` "
            "or set LUCID_ANTHROPIC_API_KEY to a valid Anthropic key"
        )
    text = str(exc).lower()
    if status == 404 or "not_found" in text or ("model" in text and "not" in text):
        return (
            f"model `{model}` rejected by API ({kind}); "
            "fix: set `execute_model` in settings.yaml to a current model"
        )
    return f"could not verify model `{model}` ({kind}); fix: check the network, then run `lucid doctor` again"


def _check_openai_model(cfg: Any) -> tuple[str, str]:
    """The OpenAI models Lucid will ask for must be listed by ``/v1/models``.

    A listing call costs nothing and needs no completion. Claude names in
    ``model`` / ``execute_model`` resolve to ``backend.openai_model``, the same
    way the provider resolves them.
    """
    from lucid.backend.openai_backend import (
        DEFAULT_MODEL,
        OPENAI_URL,
        OpenAIModelsError,
        list_models,
        resolve_model,
    )
    from lucid.config.secrets import OPENAI_KEY, get_secret

    backend = cfg.backend
    default = getattr(backend, "openai_model", "") or DEFAULT_MODEL
    wanted = sorted({resolve_model(cfg.execute_model, default), resolve_model(cfg.model, default)})
    if not get_secret(OPENAI_KEY):
        return WARN, "skipping model check (no OpenAI API key configured)"
    url = (getattr(backend, "openai_url", "") or OPENAI_URL).rstrip("/")
    try:
        listed = set(list_models(url))
    except OpenAIModelsError as exc:
        if exc.status in (401, 403):
            return (
                FAIL,
                f"OpenAI API key rejected (HTTP {exc.status}); fix: set LUCID_OPENAI_API_KEY "
                "or the OPENAI_API_KEY variable in secrets_env_file to a valid key",
            )
        return FAIL, f"{exc}; fix: check backend.openai_url, then run `lucid doctor` again"
    except Exception as exc:
        return (
            FAIL,
            f"could not reach {url}/models ({type(exc).__name__}); "
            "fix: check the network, then run `lucid doctor` again",
        )
    missing = [m for m in wanted if m not in listed]
    if missing:
        return (
            FAIL,
            f"model `{missing[0]}` is not listed by {url}/models; "
            "fix: set backend.openai_model to a listed model",
        )
    return OK, f"model `{'`, `'.join(wanted)}` is listed by {url}/models"


__all__ = ["run_doctor"]


# Compatibility shim: tests can supply a simple lambda by setting attribute names.
_check_api_key_fn: Callable[[], tuple[str, str]] | None = None
