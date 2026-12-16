"""`lucid doctor` must not report success when the model probe fails.

Until 0.8.2 any probe error other than "model not found" was a warning, so a
rejected API key printed "could not verify model ... (AuthenticationError)"
followed by "All checks passed" and exit code 0. A failed probe is now a
failure with a one-line fix, and the summary and exit code follow it.
"""

from __future__ import annotations

import httpx
import pytest
from anthropic import (
    APIConnectionError,
    AuthenticationError,
    NotFoundError,
    PermissionDeniedError,
)

from lucid.cli import doctor
from lucid.config.settings import Settings
from lucid.llm.anthropic_client import AnthropicProvider, thinking_off
from lucid.llm.router import MultiAgentRouter

_REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def _status_error(cls: type, code: int, message: str) -> Exception:
    return cls(message, response=httpx.Response(code, request=_REQUEST), body=None)


def _probe_raises(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    class FakeAnthropic:
        def __init__(self, **_: object) -> None:
            self.messages = self

        def create(self, **_: object) -> None:
            raise exc

    monkeypatch.setattr("anthropic.Anthropic", FakeAnthropic)


@pytest.mark.parametrize(
    "exc",
    [
        _status_error(AuthenticationError, 401, "invalid x-api-key"),
        _status_error(PermissionDeniedError, 403, "permission denied"),
    ],
    ids=["401", "403"],
)
def test_rejected_key_fails_with_setup_fix(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    _probe_raises(monkeypatch, exc)
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "lucid setup" in detail
    assert "LUCID_ANTHROPIC_API_KEY" in detail
    assert "\n" not in detail


def test_unknown_model_fails_and_names_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    _probe_raises(monkeypatch, _status_error(NotFoundError, 404, "model: claude-x not found"))
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "execute_model" in detail
    assert "\n" not in detail


def test_unreachable_api_is_a_failure_not_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    _probe_raises(monkeypatch, APIConnectionError(request=_REQUEST))
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "APIConnectionError" in detail
    assert "\n" not in detail


def test_successful_probe_still_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeAnthropic:
        def __init__(self, **_: object) -> None:
            self.messages = self

        def create(self, **_: object) -> None:
            return None

    monkeypatch.setattr("anthropic.Anthropic", FakeAnthropic)
    level, _ = doctor._check_model()
    assert level == doctor.OK


def test_failed_probe_means_no_pass_summary_and_exit_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("_check_api_key", "_check_hotkey", "_check_dpi", "_check_data_dir"):
        monkeypatch.setattr(doctor, name, lambda: (doctor.OK, ""))
    _probe_raises(monkeypatch, _status_error(AuthenticationError, 401, "invalid x-api-key"))

    code = doctor.run_doctor()

    out = capsys.readouterr().out
    assert code == 1
    assert doctor.i18n._("doctor-summary-pass") not in out
    assert doctor.i18n._("doctor-summary-fail") in out
    assert "lucid setup" in out


def test_default_models_are_the_current_family() -> None:
    s = Settings()
    assert s.model == "claude-sonnet-5-5"
    assert s.execute_model == "claude-sonnet-5-5"
    assert s.execute_subagent_model == "claude-haiku-5-5"
    assert AnthropicProvider().model == "claude-sonnet-5-5"


# What each model accepts for "do not think before answering" (Messages API, 16.12.2026):
# `disabled` -> 200 on sonnet-4-6, sonnet-5, opus-4-7, haiku-5-5; 400 on sonnet-5-5 (asks for
# `between_tools`) and on opus-5-5 (adaptive only, so the field is left out).
@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("claude-sonnet-5-5", {"type": "between_tools"}),
        ("claude-opus-5-5", None),
        ("claude-haiku-5-5", {"type": "disabled"}),
        ("claude-sonnet-5", {"type": "disabled"}),
        ("claude-sonnet-4-6", {"type": "disabled"}),
        ("claude-opus-4-7", {"type": "disabled"}),
    ],
)
def test_thinking_off_shape_per_model(model: str, expected: dict[str, str] | None) -> None:
    assert thinking_off(model) == expected


def _sent_kwargs(monkeypatch: pytest.MonkeyPatch, model: str | None = None) -> dict[str, object]:
    from lucid.llm.provider import Message

    seen: list[dict[str, object]] = []

    def fake_stream_once(self: AnthropicProvider, client: object, kwargs: dict[str, object]):
        seen.append(kwargs)
        return iter(())

    monkeypatch.setattr(AnthropicProvider, "_client_lazy", lambda self: object())
    monkeypatch.setattr(AnthropicProvider, "_stream_once", fake_stream_once)
    msg = Message(role="user", content=[{"type": "text", "text": "hi"}])
    list(AnthropicProvider().stream([msg], model=model))
    return seen[0]


def test_default_request_does_not_think(monkeypatch: pytest.MonkeyPatch) -> None:
    # Claude 5 models think when `thinking` is missing: that spends the small max_tokens
    # budgets (300-2048) Lucid uses. The default model is asked not to think first.
    assert _sent_kwargs(monkeypatch)["thinking"] == {"type": "between_tools"}


def test_per_call_model_decides_the_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _sent_kwargs(monkeypatch, "claude-haiku-5-5")["thinking"] == {"type": "disabled"}
    assert "thinking" not in _sent_kwargs(monkeypatch, "claude-opus-5-5")


def test_doctor_probe_uses_the_client_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class FakeAnthropic:
        def __init__(self, **_: object) -> None:
            self.messages = self

        def create(self, **kwargs: object) -> None:
            seen.update(kwargs)

    monkeypatch.setattr("anthropic.Anthropic", FakeAnthropic)
    doctor._check_model()
    assert seen["thinking"] == thinking_off(str(seen["model"]))


def test_router_fallbacks_match_the_settings_defaults() -> None:
    r = MultiAgentRouter(object())
    assert r.planner_model == Settings().model
    assert r.verifier_model == Settings().execute_subagent_model
