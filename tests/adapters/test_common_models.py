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
