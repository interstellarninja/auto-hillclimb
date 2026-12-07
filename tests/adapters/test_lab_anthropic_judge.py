from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Any

import pytest

from auto_hillclimb.adapters.benchmarks.lab.anthropic_judge import AnthropicJudgeModel
from auto_hillclimb.adapters.benchmarks.lab.judge import VERDICT_SCHEMA, JudgeReply, JudgeRequest
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.types import UsageRow

MODEL = "claude-sonnet-5-5"


def request(*, schema: bool = True, effort: str | None = "low") -> JudgeRequest:
    return JudgeRequest(
        model=MODEL,
        shared="## Agent's Output\nthe memo\n\n",
        question="## Criterion\n**Names the Borrower**\n",
        schema=VERDICT_SCHEMA if schema else None,
        max_tokens=4096,
        effort=effort,
        timeout_seconds=180.0,
    )


def message(text: str, *, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=310,
            output_tokens=120,
            cache_read_input_tokens=7600,
            cache_creation_input_tokens=0,
        ),
    )


class FakeStream:
    def __init__(self, final: SimpleNamespace) -> None:
        self._final = final

    async def __aenter__(self) -> FakeStream:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_final_message(self) -> SimpleNamespace:
        return self._final


class FakeClient:
    """Stands in for ``anthropic.AsyncAnthropic``: records what one request was sent with."""

    def __init__(self, final: SimpleNamespace) -> None:
        self._final = final
        self.options: dict[str, Any] = {}
        self.sent: dict[str, Any] = {}
        self.messages = SimpleNamespace(stream=self._stream)

    def with_options(self, **options: Any) -> FakeClient:
        self.options = options
        return self

    def _stream(self, **kwargs: Any) -> FakeStream:
        self.sent = kwargs
        return FakeStream(self._final)


USAGE = UsageRow(
    model=MODEL, role="judge", input_tokens=310, output_tokens=120, cached_input_tokens=7600
)


class TestAnthropicJudgeModel:
    async def test_given_a_request_when_sent_then_the_shared_text_is_its_own_cached_block(
        self,
    ) -> None:
        client = FakeClient(message('{"reasoning": "named", "verdict": "pass"}'))
        reply = await AnthropicJudgeModel(client).complete(request())
        assert client.sent == {
            "model": MODEL,
            "max_tokens": 4096,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "## Agent's Output\nthe memo\n\n",
                            "cache_control": {"type": "ephemeral"},
                        },
                        {"type": "text", "text": "## Criterion\n**Names the Borrower**\n"},
                    ],
                }
            ],
            "output_config": {
                "effort": "low",
                "format": {"type": "json_schema", "schema": VERDICT_SCHEMA},
            },
        }
        assert client.options == {"timeout": 180.0}
        assert reply == JudgeReply(
            text='{"reasoning": "named", "verdict": "pass"}',
            structured={"reasoning": "named", "verdict": "pass"},
            usage=USAGE,
        )

    async def test_given_a_plain_text_request_when_sent_then_no_schema_or_effort_is_asked_for(
        self,
    ) -> None:
        client = FakeClient(message("The memo passes."))
        reply = await AnthropicJudgeModel(client).complete(request(schema=False, effort=None))
        assert "output_config" not in client.sent
        assert reply == JudgeReply(text="The memo passes.", structured=None, usage=USAGE)

    @pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
    async def test_given_a_reply_that_was_refused_or_cut_off_when_read_then_it_is_a_paid_error(
        self, stop_reason: str
    ) -> None:
        client = FakeClient(message("", stop_reason=stop_reason))
        reply = await AnthropicJudgeModel(client).complete(request())
        assert reply == JudgeReply(usage=USAGE, error=f"the reply ended with {stop_reason}")

    async def test_given_no_sdk_installed_when_first_used_then_the_error_names_the_extra(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def missing(name: str) -> None:
            raise ImportError(name)

        monkeypatch.setattr(importlib, "import_module", missing)
        with pytest.raises(BenchmarkError, match="uv sync --extra anthropic"):
            await AnthropicJudgeModel().complete(request())
