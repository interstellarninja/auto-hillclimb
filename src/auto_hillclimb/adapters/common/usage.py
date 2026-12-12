"""Readers of what a harness says it spent, and the ceiling on what one case may spend.

count          a token count as a whole number; anything else (a bool, a negative, a float,
               text) is 0
camel_row      one model call's tokens in the shape several harnesses write
               (``input``, ``output``, ``cacheRead``, ``cacheWrite``) as a `UsageRow`
openai_row     one model call's tokens as OpenAI's API reports them (the Responses API's
               ``input_tokens`` or Chat Completions' ``prompt_tokens``) as a `UsageRow`
spent          whether a row has any token in it
content_text   the text of a message's content: a string, or the ``text`` blocks of a list
cost_ceiling   the lower of the engine's per-case limit and the target's own
over_ceiling   the watcher's answer once the rows read so far cost more than the ceiling
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Limits, UsageRow

__all__ = [
    "UsageRows",
    "camel_row",
    "content_text",
    "cost_ceiling",
    "count",
    "failed_usage",
    "openai_row",
    "over_ceiling",
    "spent",
    "totals",
]

UsageRows = Literal["per_call", "per_run"]


def count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def camel_row(model: str, usage: object, count: Callable[[object], int] = count) -> UsageRow:
    """``input`` is the fresh input only, as the provider reports it; cache reads and writes
    are separate."""
    tokens = usage if isinstance(usage, Mapping) else {}
    return UsageRow(
        model=model,
        input_tokens=count(tokens.get("input")),
        output_tokens=count(tokens.get("output")),
        cached_input_tokens=count(tokens.get("cacheRead")),
        cache_write_tokens=count(tokens.get("cacheWrite")),
    )


def _detail(usage: Mapping[str, object], section: str, key: str) -> int:
    details = usage.get(section)
    return count(details.get(key)) if isinstance(details, Mapping) else 0


def openai_row(model: str, usage: object) -> UsageRow:
    """OpenAI counts cached input and cache writes inside the input total, so the fresh input
    is the total less both; ours are separate. Reasoning tokens are inside the output total
    (``output_tokens_details.reasoning_tokens`` is a part of ``output_tokens``), so they are
    counted as output, once. Read from the Responses API's names, else Chat Completions'."""
    tokens: Mapping[str, object] = usage if isinstance(usage, Mapping) else {}
    responses = "input_tokens" in tokens or "output_tokens" in tokens
    total = count(tokens.get("input_tokens" if responses else "prompt_tokens"))
    output = count(tokens.get("output_tokens" if responses else "completion_tokens"))
    section = "input_tokens_details" if responses else "prompt_tokens_details"
    cached = _detail(tokens, section, "cached_tokens")
    written = _detail(tokens, section, "cache_write_tokens")
    return UsageRow(
        model=model,
        input_tokens=max(total - cached - written, 0),
        output_tokens=output,
        cached_input_tokens=cached,
        cache_write_tokens=written,
    )


def spent(row: UsageRow) -> bool:
    return (
        row.input_tokens + row.output_tokens + row.cached_input_tokens + row.cache_write_tokens > 0
    )


def content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        str(block.get("text", ""))
        for block in content
        if isinstance(block, Mapping) and block.get("type") == "text"
    )


def cost_ceiling(limits: Limits, own: float | None) -> float | None:
    ceilings = [c for c in (limits.max_cost_usd, own) if c is not None]
    return min(ceilings) if ceilings else None


def over_ceiling(
    meter: Meter, ceiling: float | None, rows: Callable[[], Sequence[UsageRow]]
) -> str:
    """``cost_ceiling: <spent> of <ceiling> USD`` once the rows read so far cost more than
    ``ceiling``; "" below it, or with no ceiling (then nothing is read)."""
    if ceiling is None:
        return ""
    cost = meter.cost(rows())
    return f"cost_ceiling: {cost:.4f} of {ceiling:.4f} USD" if cost > ceiling else ""


def totals(rows: Sequence[UsageRow]) -> dict[str, int]:
    return {
        "input_tokens": sum(r.input_tokens for r in rows),
        "output_tokens": sum(r.output_tokens for r in rows),
        "cache_read_tokens": sum(r.cached_input_tokens for r in rows),
        "cache_write_tokens": sum(r.cache_write_tokens for r in rows),
    }


def failed_usage(seen: Sequence[UsageRow]) -> tuple[UsageRow, ...] | None:
    """What a run that started and failed is charged with: the calls it was seen to make,
    priced; with none seen, None, and the cell is charged its reservation. The same rule on
    every target, whatever ended the run: a failure never costs less than what was seen, and
    a failure that shows nothing is not taken to have cost nothing. (A refusal before the
    child started is ``usage=()``: nothing ran.)"""
    return tuple(seen) if seen else None
