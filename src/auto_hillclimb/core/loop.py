"""A target's own loop, run in mode ``auto``: the model calls it makes inside one cell.

A target that runs its loop through the choke point (`core.ports.LoopRunner`) asks for each
model call it makes, top-level or nested (a sub-agent, a recursive call on a slice of the
context), with a `NestedRequest`, and gets a `NestedReply` back or `LoopStopped`. Each one
is recorded as a `NestedRecord`, one line of ``nested/<arm>/<case>/<trial>.jsonl``.

```
call 1 (depth 1) ── call 1.1 (depth 2) ── call 1.1.1 (depth 3)
                └── call 1.2 (depth 2)            fan-out of call 1: 2
call 2 (depth 1)                                  nested_calls: 5
```
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from typing import Literal

from pydantic import Field, JsonValue

from auto_hillclimb.core.climb import Frozen
from auto_hillclimb.core.records import UsageRow

__all__ = [
    "LOOP_FACTS",
    "LoopCap",
    "NestedRecord",
    "NestedReply",
    "NestedRequest",
    "NestedStatus",
    "flat_loop_facts",
    "loop_facts",
    "request_hash",
]

#: The stock facts of a loop run in mode ``auto`` (`loop_facts`). A target's own facts never
#: take one of these names.
LOOP_FACTS = ("depth", "fan_out", "nested_calls", "nested_cost_usd", "stopped_at_cap")


#: What stopped a loop before it ended by itself: ``max_depth`` (a call nested deeper than
#: the budget allows), ``max_fan_out`` (more children of one call), ``max_steps`` (more model
#: calls in one run) or ``cell_ceiling`` (the next call could take the cell past its ceiling).
LoopCap = Literal["max_depth", "max_fan_out", "max_steps", "cell_ceiling"]

#: How one nested call ended: ``settled`` (it ran and its cost was settled), ``failed`` (the
#: call raised; it is charged what it reported, else what was reserved for it), ``refused``
#: (a cap stopped it before it started; it cost nothing) or ``replayed`` (an earlier attempt of
#: the same cell recorded it, and its recorded reply was given back; not made again, counted
#: at its recorded cost).
NestedStatus = Literal["settled", "failed", "refused", "replayed"]


def request_hash(body: JsonValue) -> str:
    """The identity of what a call asks: a hash over ``body`` (the messages, the model, the
    settings), so a replayed call is matched on what it asked as well as its id."""
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class NestedRequest(Frozen):
    """One model call a loop asks to make. ``parent_id`` None: a top-level call of the run
    (depth 1); else the call it was made from (its depth plus one). The engine computes the
    depth; the target never states it."""

    call_id: str = Field(min_length=1)
    parent_id: str | None = None
    model: str = Field(min_length=1)
    request_hash: str = Field(min_length=1)
    #: What the call may cost at most: reserved inside the cell's ceiling before it starts.
    estimate_usd: float = Field(ge=0.0)


class NestedReply(Frozen):
    """What a model call returned: its text, its usage rows, and its cost when the caller
    knows it (None: the meter prices ``usage``)."""

    text: str = ""
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = None


class NestedRecord(Frozen):
    """One nested call of one cell, as the choke point recorded it."""

    #: The cell's run of the loop this call belongs to: 1, then one more each time the cell
    #: is run again after a process died mid-cell.
    attempt: int = Field(ge=1)
    call_id: str
    parent_id: str | None = None
    depth: int = Field(ge=1)
    model: str
    request_hash: str
    status: NestedStatus
    reserved_usd: float = 0.0
    cost_usd: float = 0.0
    usage: tuple[UsageRow, ...] = ()
    #: The reply's text, kept so a replay can give it back.
    text: str = ""
    #: The cap that refused it (``refused`` only).
    stopped_by: LoopCap | None = None
    error: str | None = None


def loop_facts(records: Sequence[NestedRecord]) -> dict[str, JsonValue]:
    """The loop facts of one run, read from its nested call records (one attempt's), never
    from a model's account of it:

        depth            the deepest call made (a top-level call is 1; 0 with no call)
        fan_out          the most calls made from one call (0 with no nested call)
        nested_calls     model calls made: settled, failed or replayed
        nested_cost_usd  what they cost in this attempt
        stopped_at_cap   a cap or the cell's ceiling refused a call (`LoopCap`)
    """
    made = [r for r in records if r.status != "refused"]
    children: Counter[str] = Counter(r.parent_id for r in made if r.parent_id is not None)
    return {
        "depth": max((r.depth for r in made), default=0),
        "fan_out": max(children.values(), default=0),
        "nested_calls": len(made),
        "nested_cost_usd": round(sum(r.cost_usd for r in made), 6),
        "stopped_at_cap": any(r.status == "refused" for r in records),
    }


def flat_loop_facts(model_calls: int, cost_usd: float, stopped: bool) -> dict[str, JsonValue]:
    """The loop facts of a harness whose own loop makes its model calls one after another,
    none nested (depth 1, no fan-out), read from what the harness recorded of each call."""
    return {
        "depth": 1 if model_calls else 0,
        "fan_out": 0,
        "nested_calls": model_calls,
        "nested_cost_usd": round(cost_usd, 6),
        "stopped_at_cap": stopped,
    }
