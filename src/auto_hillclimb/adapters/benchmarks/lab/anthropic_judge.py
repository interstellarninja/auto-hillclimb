"""A `JudgeModel` over Anthropic's Messages API, through the official ``anthropic`` SDK.

The SDK is an optional extra (``auto-hillclimb[anthropic]``) and is imported on first use, so
the package installs, imports and tests without it.

The shared part of the prompt is sent as its own content block with a cache breakpoint, so
the calls for one deliverable after the first read it from the provider's cache. The reply's
usage is reported as billed: fresh input, cache reads, cache writes and output.
"""

from __future__ import annotations

import importlib
import json
from typing import Any

from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeReply, JudgeRequest
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.types import UsageRow

__all__ = ["AnthropicJudgeModel"]


class AnthropicJudgeModel:
    def __init__(self, client: Any | None = None, *, max_retries: int = 4) -> None:
        """
        Args:
            client: An ``anthropic.AsyncAnthropic``; left out, one is made on first use from
                the credentials in the process environment.
            max_retries: The SDK's retries of rate limits, overloads and connection errors.
        """
        self._client = client
        self._max_retries = max_retries

    def _ready(self) -> Any:
        if self._client is None:
            try:
                sdk: Any = importlib.import_module("anthropic")
            except ImportError as exc:
                raise BenchmarkError(
                    "the Anthropic judge needs the anthropic SDK: "
                    "install the extra (uv sync --extra anthropic)"
                ) from exc
            self._client = sdk.AsyncAnthropic(max_retries=self._max_retries)
        return self._client

    async def complete(self, request: JudgeRequest) -> JudgeReply:
        client = self._ready()
        output_config: dict[str, Any] = {}
        if request.effort is not None:
            output_config["effort"] = request.effort
        if request.schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": dict(request.schema)}
        kwargs: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": request.shared,
                            "cache_control": {"type": "ephemeral"},
                        },
                        {"type": "text", "text": request.question},
                    ],
                }
            ],
        }
        if output_config:
            kwargs["output_config"] = output_config
        scoped = client.with_options(timeout=request.timeout_seconds)
        async with scoped.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()

        billed = message.usage
        usage = UsageRow(
            model=request.model,
            role="judge",
            input_tokens=int(billed.input_tokens or 0),
            output_tokens=int(billed.output_tokens or 0),
            cached_input_tokens=int(getattr(billed, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(billed, "cache_creation_input_tokens", 0) or 0),
        )
        if message.stop_reason in ("refusal", "max_tokens"):
            return JudgeReply(usage=usage, error=f"the reply ended with {message.stop_reason}")
        text = "".join(block.text for block in message.content if block.type == "text")
        structured: dict[str, Any] | None = None
        if request.schema is not None:
            try:
                loaded = json.loads(text)
            except ValueError:
                loaded = None
            structured = loaded if isinstance(loaded, dict) else None
        return JudgeReply(text=text, structured=structured, usage=usage)
