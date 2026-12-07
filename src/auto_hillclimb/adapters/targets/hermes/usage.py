"""What the driver reports about a run, read into usage rows and facts. Pure functions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import JsonValue

from auto_hillclimb.core.types import UsageRow

__all__ = ["budget_facts", "call_row", "count", "per_call", "totals"]


def count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def totals(rows: Sequence[UsageRow]) -> dict[str, JsonValue]:
    return {
        "input_tokens": sum(r.input_tokens for r in rows),
        "output_tokens": sum(r.output_tokens for r in rows),
        "cache_read_tokens": sum(r.cached_input_tokens for r in rows),
        "cache_write_tokens": sum(r.cache_write_tokens for r in rows),
    }


def call_row(model: str, call: Mapping[str, Any]) -> UsageRow:
    """One model call's tokens, as the driver read them off the response."""
    return UsageRow(
        model=model,
        input_tokens=count(call.get("input_tokens")),
        output_tokens=count(call.get("output_tokens")),
        cached_input_tokens=count(call.get("cache_read_tokens")),
        cache_write_tokens=count(call.get("cache_write_tokens")),
    )


def per_call(calls: object, stored: Sequence[UsageRow]) -> tuple[UsageRow, ...]:
    """One usage row per model call, from what the driver read off each response. Used only
    when there is one model and the calls account for at least its totals; otherwise empty,
    and the totals stand. The calls can come to more than the totals: hermes's store does
    not count the summary call it makes when the iteration budget runs out."""
    if not isinstance(calls, list) or not calls or len(stored) != 1:
        return ()
    rows = tuple(call_row(stored[0].model, call) for call in calls if isinstance(call, dict))
    seen, kept = totals(rows), totals(stored)
    return rows if all(count(seen[key]) >= count(kept[key]) for key in kept) else ()


def budget_facts(budget: Mapping[str, Any], max_turns: int) -> dict[str, JsonValue]:
    """The driver's reading of the iteration budget, as facts of the run. Empty when the
    driver said nothing (it was stopped before the turn ended)."""
    if not budget:
        return {}
    tools = budget.get("final_call_tools")
    by_call = budget.get("tools_by_call")
    facts: dict[str, JsonValue] = {
        "iterations": count(budget.get("iterations")),
        "max_turns": max_turns,
        "budget_reached": bool(budget.get("budget_reached")),
        "notice_shown": bool(budget.get("notice_shown")),
        "final_call": bool(budget.get("final_call")),
        "final_call_tools": [str(t) for t in tools] if isinstance(tools, list) else [],
        "first_write": count(budget.get("first_write_call")) or None,
    }
    if isinstance(by_call, list):
        facts["tool_calls"] = sum(len(names) for names in by_call if isinstance(names, list))
    if "time_notice_shown" in budget:
        facts["time_notice_shown"] = bool(budget.get("time_notice_shown"))
    return facts
