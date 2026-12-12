"""The model an RLM calls: a small port (`RlmModel`) and one client per allowed provider.

Each provider's official SDK is imported on first use: ``anthropic`` (the extra
``auto-hillclimb[anthropic]``) or ``openai`` (installed by hand). The key is read where the
target was told and handed to the client in memory; it is never written. A call reports its
usage as billed, so the engine's meter prices it.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from auto_hillclimb.adapters.common.providers import Provider
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.loop import NestedReply
from auto_hillclimb.core.types import UsageRow

__all__ = ["AnthropicModel", "OpenAIModel", "RlmModel", "model_client"]


class RlmModel(Protocol):
    async def complete(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
    ) -> NestedReply:
        """One model call: ``messages`` alternate ``user`` and ``assistant``."""
        ...


#: Statuses a provider answers before any token is billed: the call spent nothing.
_UNBILLED = frozenset({400, 401, 403, 404})


def _failed(exc: Exception) -> TargetError:
    """A failed call as a `TargetError`: one the provider refused up front spent nothing; any
    other may have, and is charged what was reserved for it (``usage`` None)."""
    status = getattr(exc, "status_code", None)
    return TargetError(f"{type(exc).__name__}: {exc}", usage=() if status in _UNBILLED else None)


def _sdk(name: str, extra: str) -> Any:
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise TargetError(f"the rlm target needs the {name} SDK: {extra}", usage=()) from exc


class AnthropicModel:
    def __init__(self, key: str, client: Any | None = None, *, max_retries: int = 2) -> None:
        self._key = key
        self._client = client
        self._max_retries = max_retries

    async def complete(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
    ) -> NestedReply:
        if self._client is None:
            sdk = _sdk("anthropic", "install the extra (uv sync --extra anthropic)")
            self._client = sdk.AsyncAnthropic(api_key=self._key, max_retries=self._max_retries)
        try:
            message = await self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                messages=[dict(m) for m in messages],
                **({"system": system} if system else {}),
            )
        except Exception as exc:
            raise _failed(exc) from exc
        billed = message.usage
        usage = UsageRow(
            model=model,
            input_tokens=int(billed.input_tokens or 0),
            output_tokens=int(billed.output_tokens or 0),
            cached_input_tokens=int(getattr(billed, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(billed, "cache_creation_input_tokens", 0) or 0),
        )
        text = "".join(block.text for block in message.content if block.type == "text")
        return NestedReply(text=text, usage=(usage,))


class OpenAIModel:
    def __init__(self, key: str, client: Any | None = None, *, max_retries: int = 2) -> None:
        self._key = key
        self._client = client
        self._max_retries = max_retries

    async def complete(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
    ) -> NestedReply:
        if self._client is None:
            sdk = _sdk("openai", "install it (uv pip install openai)")
            self._client = sdk.AsyncOpenAI(api_key=self._key, max_retries=self._max_retries)
        try:
            response = await self._client.chat.completions.create(
                model=model,
                max_completion_tokens=max_tokens,
                messages=[
                    *([{"role": "system", "content": system}] if system else []),
                    *(dict(m) for m in messages),
                ],
            )
        except Exception as exc:
            raise _failed(exc) from exc
        billed = response.usage
        cached = getattr(getattr(billed, "prompt_tokens_details", None), "cached_tokens", 0) or 0
        usage = UsageRow(
            model=model,
            input_tokens=int(billed.prompt_tokens or 0) - int(cached),
            output_tokens=int(billed.completion_tokens or 0),
            cached_input_tokens=int(cached),
        )
        return NestedReply(text=response.choices[0].message.content or "", usage=(usage,))


def model_client(provider: Provider, key: str) -> RlmModel:
    """The client of ``provider``, holding ``key`` in memory only."""
    return AnthropicModel(key) if provider == "anthropic" else OpenAIModel(key)
