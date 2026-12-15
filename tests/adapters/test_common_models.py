"""The shared model clients (`adapters/common/models.py`): the role and the part are the
caller's."""

from __future__ import annotations

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from auto_hillclimb.adapters.common.models import AnthropicClient, OpenAIClient
from auto_hillclimb.core.types import UsageRow

MODEL = "claude-sonnet-5-5"


class TestClientRole:
    async def test_given_a_role_when_a_call_returns_then_its_usage_row_has_that_role(
        self,
    ) -> None:
        class Messages:
            async def create(self, **kwargs: Any) -> Any:
                return SimpleNamespace(
                    content=[SimpleNamespace(type="text", text="ok")],
                    usage=SimpleNamespace(input_tokens=7, output_tokens=2),
                )

        client = AnthropicClient(SimpleNamespace(messages=Messages()), role="judge", who="x")
        assert await client.complete(model=MODEL, system="S", messages=[], max_tokens=5) == (
            "ok",
            UsageRow(model=MODEL, role="judge", input_tokens=7, output_tokens=2),
        )

    async def test_given_no_key_when_called_then_the_message_names_the_part(self) -> None:
        def post(url: str, headers: Mapping[str, str], body: bytes) -> Mapping[str, Any]:
            raise AssertionError("no request may be sent without a key")

        client = OpenAIClient(post, environ={}, role="judge", who="the model judge")
        with pytest.raises(RuntimeError) as caught:
            await client.complete(model="gpt-5.5", system="S", messages=[], max_tokens=5)
        assert str(caught.value) == "OPENAI_API_KEY is not set: the model judge has no provider key"

    async def test_given_localai_when_called_then_the_request_goes_to_its_server_with_its_key(
        self,
    ) -> None:
        seen: list[tuple[str, str]] = []

        def post(url: str, headers: Mapping[str, str], body: bytes) -> Mapping[str, Any]:
            seen.append((url, headers["Authorization"]))
            return {
                "choices": [{"message": {"content": "hi"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            }

        environ = {"LOCALAI_API_KEY": "local-key-long-enough", "LOCALAI_BASE_URL": "http://h:1/v1/"}
        client = OpenAIClient(post, environ, role="owner", who="x", provider="localai")
        text, row = await client.complete(model="my-gguf", system="S", messages=[], max_tokens=5)
        assert (text, row.model, row.input_tokens, row.output_tokens) == ("hi", "my-gguf", 3, 1)
        assert seen == [("http://h:1/v1/chat/completions", "Bearer local-key-long-enough")]

    async def test_given_localai_without_a_server_when_called_then_it_says_what_is_missing(
        self,
    ) -> None:
        client = OpenAIClient(
            lambda *_: {},
            {"LOCALAI_API_KEY": "local-key-long-enough"},
            role="owner",
            who="x",
            provider="localai",
        )
        with pytest.raises(RuntimeError, match="LOCALAI_BASE_URL"):
            await client.complete(model="m", system="S", messages=[], max_tokens=5)
