"""`lucid doctor` with ``backend.mode: openai``: key source and ``/v1/models`` check."""

from __future__ import annotations

import json

import httpx
import pytest

from lucid.backend import openai_backend
from lucid.backend.openai_backend import OpenAIModelsError, list_models
from lucid.cli import doctor
from lucid.config.settings import BackendSettings, Settings

FAKE_KEY = "sk-test-doctor-0000"  # pragma: allowlist secret


def _settings(**backend: object) -> Settings:
    return Settings(backend=BackendSettings(mode="openai", **backend))


@pytest.fixture
def openai_mode(monkeypatch: pytest.MonkeyPatch) -> Settings:
    cfg = _settings()
    monkeypatch.setattr("lucid.config.settings.get_settings", lambda: cfg)
    monkeypatch.delenv("LUCID_OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("keyring.get_password", lambda service, name: None)

    def no_anthropic(**_: object) -> None:
        raise AssertionError("the Anthropic API must not be called in openai mode")

    monkeypatch.setattr("anthropic.Anthropic", no_anthropic)
    return cfg


def _listing(monkeypatch: pytest.MonkeyPatch, result: object) -> list[str]:
    calls: list[str] = []

    def fake_list_models(base_url: str, **_: object) -> list[str]:
        calls.append(base_url)
        if isinstance(result, Exception):
            raise result
        return list(result)  # type: ignore[call-overload]

    monkeypatch.setattr(openai_backend, "list_models", fake_list_models)
    return calls


# ---------- key ----------
def test_key_from_lucid_env_passes_without_showing_it(
    openai_mode: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    level, detail = doctor._check_api_key()
    assert level == doctor.OK
    assert "LUCID_OPENAI_API_KEY" in detail
    assert FAKE_KEY not in detail


def test_no_key_fails_with_the_fix(openai_mode: Settings) -> None:
    level, detail = doctor._check_api_key()
    assert level == doctor.FAIL
    assert "LUCID_OPENAI_API_KEY" in detail and "secrets_env_file" in detail


def test_anthropic_env_does_not_count_for_openai(
    openai_mode: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUCID_ANTHROPIC_API_KEY", FAKE_KEY)
    level, _ = doctor._check_api_key()
    assert level == doctor.FAIL


# ---------- model ----------
def test_listed_model_passes(openai_mode: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    calls = _listing(monkeypatch, ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol"])
    level, detail = doctor._check_model()
    assert level == doctor.OK
    assert "`gpt-6.1-terra`" in detail
    assert "https://api.openai.com/v1/models" in detail
    assert calls == ["https://api.openai.com/v1"]


def test_every_model_lucid_will_ask_for_is_checked(
    monkeypatch: pytest.MonkeyPatch, openai_mode: Settings
) -> None:
    cfg = Settings(execute_model="gpt-6.2-sol", backend=BackendSettings(mode="openai"))
    monkeypatch.setattr("lucid.config.settings.get_settings", lambda: cfg)
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    _listing(monkeypatch, ["gpt-6.1-terra"])
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "gpt-6.2-sol" in detail and "backend.openai_model" in detail


def test_unlisted_model_fails_with_the_fix(
    openai_mode: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    _listing(monkeypatch, ["gpt-6-luna"])
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "gpt-6.1-terra" in detail and "backend.openai_model" in detail
    assert "\n" not in detail


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_key_fails_with_the_fix(
    openai_mode: Settings, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    _listing(monkeypatch, OpenAIModelsError("rejected", status))
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert f"HTTP {status}" in detail and "LUCID_OPENAI_API_KEY" in detail
    assert FAKE_KEY not in detail


def test_unreachable_server_fails(openai_mode: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    _listing(monkeypatch, httpx.ConnectError("certificate verify failed"))
    level, detail = doctor._check_model()
    assert level == doctor.FAIL
    assert "could not reach" in detail and "ConnectError" in detail


def test_no_key_skips_the_listing(openai_mode: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _listing(monkeypatch, ["gpt-6.1-terra"])
    level, _ = doctor._check_model()
    assert level == doctor.WARN
    assert calls == []


def test_all_checks_pass_in_openai_mode(
    openai_mode: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LUCID_OPENAI_API_KEY", FAKE_KEY)
    _listing(monkeypatch, ["gpt-6.1-terra"])
    for name in ("_check_hotkey", "_check_dpi", "_check_data_dir"):
        monkeypatch.setattr(doctor, name, lambda: (doctor.OK, ""))
    assert doctor.run_doctor() == 0
    out = capsys.readouterr().out
    assert doctor.i18n._("doctor-summary-pass") in out
    assert FAKE_KEY not in out


# ---------- list_models ----------
def test_list_models_sends_the_key_only_in_the_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_backend, "get_secret", lambda name: FAKE_KEY)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        payload = {"data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-6.1-terra"}, {"x": 1}]}
        return httpx.Response(200, json=payload)

    ids = list_models("https://api.openai.com/v1/", transport=httpx.MockTransport(handler))
    assert ids == ["gpt-6.1-terra", "gpt-6.2-sol"]
    assert seen[0].method == "GET"
    assert str(seen[0].url) == "https://api.openai.com/v1/models"
    assert seen[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_list_models_error_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_backend, "get_secret", lambda name: FAKE_KEY)
    body = json.dumps({"error": {"message": "Incorrect API key provided: sk-proj-ab****yz"}})
    transport = httpx.MockTransport(lambda request: httpx.Response(401, text=body))
    with pytest.raises(OpenAIModelsError) as excinfo:
        list_models(transport=transport)
    assert excinfo.value.status == 401
    assert "sk-proj" not in str(excinfo.value) and FAKE_KEY not in str(excinfo.value)


def test_list_models_without_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_backend, "get_secret", lambda name: None)
    with pytest.raises(RuntimeError):
        list_models(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
