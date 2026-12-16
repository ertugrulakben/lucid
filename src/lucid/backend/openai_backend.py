"""OpenAI API backend (Chat Completions, streamed over HTTPS).

Lucid keeps its conversation in the Anthropic message shape that the agents
already build (``image`` blocks, ``tool_use`` / ``tool_result`` blocks). This
provider translates that history into the Chat Completions format on every
request, so the code that trims old screenshots keeps working unchanged.

What differs from the LM Studio backend:

* GPT-5 and later models reject ``max_tokens``; the request uses
  ``max_completion_tokens``.
* ``reasoning_effort`` comes from ``backend.openai_reasoning_effort``
  (default ``none``: answer at once, no hidden reasoning that would spend the
  small token budgets Lucid uses).
* No ``/models`` probe at start-up. ``lucid doctor`` checks the model.
* Screenshots inside a tool result are kept: a ``tool`` message carries the
  text and a following ``user`` message carries the images, because OpenAI
  tool messages hold text only.
* A ``computer_*`` tool type (Anthropic's built-in computer tool) is sent as
  Lucid's own ``computer`` function.

The key comes from :func:`lucid.config.secrets.get_secret` (keyring,
``LUCID_OPENAI_API_KEY`` or ``secrets_env_file``) and is sent only to
``backend.openai_url``. It is never logged; error text from the API is
redacted before it is shown.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import random
import re
import ssl
import time
from collections.abc import Iterator
from typing import Any

import httpx
from PIL import Image

from lucid.backend.lm_studio_backend import _to_openai_message, _to_openai_tool
from lucid.config.secrets import OPENAI_KEY, get_secret
from lucid.llm.anthropic_client import _build_tool_use_block, build_computer_tool
from lucid.llm.provider import LLMProvider, Message
from lucid.llm.schemas import StreamEvent

log = logging.getLogger("lucid.backend.openai")

OPENAI_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-6.1-terra"

_RETRY_MAX_ATTEMPTS = 3
_RETRY_BASE_DELAY = 1.0
_RETRY_MAX_DELAY = 30.0
_RETRY_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})

# Claude model names and Claude Code aliases that may reach this provider via
# ``settings.model`` / ``execute_model`` / the router. They mean "the
# configured model" here, not a model to ask OpenAI for.
_CLAUDE_ALIASES = frozenset({"opus", "sonnet", "haiku", "fable"})

# OpenAI echoes part of a rejected key ("sk-proj-****abcd"); never show it.
_KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_*\-.]{4,}")

# finish_reason -> the stop_reason names the agents already understand.
_STOP_REASONS = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}

SCREENSHOT_NOTE = "Screenshot after the action."


def resolve_model(requested: str | None, default: str) -> str:
    """The OpenAI model to call for a request that asked for ``requested``.

    Empty requests and Claude model names fall back to ``default``
    (``backend.openai_model``); any other name is used as given.
    """
    name = (requested or "").strip()
    if not name or name.lower().startswith("claude") or name.lower() in _CLAUDE_ALIASES:
        return default
    return name


class OpenAIProvider(LLMProvider):
    """Streaming provider for the OpenAI Chat Completions API."""

    name = "openai"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = OPENAI_URL,
        reasoning_effort: str = "none",
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = (model or DEFAULT_MODEL).strip()
        self._base_url = (base_url or OPENAI_URL).rstrip("/")
        self._reasoning_effort = (reasoning_effort or "").strip()
        self._timeout = timeout
        self._transport = transport
        self._client: httpx.Client | None = None

    @property
    def model(self) -> str:
        return self._model

    def _http(self) -> httpx.Client:
        if self._client is None:
            # The OS trust store (ssl.create_default_context reads it on
            # Windows) instead of certifi: TLS inspection by antivirus software
            # re-signs api.openai.com with a root that only the OS store knows.
            self._client = httpx.Client(
                verify=ssl.create_default_context(),
                timeout=httpx.Timeout(self._timeout, connect=15.0),
                transport=self._transport,
            )
        return self._client

    def build_request(
        self,
        messages: list[Message],
        *,
        system: str | None,
        tools: list[dict[str, Any]] | None,
        max_tokens: int,
        model: str | None,
    ) -> dict[str, Any]:
        """The JSON body sent to ``/chat/completions`` (no key in it)."""
        body: dict[str, Any] = {
            "model": resolve_model(model, self._model),
            "messages": to_openai_messages(messages, system),
            "max_completion_tokens": max_tokens,
            "stream": True,
        }
        if self._reasoning_effort:
            body["reasoning_effort"] = self._reasoning_effort
        oai_tools = to_openai_tools(tools)
        if oai_tools:
            body["tools"] = oai_tools
            body["tool_choice"] = "auto"
        return body

    def stream(
        self,
        messages: list[Message],
        *,
        system: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 2048,
        model: str | None = None,
        cache_system: bool = False,
        cache_tools: bool = False,
    ) -> Iterator[StreamEvent]:
        key = get_secret(OPENAI_KEY)
        if not key:
            yield StreamEvent(
                kind="error",
                error=(
                    "OpenAI API key is not set. Set LUCID_OPENAI_API_KEY, or set "
                    "secrets_env_file in settings.yaml (variable OPENAI_API_KEY)."
                ),
            )
            return
        body = self.build_request(
            messages, system=system, tools=tools, max_tokens=max_tokens, model=model
        )
        attempt = 0
        while True:
            attempt += 1
            started = [False]
            try:
                yield from self._stream_once(body, key, started)
                return
            except _RetriableOpenAIError as exc:
                if started[0] or attempt >= _RETRY_MAX_ATTEMPTS:
                    log.warning("OpenAI stream giving up after %d attempt(s): %s", attempt, exc)
                    yield StreamEvent(kind="error", error=str(exc))
                    return
                delay = min(_RETRY_MAX_DELAY, _RETRY_BASE_DELAY * (2 ** (attempt - 1)))
                delay *= random.uniform(0.5, 1.0)
                log.info(
                    "OpenAI stream attempt %d failed (%s); retrying in %.1fs", attempt, exc, delay
                )
                time.sleep(delay)
            except _FatalOpenAIError as exc:
                log.warning("OpenAI stream failed: %s", exc)
                yield StreamEvent(kind="error", error=str(exc))
                return

    def _stream_once(
        self, body: dict[str, Any], key: str, started: list[bool]
    ) -> Iterator[StreamEvent]:
        url = f"{self._base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Accept": "text/event-stream"}
        tool_calls: dict[int, dict[str, str]] = {}
        finish: str | None = None
        try:
            with self._http().stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    resp.read()
                    message = _redact(_error_text(resp), key)
                    if resp.status_code in _RETRY_STATUS:
                        raise _RetriableOpenAIError(message)
                    raise _FatalOpenAIError(message)
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        log.debug("OpenAI stream: skipped a line that is not JSON")
                        continue
                    if isinstance(chunk.get("error"), dict):
                        raise _FatalOpenAIError(_redact(_format_error(None, chunk["error"]), key))
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            started[0] = True
                            yield StreamEvent(kind="text_delta", text=text)
                        for tc in delta.get("tool_calls") or []:
                            _merge_tool_call(tool_calls, tc)
                        if choice.get("finish_reason"):
                            finish = str(choice["finish_reason"])
        except httpx.TransportError as exc:
            raise _RetriableOpenAIError(
                f"OpenAI connection failed ({type(exc).__name__}): {_redact(str(exc), key)}"
            ) from exc
        started[0] = True
        for index in sorted(tool_calls):
            slot = tool_calls[index]
            args = _parse_arguments(slot["args"])
            meta = {"id": slot["id"] or f"call_{index}", "name": slot["name"] or "computer"}
            yield StreamEvent(kind="tool_use", tool_use=_build_tool_use_block(meta, args))
        stop = _STOP_REASONS.get(finish or "", finish)
        if tool_calls and stop == "end_turn":
            stop = "tool_use"
        yield StreamEvent(kind="done", stop_reason=stop)

    # ---------- content block factories (Lucid's internal shape) ----------
    def image_block(self, img: Image.Image) -> dict[str, Any]:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG", optimize=True)
        b64 = base64.standard_b64encode(buf.getvalue()).decode("ascii")
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": b64},
        }

    def text_block(self, text: str) -> dict[str, Any]:
        return {"type": "text", "text": text}

    def tool_result_block(
        self,
        tool_use_id: str,
        content: list[dict[str, Any]] | str,
        is_error: bool = False,
    ) -> dict[str, Any]:
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": content,
            "is_error": is_error,
        }


class _RetriableOpenAIError(Exception):
    """Rate limit, server error or dropped connection: worth another attempt."""


class _FatalOpenAIError(Exception):
    """Bad key, bad request, unknown model: retrying will not help."""


class OpenAIModelsError(Exception):
    """``/models`` answered with an error status (text already redacted)."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def list_models(
    base_url: str = OPENAI_URL,
    *,
    timeout: float = 15.0,
    transport: httpx.BaseTransport | None = None,
) -> list[str]:
    """Model ids the key can use, from ``GET {base_url}/models``.

    Used by ``lucid doctor``; the provider itself never calls it. Same key
    source and TLS trust as the provider. Raises :class:`OpenAIModelsError`
    on an error status, ``RuntimeError`` without a key, and httpx transport
    errors when the server cannot be reached.
    """
    key = get_secret(OPENAI_KEY)
    if not key:
        raise RuntimeError("OpenAI API key is not set")
    url = f"{(base_url or OPENAI_URL).rstrip('/')}/models"
    with httpx.Client(
        verify=ssl.create_default_context(), timeout=timeout, transport=transport
    ) as client:
        resp = client.get(url, headers={"Authorization": f"Bearer {key}"})
    if resp.status_code != 200:
        raise OpenAIModelsError(_redact(_error_text(resp), key), resp.status_code)
    data = resp.json().get("data") or []
    return sorted(str(item["id"]) for item in data if isinstance(item, dict) and item.get("id"))


def to_openai_messages(messages: list[Message], system: str | None) -> list[dict[str, Any]]:
    """Translate Lucid's history into Chat Completions messages."""
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for msg in messages:
        if msg.role == "user":
            out.extend(_user_messages(msg))
        else:
            out.extend(_to_openai_message(msg))
    return out


def to_openai_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Function definitions for ``tools``; ``computer_*`` types become ``computer``."""
    out: list[dict[str, Any]] = []
    for tool in tools or []:
        if not tool:
            continue
        if str(tool.get("type", "")).startswith("computer_"):
            tool = build_computer_tool(
                int(tool.get("display_width_px") or 1280),
                int(tool.get("display_height_px") or 800),
            )
        out.append(_to_openai_tool(tool))
    return out


def _user_messages(msg: Message) -> list[dict[str, Any]]:
    tool_messages: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    shots: list[dict[str, Any]] = []
    for block in msg.content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "tool_result":
            text, images = _split_tool_result(block.get("content"))
            if block.get("is_error"):
                text = f"[error] {text}"
            tool_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": block.get("tool_use_id", ""),
                    "content": text or "[no output]",
                }
            )
            shots.extend(images)
        elif btype == "text":
            parts.append({"type": "text", "text": block.get("text", "")})
        elif btype == "image":
            parts.append(_image_part(block))
        elif btype == "image_url":
            parts.append(block)
    if shots:
        parts = [{"type": "text", "text": SCREENSHOT_NOTE}, *shots, *parts]
    out: list[dict[str, Any]] = list(tool_messages)
    if len(parts) == 1 and parts[0]["type"] == "text":
        out.append({"role": "user", "content": parts[0]["text"]})
    elif parts:
        out.append({"role": "user", "content": parts})
    return out


def _split_tool_result(content: Any) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(content, list):
        return str(content or ""), []
    texts: list[str] = []
    images: list[dict[str, Any]] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            texts.append(str(block.get("text", "")))
        elif block.get("type") == "image":
            images.append(_image_part(block))
        elif block.get("type") == "image_url":
            images.append(block)
    return "\n".join(t for t in texts if t), images


def _image_part(block: dict[str, Any]) -> dict[str, Any]:
    src = block.get("source") or {}
    mime = src.get("media_type", "image/png")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{src.get('data', '')}"}}


def _merge_tool_call(slots: dict[int, dict[str, str]], tc: dict[str, Any]) -> None:
    index = int(tc.get("index") or 0)
    slot = slots.setdefault(index, {"id": "", "name": "", "args": ""})
    if tc.get("id"):
        slot["id"] = str(tc["id"])
    fn = tc.get("function") or {}
    if fn.get("name"):
        slot["name"] = str(fn["name"])
    if fn.get("arguments"):
        slot["args"] += str(fn["arguments"])


def _parse_arguments(raw: str) -> dict[str, Any]:
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(args, dict):
        return {}
    coord = args.get("coordinate")
    if isinstance(coord, (list, tuple)) and len(coord) == 2:
        try:
            args["coordinate"] = [int(round(float(coord[0]))), int(round(float(coord[1])))]
        except (TypeError, ValueError):
            pass
    return args


def _error_text(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    if resp.status_code == 401:
        return (
            "OpenAI rejected the API key (401). Check LUCID_OPENAI_API_KEY or the "
            "variable read from secrets_env_file."
        )
    return _format_error(resp.status_code, error if isinstance(error, dict) else None)


def _format_error(status: int | None, error: dict[str, Any] | None) -> str:
    head = f"OpenAI API error {status}" if status else "OpenAI API error"
    if not error:
        return head
    detail = str(error.get("message") or error.get("code") or error.get("type") or "").strip()
    return f"{head}: {detail}" if detail else head


def _redact(text: str, key: str) -> str:
    if key:
        text = text.replace(key, "[redacted]")
    return _KEY_PATTERN.sub("sk-[redacted]", text)
