"""Tokens to dollars from a stated price table, for a target or judge that reports no cost."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from auto_hillclimb.core.errors import UnpricedModel
from auto_hillclimb.core.types import UsageRow

__all__ = ["PRICING", "PriceTableMeter", "Pricing", "call_cost", "pricing_for", "prompt_tokens"]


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


#: Price by model id; a row's ``model`` matches the longest id it starts with or contains.
#: Columns: base input, output, cache hits, five-minute cache writes, in USD per million
#: tokens. Source for every row: Anthropic's published model pricing table,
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

    def cost(self, rows: Sequence[UsageRow]) -> float:
        total = sum(call_cost(row, pricing_for(row.model, self._table)) for row in rows)
        return round(total, 6)
