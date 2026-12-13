"""One model call for an adapter that plays a part with a model: the AI user, the model owner,
the model driver. A client per provider (`adapters.common.providers`): Anthropic's Messages API
through the ``anthropic`` SDK (the optional extra, imported on first use), OpenAI's Chat
Completions endpoint through the standard library's HTTP client.

ModelClient       the port: a system prompt and the messages so far in; the reply's text and
                  one usage row out, with the role the caller plays (`core.records.UsageRole`)
model_key         the provider's key, read from the environment at the call, never written
AnthropicClient   `ModelClient` over the SDK
OpenAIClient      `ModelClient` over the HTTP endpoint (``post`` is replaceable for a test)
json_object       the one JSON object a reply holds, fenced or not

A client only reports what a call used; the engine prices and charges it.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final, Literal, Protocol

from auto_hillclimb.adapters.common.keys import MIN_SECRET_CHARS
from auto_hillclimb.adapters.common.providers import KEY_ENVS, Provider
from auto_hillclimb.core.records import UsageRole, UsageRow

__all__ = [
    "LOCALAI_URL_ENV",
    "OPENAI_URL",
    "AnthropicClient",
    "ModelClient",
    "OpenAIClient",
    "Post",
    "http_post",
    "json_object",
    "model_key",
]

OPENAI_URL: Final = "https://api.openai.com/v1/chat/completions"
#: Where the ``localai`` provider is reached: any OpenAI-compatible server (LocalAI). A
#: machine fact, so it is read from the environment, never written in a declaration.
LOCALAI_URL_ENV: Final = "LOCALAI_BASE_URL"
_TIMEOUT_S: Final = 120.0


class ModelClient(Protocol):
    """One model call: a system prompt and the messages so far; the reply's text and tokens."""

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]: ...


def model_key(provider: Provider, environ: Mapping[str, str] | None, who: str) -> str:
    """``provider``'s key from ``environ`` (the process environment when None). ``who``: the
    part the model plays, for the message when there is none."""
    name = KEY_ENVS[provider]
    key = (os.environ if environ is None else environ).get(name, "")
    if len(key) < MIN_SECRET_CHARS:
        raise RuntimeError(f"{name} is not set: {who} has no provider key")
    return key


class AnthropicClient:
    """`ModelClient` over Anthropic's Messages API, through the ``anthropic`` SDK."""

    def __init__(
        self,
        client: Any | None = None,
        environ: Mapping[str, str] | None = None,
        *,
        role: UsageRole,
        who: str,
    ) -> None:
        self._client = client
        self._environ = environ
        self._role: UsageRole = role
        self._who = who

    def _ready(self) -> Any:
        if self._client is None:
            try:
                sdk: Any = importlib.import_module("anthropic")
            except ImportError as exc:
                raise RuntimeError(
                    f"{self._who} on anthropic needs the anthropic SDK: "
                    "install the extra (uv sync --extra anthropic)"
                ) from exc
            self._client = sdk.AsyncAnthropic(
                api_key=model_key("anthropic", self._environ, self._who)
            )
        return self._client

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        message = await self._ready().messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[dict(m) for m in messages],
            timeout=_TIMEOUT_S,
        )
        billed = message.usage
        usage = UsageRow(
            model=model,
            role=self._role,
            input_tokens=int(billed.input_tokens or 0),
            output_tokens=int(billed.output_tokens or 0),
            cached_input_tokens=int(getattr(billed, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(billed, "cache_creation_input_tokens", 0) or 0),
        )
        text = "".join(block.text for block in message.content if block.type == "text")
        return text, usage


Post = Callable[[str, Mapping[str, str], bytes], Mapping[str, Any]]


def http_post(url: str, headers: Mapping[str, str], body: bytes) -> Mapping[str, Any]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:
        loaded: Mapping[str, Any] = json.loads(response.read().decode("utf-8"))
    return loaded


class OpenAIClient:
    """`ModelClient` over OpenAI's Chat Completions endpoint, with the standard library's HTTP
    client (``post``, replaceable for a test)."""

    def __init__(
        self,
        post: Post = http_post,
        environ: Mapping[str, str] | None = None,
        *,
        role: UsageRole,
        who: str,
        provider: Literal["openai", "localai"] = "openai",
        base_url: str | None = None,
    ) -> None:
        self._post = post
        self._provider = provider
        self._base_url = base_url
        self._environ = environ
        self._role: UsageRole = role
        self._who = who

    def _url(self) -> str:
        """The chat-completions URL: OpenAI's, or for ``localai`` ``base_url`` (else
        ``LOCALAI_BASE_URL``), a server's ``.../v1`` root."""
        if self._provider == "openai":
            return OPENAI_URL
        env = os.environ if self._environ is None else self._environ
        root = (self._base_url or env.get(LOCALAI_URL_ENV, "")).rstrip("/")
        if not root:
            raise RuntimeError(f"{self._who} on localai needs {LOCALAI_URL_ENV} (the server's /v1)")
        return f"{root}/chat/completions"

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        body = json.dumps(
            {
                "model": model,
                "max_completion_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, *map(dict, messages)],
            }
        ).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {model_key(self._provider, self._environ, self._who)}",
            "Content-Type": "application/json",
        }
        reply = await asyncio.to_thread(self._post, self._url(), headers, body)
        choices = reply.get("choices") or [{}]
        text = str((choices[0].get("message") or {}).get("content") or "")
        billed = reply.get("usage") or {}
        cached = int((billed.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        prompt = int(billed.get("prompt_tokens") or 0)
        usage = UsageRow(
            model=model,
            role=self._role,
            input_tokens=max(prompt - cached, 0),
            output_tokens=int(billed.get("completion_tokens") or 0),
            cached_input_tokens=cached,
        )
        return text, usage


def json_object(text: str) -> dict[str, Any]:
    """The JSON object ``text`` holds: the whole reply, or the span from its first ``{`` to
    its last ``}`` (a fenced block, a sentence around it). ValueError when there is none."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the reply holds no JSON object")
    loaded = json.loads(text[start : end + 1])
    if not isinstance(loaded, dict):
        raise ValueError("the reply holds no JSON object")
    return loaded
