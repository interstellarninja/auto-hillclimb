"""Tokens to dollars from a stated price table, for a target or judge that reports no cost."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from auto_hillclimb.core.errors import UnpricedModel
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "OPENAI_LONG_OVER",
    "PRICING",
    "PriceTableMeter",
    "Pricing",
    "call_cost",
    "pricing_for",
    "prompt_tokens",
]


@dataclass(frozen=True)
class Pricing:
    """USD per million tokens, with the dearer rate some models charge for a call whose
    prompt passes ``long_over`` tokens (None: one rate)."""

    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float
    cache_write_per_mtok: float
    long_over: int | None = None
    long_rate: Pricing | None = None

    def for_prompt(self, prompt_tokens: int) -> Pricing:
        if self.long_over is not None and self.long_rate is not None:
            return self.long_rate if prompt_tokens > self.long_over else self
        return self


#: OpenAI's long-context threshold: a prompt of more than this many tokens is long.
OPENAI_LONG_OVER: Final = 272_000

_Columns = tuple[float, float | None, float | None, float]


def _openai(short: _Columns, long: _Columns) -> Pricing:
    """A GPT row from the page's columns: input, cached input, cache write, output, for a
    short prompt and a long one. A missing cached-input or cache-write price is fresh input."""

    def rate(columns: _Columns) -> Pricing:
        fresh, cached, write, output = columns
        return Pricing(
            fresh, output, fresh if cached is None else cached, fresh if write is None else write
        )

    return Pricing(**vars(rate(short)) | {"long_over": OPENAI_LONG_OVER, "long_rate": rate(long)})


#: Price by model id; a row's ``model`` matches the longest id it starts with or contains.
#: Columns: base input, output, cache hits, five-minute cache writes, in USD per million
#: tokens. Source for every Claude row: Anthropic's published model pricing table,
#: https://platform.claude.com/docs/en/about-claude/pricing, read on 7 December 2026.
PRICING: dict[str, Pricing] = {
    # Claude Sonnet 5.5: $2 input, $10 output, $0.10 cache hits (0.05x input), $2.50 writes.
    "claude-sonnet-5-5": Pricing(2.0, 10.0, 0.10, 2.50),
    # Claude Sonnet 5: the same but for cache hits at the standard 0.1x input, $0.20.
    "claude-sonnet-5": Pricing(2.0, 10.0, 0.20, 2.50),
    # Claude Haiku 5.5 is priced by prompt length, request by request: $0.10 input, $0.50
    # output, $0.01 cache hits, $0.125 writes for a prompt of up to 100,000 tokens, and five
    # times each above it. A prompt's length counts fresh input, cache reads and cache writes.
    # Confirmed against the page on 7 December 2026 ("Model pricing", "Long context pricing").
    "claude-haiku-5-5": Pricing(
        0.10,
        0.50,
        0.01,
        0.125,
        long_over=100_000,
        long_rate=Pricing(0.50, 2.50, 0.05, 0.625),
    ),
    "claude-sonnet-4-6": Pricing(3.0, 15.0, 0.30, 3.75),
    # Source for every GPT row: OpenAI's published pricing page, standard tier,
    # https://developers.openai.com/api/docs/pricing, read on 10 December 2026. Each row is
    # the page's columns in its order (input, cached input, 30-minute cache write, output)
    # for a prompt of up to 272,000 tokens, then the same for a longer prompt. The 12-hour
    # cache write is not used: nothing here asks for it. Where the page gives no cached-input
    # price, cached input is charged as fresh input; where it gives no cache-write price
    # (those models report no writes), a write is charged as fresh input. Reasoning tokens
    # are part of OpenAI's output tokens and are priced as output.
    "gpt-6.2-astra": _openai((8.00, 0.40, 10.00, 40.00), (16.00, 0.80, 20.00, 60.00)),
    "gpt-6.2-sol": _openai((2.00, 0.10, 2.50, 10.00), (4.00, 0.20, 5.00, 15.00)),
    "gpt-6-astra": _openai((10.00, 1.00, 12.50, 50.00), (20.00, 2.00, 25.00, 75.00)),
    "gpt-6.1-sol": _openai((2.00, 0.10, 2.50, 10.00), (4.00, 0.20, 5.00, 15.00)),
    "gpt-6.1-terra": _openai((1.00, 0.05, 1.25, 5.00), (2.00, 0.10, 2.50, 7.50)),
    "gpt-6-luna": _openai((0.10, 0.01, 0.125, 0.50), (0.20, 0.02, 0.25, 0.75)),
    "gpt-6-sol": _openai((2.00, 0.20, 2.50, 10.00), (4.00, 0.40, 5.00, 15.00)),
    "gpt-5.6-sol": _openai((5.00, 0.50, 6.25, 30.00), (10.00, 1.00, 12.50, 45.00)),
    "gpt-5.6-terra": _openai((2.00, 0.20, 2.50, 12.00), (4.00, 0.40, 5.00, 18.00)),
    "gpt-5.6-luna": _openai((0.20, 0.02, 0.25, 1.20), (0.40, 0.04, 0.50, 1.80)),
    "gpt-5.5": _openai((5.00, 0.50, None, 30.00), (10.00, 1.00, None, 45.00)),
    "gpt-5.5-pro": _openai((30.00, None, None, 180.00), (60.00, None, None, 270.00)),
    "gpt-5.4": _openai((2.50, 0.25, None, 15.00), (5.00, 0.50, None, 22.50)),
    "gpt-5.4-pro": _openai((30.00, None, None, 180.00), (60.00, None, None, 270.00)),
    # The page's "other text models" table: input, cached input, output, one rate whatever
    # the prompt's length, and no cache-write price (a write is charged as fresh input).
    "gpt-5.4-mini": Pricing(0.75, 4.50, 0.075, 0.75),
    "gpt-5.4-nano": Pricing(0.20, 1.25, 0.02, 0.20),
}


def pricing_for(model: str, table: Mapping[str, Pricing] = PRICING) -> Pricing:
    """The price of ``model``. An unknown model is an error: a guessed price is a wrong cap."""
    for key in sorted(table, key=len, reverse=True):
        if model.startswith(key) or key in model:
            return table[key]
    raise UnpricedModel(model, tuple(table))


def prompt_tokens(row: UsageRow) -> int:
    """The whole prompt of one call: fresh input + cache reads + cache writes."""
    return row.input_tokens + row.cached_input_tokens + row.cache_write_tokens


def call_cost(row: UsageRow, pricing: Pricing | None = None) -> float:
    """The USD cost of one usage row: fresh input, cache reads, cache writes, output."""
    price = (pricing or pricing_for(row.model)).for_prompt(prompt_tokens(row))
    return (
        row.input_tokens * price.input_per_mtok
        + row.cached_input_tokens * price.cache_read_per_mtok
        + row.cache_write_tokens * price.cache_write_per_mtok
        + row.output_tokens * price.output_per_mtok
    ) / 1_000_000


class PriceTableMeter:
    """Prices usage rows from `PRICING` plus any rows the composition root adds."""

    def __init__(self, extra: Mapping[str, Pricing] | None = None) -> None:
        self._table: dict[str, Pricing] = {**PRICING, **(extra or {})}
        self._free: set[str] = set()

    def declare_free(self, model: str) -> None:
        """Price ``model`` at $0: a server the climb's owner runs (the ``localai`` provider).
        Matched by exact id, never by prefix, so it cannot zero a hosted model's price."""
        self._free.add(model)

    def cost(self, rows: Sequence[UsageRow]) -> float:
        total = sum(
            call_cost(row, pricing_for(row.model, self._table))
            for row in rows
            if row.model not in self._free
        )
        return round(total, 6)
