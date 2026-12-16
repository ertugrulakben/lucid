"""OpenAI provider: request shape, stream parsing, retries and redaction.

Every test runs against ``httpx.MockTransport``; nothing leaves the machine.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from PIL import Image

from lucid.backend import openai_backend
from lucid.backend.openai_backend import (
    DEFAULT_MODEL,
    SCREENSHOT_NOTE,
    OpenAIProvider,
    resolve_model,
    to_openai_messages,
    to_openai_tools,
)
from lucid.llm.anthropic_client import build_computer_tool
from lucid.llm.provider import Message

FAKE_KEY = "sk-test-fixture-0000"  # pragma: allowlist secret

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def _key_and_no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_backend, "get_secret", lambda name: FAKE_KEY)
    monkeypatch.setattr(openai_backend.time, "sleep", lambda s: None)


def _sse(*chunks: dict[str, Any]) -> str:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def _ok(*chunks: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(*chunks))


def _text_chunk(text: str, finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]}


def _finish(reason: str) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


class _Recorder:
    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses[min(len(self.requests), len(self.responses)) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


def _provider(handler: Handler, **kwargs: Any) -> OpenAIProvider:
    return OpenAIProvider(transport=httpx.MockTransport(handler), **kwargs)


def _ask(provider: OpenAIProvider, **kwargs: Any) -> list[Any]:
    messages = [Message(role="user", content=[provider.text_block("hi")])]
    return list(provider.stream(messages, **kwargs))


# ---------- model names ----------
@pytest.mark.parametrize(
    "requested", [None, "", "claude-sonnet-5-5", "claude-opus-5-5", "sonnet", "Opus"]
)
def test_claude_names_fall_back_to_configured_model(requested: str | None) -> None:
    assert resolve_model(requested, "gpt-6.1-terra") == "gpt-6.1-terra"


def test_openai_name_is_used_as_given() -> None:
    assert resolve_model("gpt-6.2-sol", "gpt-6.1-terra") == "gpt-6.2-sol"


# ---------- request ----------
def test_request_uses_max_completion_tokens_not_max_tokens() -> None:
    rec = _Recorder(_ok(_text_chunk("ok", "stop")))
    _ask(_provider(rec), max_tokens=1024, model="claude-sonnet-5-5")
    body = rec.body()
    assert body["max_completion_tokens"] == 1024
    assert "max_tokens" not in body
    assert body["model"] == DEFAULT_MODEL == "gpt-6.1-terra"
    assert body["stream"] is True
    assert body["reasoning_effort"] == "none"
    assert "tools" not in body


def test_key_goes_only_in_the_authorization_header() -> None:
    rec = _Recorder(_ok(_text_chunk("ok", "stop")))
    _ask(_provider(rec))
    request = rec.requests[0]
    assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert FAKE_KEY not in request.content.decode("utf-8")
    assert str(request.url) == "https://api.openai.com/v1/chat/completions"


def test_empty_reasoning_effort_is_left_out() -> None:
    rec = _Recorder(_ok(_text_chunk("ok", "stop")))
    _ask(_provider(rec, reasoning_effort=""))
    assert "reasoning_effort" not in rec.body()


def test_model_and_url_come_from_settings() -> None:
    rec = _Recorder(_ok(_text_chunk("ok", "stop")))
    _ask(_provider(rec, model="gpt-6.2-sol", base_url="https://example.test/v1/"))
    assert rec.body()["model"] == "gpt-6.2-sol"
    assert str(rec.requests[0].url) == "https://example.test/v1/chat/completions"


def test_no_models_probe_only_chat_completions() -> None:
    rec = _Recorder(_ok(_text_chunk("a", "stop")))
    provider = _provider(rec)
    _ask(provider)
    _ask(provider)
    assert [r.url.path for r in rec.requests] == ["/v1/chat/completions"] * 2


def test_missing_key_is_an_error_without_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_backend, "get_secret", lambda name: None)
    rec = _Recorder(_ok(_text_chunk("never", "stop")))
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["error"]
    assert "LUCID_OPENAI_API_KEY" in events[0].error
    assert rec.requests == []


# ---------- tools ----------
def test_lucid_computer_tool_becomes_a_function() -> None:
    tools = to_openai_tools([build_computer_tool(800, 600)])
    assert tools[0]["type"] == "function"
    assert tools[0]["function"]["name"] == "computer"
    assert "action" in tools[0]["function"]["parameters"]["properties"]


def test_anthropic_computer_type_becomes_lucid_computer_function() -> None:
    builtin = {
        "type": "computer_20250124",
        "name": "computer",
        "display_width_px": 1920,
        "display_height_px": 1080,
    }
    tools = to_openai_tools([builtin, {}])
    assert len(tools) == 1
    fn = tools[0]["function"]
    assert fn["name"] == "computer"
    assert "1920x1080" in fn["description"]
    assert fn["parameters"]["type"] == "object"


def test_tools_are_sent_with_auto_choice() -> None:
    rec = _Recorder(_ok(_finish("stop")))
    _ask(_provider(rec), tools=[build_computer_tool(800, 600)])
    body = rec.body()
    assert body["tool_choice"] == "auto"
    assert body["tools"][0]["function"]["name"] == "computer"


# ---------- stream parsing ----------
def test_text_stream_ends_with_end_turn() -> None:
    rec = _Recorder(_ok(_text_chunk("Mer"), _text_chunk("haba"), _finish("stop")))
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["text_delta", "text_delta", "done"]
    assert "".join(e.text for e in events if e.kind == "text_delta") == "Merhaba"
    assert events[-1].stop_reason == "end_turn"


def test_length_maps_to_max_tokens() -> None:
    events = _ask(_provider(_Recorder(_ok(_text_chunk("x", "length")))))
    assert events[-1].stop_reason == "max_tokens"


def test_tool_call_split_over_chunks_becomes_one_action() -> None:
    first = {
        "choices": [
            {
                "index": 0,
                "delta": {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_abc",
                            "type": "function",
                            "function": {"name": "computer", "arguments": '{"action": "left_'},
                        }
                    ]
                },
                "finish_reason": None,
            }
        ]
    }
    second = {
        "choices": [
            {
                "index": 0,
                "delta": {
                    "tool_calls": [
                        {
                            "index": 0,
                            "function": {"arguments": 'click", "coordinate": [100.4, 199.6]}'},
                        }
                    ]
                },
                "finish_reason": None,
            }
        ]
    }
    events = _ask(_provider(_Recorder(_ok(first, second, _finish("tool_calls")))))
    assert [e.kind for e in events] == ["tool_use", "done"]
    block = events[0].tool_use
    assert block.id == "call_abc"
    assert block.action == "left_click"
    assert tuple(block.coordinate) == (100, 200)
    assert block.raw["name"] == "computer"
    assert block.raw["input"]["coordinate"] == [100, 200]
    assert events[-1].stop_reason == "tool_use"


def test_error_inside_stream_is_reported() -> None:
    rec = _Recorder(_ok({"error": {"message": "model overloaded", "type": "server_error"}}))
    events = _ask(_provider(rec))
    assert events[-1].kind == "error"
    assert "model overloaded" in events[-1].error


# ---------- errors and retries ----------
def test_401_is_reported_without_any_part_of_the_key() -> None:
    echoed = "Incorrect API key provided: sk-proj-abcd************wxyz. You can find yours."
    rec = _Recorder(
        httpx.Response(401, json={"error": {"message": echoed, "code": "invalid_api_key"}})
    )
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["error"]
    assert "401" in events[0].error
    assert "abcd" not in events[0].error and "wxyz" not in events[0].error
    assert FAKE_KEY not in events[0].error
    assert len(rec.requests) == 1


def test_other_error_text_is_redacted() -> None:
    message = f"bad request near {FAKE_KEY} and sk-proj-zzzz1234"
    rec = _Recorder(httpx.Response(400, json={"error": {"message": message}}))
    events = _ask(_provider(rec))
    assert "400" in events[0].error and "bad request" in events[0].error
    assert FAKE_KEY not in events[0].error and "zzzz1234" not in events[0].error
    assert len(rec.requests) == 1


def test_rate_limit_is_retried_then_succeeds() -> None:
    rec = _Recorder(
        httpx.Response(429, json={"error": {"message": "slow down"}}),
        _ok(_text_chunk("ok", "stop")),
    )
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["text_delta", "done"]
    assert len(rec.requests) == 2


def test_server_errors_give_up_after_three_attempts() -> None:
    rec = _Recorder(httpx.Response(503, json={"error": {"message": "unavailable"}}))
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["error"]
    assert "503" in events[0].error
    assert len(rec.requests) == 3


def test_connection_errors_are_retried() -> None:
    rec = _Recorder(httpx.ConnectError("certificate verify failed"))
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["error"]
    assert "connection failed" in events[0].error
    assert len(rec.requests) == 3


class _DropsAfterFirstChunk(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield f"data: {json.dumps(_text_chunk('half'))}\n\n".encode()
        raise httpx.ReadError("connection reset")


def test_drop_after_text_is_not_retried_so_text_is_not_repeated() -> None:
    rec = _Recorder(httpx.Response(200, stream=_DropsAfterFirstChunk()))
    events = _ask(_provider(rec))
    assert [e.kind for e in events] == ["text_delta", "error"]
    assert len(rec.requests) == 1


# ---------- history translation ----------
def _shot(provider: OpenAIProvider) -> dict[str, Any]:
    return provider.image_block(Image.new("RGB", (4, 3), "white"))


def test_tool_result_screenshot_is_sent_as_a_user_image() -> None:
    p = OpenAIProvider()
    history = [
        Message(role="user", content=[_shot(p), p.text_block("click OK")]),
        Message(
            role="assistant",
            content=[
                {"type": "text", "text": "Clicking."},
                {
                    "type": "tool_use",
                    "id": "call_1",
                    "name": "computer",
                    "input": {"action": "left_click", "coordinate": [1, 2]},
                },
            ],
        ),
        Message(
            role="user",
            content=[p.tool_result_block("call_1", [p.text_block("clicked"), _shot(p)])],
        ),
    ]
    out = to_openai_messages(history, "be brief")
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool", "user"]
    assert out[1]["content"][0]["type"] == "image_url"
    assert out[1]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert out[2]["tool_calls"][0]["id"] == "call_1"
    assert json.loads(out[2]["tool_calls"][0]["function"]["arguments"])["action"] == "left_click"
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": "clicked"}
    assert out[4]["content"][0] == {"type": "text", "text": SCREENSHOT_NOTE}
    assert out[4]["content"][1]["type"] == "image_url"


def test_error_tool_result_is_marked() -> None:
    p = OpenAIProvider()
    history = [
        Message(role="user", content=[p.tool_result_block("call_9", "denied", is_error=True)])
    ]
    out = to_openai_messages(history, None)
    assert out == [{"role": "tool", "tool_call_id": "call_9", "content": "[error] denied"}]


def test_old_screenshots_are_pruned_like_for_claude() -> None:
    from lucid.agent.execute_mode import _prune_old_images

    p = OpenAIProvider()
    history = [
        Message(role="user", content=[p.tool_result_block(f"c{i}", [p.text_block("ok"), _shot(p)])])
        for i in range(3)
    ]
    _prune_old_images(history, keep_last=2)
    sent = [to_openai_messages([m], None) for m in history]
    # The oldest result lost its screenshot: only the tool message is left.
    assert [m["role"] for m in sent[0]] == ["tool"]
    assert "[earlier screenshot omitted]" in sent[0][0]["content"]
    for kept in sent[1:]:
        assert [m["role"] for m in kept] == ["tool", "user"]
        assert kept[1]["content"][1]["type"] == "image_url"
