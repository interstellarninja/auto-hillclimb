"""Failure routing: each failed case to the cheapest fix, before the proposer sees it.

    failed case ─▶ declared criteria map to one route other than harness? ─▶ that route
                ─▶ every cell of >= defect_min_arms arms failed, the same way? ─▶ case_defect
                ─▶ every cell of >= train_min_arms arms failed, in different ways, and no
                   arm scored it above the base? ─▶ train
                ─▶ a declared classifier names a route? ─▶ that route
                ─▶ else harness (another cell passed it, or too few arms to tell)

A cell failed when it was scored and its reward is below `fail_below` (one by default). Neither
case_defect nor train is called on fewer than `min_cells` scored cells. "The same way" is the
same set of failed criteria and failed hard gates; a judge's wording is not compared. The base arm's
repeat and each epoch's control repeat an arm already counted, so they add cells and no arm.
Unscored cells (crashed, timed out, inconclusive) are not failures of the case: a crash is the
loop's or the target's, and an inconclusive cell is the judge's.

`rollout_records` turns the cells of training candidates into plain JSON lines a training
environment can load: a prompt and a completion as chat messages, the reward, and an info
mapping with where the record came from.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    CaseResult,
    CellKey,
    FailureRoute,
    FailureRouting,
    FailureSlice,
    Lever,
    RoutedCase,
)

__all__ = [
    "failed",
    "failed_criteria",
    "render_procedure_domain",
    "render_slices",
    "render_slot_aims",
    "rollout_records",
    "route_failures",
    "slice_failures",
    "undecided",
]

_EPSILON = 1e-9


def failed(cell: CaseResult, below: float = 1.0) -> bool:
    return cell.status == "scored" and cell.reward is not None and cell.reward < below - _EPSILON


def _arm(arm_id: str) -> str | None:
    """The arm a cell counts for; None for a control, which repeats an arm already counted."""
    if arm_id == BASE_REPEAT_ARM_ID:
        return BASE_ARM_ID
    if arm_id.endswith("-control"):
        return None
    return arm_id


def failed_criteria(cell: CaseResult) -> tuple[str, ...]:
    """The criteria a cell did not pass and the hard gates it failed (``gate:<name>``)."""
    return _signature(cell)


def _signature(cell: CaseResult) -> tuple[str, ...]:
    return (
        *sorted({c.id for c in cell.criteria if c.verdict != "pass"}),
        *sorted(f"gate:{name}" for name, ok in cell.gates.items() if not ok),
    )


def _moved(cells: Sequence[CaseResult]) -> bool:
    """Whether any arm scored the case above the base's best: an arm made progress on it."""
    base = [c.reward for c in cells if _arm(c.arm_id) == BASE_ARM_ID and c.reward is not None]
    others = [c.reward for c in cells if _arm(c.arm_id) not in (None, BASE_ARM_ID)]
    if not base:
        return True
    return any(r is not None and r > max(base) + _EPSILON for r in others)


def _route(
    case_id: str,
    cells: Sequence[CaseResult],
    routing: FailureRouting,
    classified: Mapping[str, FailureRoute],
) -> RoutedCase | None:
    bad = [c for c in cells if failed(c, routing.fail_below)]
    if not bad:
        return None
    arms = tuple(sorted({a for c in cells if (a := _arm(c.arm_id)) is not None}))
    base = BASE_ARM_ID in arms

    def routed(route: FailureRoute, signal: str, reason: str) -> RoutedCase:
        return RoutedCase.model_validate(
            {
                "case_id": case_id,
                "route": route,
                "signal": signal,
                "reason": reason,
                "arms": arms,
                "failed_cells": len(bad),
                "cells": len(cells),
                "levers": levers if route == "harness" else (),
            }
        )

    # A criterion declared as harness (a summary such as ``task``) neither routes nor blocks.
    names = sorted({n for c in bad for n in _signature(c)})
    levers = _fact_levers(bad, routing) or tuple(
        sorted({routing.levers[n] for n in names if n in routing.levers})
    )
    weighed = [n for n in names if routing.criteria.get(n) != "harness"]
    mapped = {routing.criteria.get(n) for n in weighed}
    if weighed and len(mapped) == 1 and (route := next(iter(mapped))) is not None:
        declared = weighed
        return routed(
            route,
            "declared_criteria",
            f"the failed criteria are declared as {route}: {', '.join(declared)}",
        )
    every = len(bad) == len(cells)
    enough = len(cells) >= routing.min_cells
    signatures = {_signature(c) for c in bad}
    where = f"every cell of {len(arms)} arms{', the base among them,' if base else ''}"
    if every and enough and len(signatures) == 1 and len(arms) >= routing.defect_min_arms:
        return routed(
            "case_defect",
            "same_failure_on_every_arm",
            f"{where} failed the same criteria: {', '.join(next(iter(signatures)))}",
        )
    if (
        every
        and enough
        and len(signatures) > 1
        and len(arms) >= routing.train_min_arms
        and not _moved(cells)
    ):
        return routed(
            "train",
            "fails_on_every_arm",
            f"{where} failed, on different criteria, and no arm scored above the base on it",
        )
    if case_id in classified:
        return routed(
            classified[case_id], "classifier", f"the classifier routed it to {classified[case_id]}"
        )
    if every and enough and len(arms) >= routing.train_min_arms and len(signatures) > 1:
        return routed(
            "harness",
            "arm_progressed",
            f"{where} failed, and an arm scored above the base on it: an arm is closing it",
        )
    if every:
        return routed(
            "harness",
            "too_few_runs",
            f"failed every cell, {len(cells)} on {len(arms)} arm(s): too few to tell a defect "
            "or a training candidate from a gap an arm can close",
        )
    return routed(
        "harness",
        "passed_elsewhere",
        f"failed {len(bad)} of {len(cells)} cells; passed on another cell",
    )


def _fact_value(value: JsonValue) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def _fact_levers(bad: Sequence[CaseResult], routing: FailureRouting) -> tuple[Lever, ...]:
    """The levers a failed cell's facts name (``fact:<name>=<value>`` keys). More specific
    than a criterion's: when any matches, the criterion-keyed levers are not added."""
    found: set[Lever] = set()
    for cell in bad:
        for name, value in cell.facts.items():
            lever = routing.levers.get(f"fact:{name}={_fact_value(value)}")
            if lever is not None:
                found.add(lever)
    return tuple(sorted(found))


def undecided(cells: Sequence[CaseResult], routing: FailureRouting) -> tuple[str, ...]:
    """The failed cases no deterministic signal routes: what a classifier is asked about."""
    return tuple(
        r.case_id
        for r in route_failures(cells, routing)
        if r.signal in ("too_few_runs", "arm_progressed", "passed_elsewhere")
    )


def route_failures(
    cells: Sequence[CaseResult],
    routing: FailureRouting,
    classified: Mapping[str, FailureRoute] | None = None,
) -> tuple[RoutedCase, ...]:
    """Every case with a failed cell among ``cells``, routed, in case order. ``classified``:
    what a classifier said of the cases no deterministic signal decided."""
    by_case: dict[str, list[CaseResult]] = {}
    for cell in cells:
        if cell.status == "scored":
            by_case.setdefault(cell.case_id, []).append(cell)
    out = (_route(case, by_case[case], routing, classified or {}) for case in sorted(by_case))
    return tuple(r for r in out if r is not None)


def rollout_records(
    cells: Sequence[CaseResult],
    *,
    prompts: Mapping[str, str],
    outputs: Mapping[CellKey, str],
    climb_id: str,
    routed: Mapping[str, str],
) -> list[dict[str, JsonValue]]:
    """One record per scored cell of the cases in ``routed`` (case id to the signal that
    routed it): ``{prompt, completion, reward, info}``, chat messages for the first two."""
    records: list[dict[str, JsonValue]] = []
    for cell in cells:
        if cell.case_id not in routed or cell.status != "scored" or cell.reward is None:
            continue
        info: dict[str, JsonValue] = {
            "climb_id": climb_id,
            "case_id": cell.case_id,
            "arm_id": cell.arm_id,
            "trial": cell.trial,
            "split": cell.split,
            "failed_criteria": list(_signature(cell)),
            "signal": routed[cell.case_id],
        }
        records.append(
            {
                "prompt": [{"role": "user", "content": prompts.get(cell.case_id, "")}],
                "completion": [{"role": "assistant", "content": outputs.get(cell.key, "")}],
                "reward": cell.reward,
                "info": info,
            }
        )
    return records


def _values(raw: JsonValue) -> list[str]:
    values = raw if isinstance(raw, list) else [raw]
    return [str(v) for v in values if isinstance(v, str | int | float | bool) and str(v)]


def slice_failures(
    routed: Sequence[RoutedCase],
    cells: Sequence[CaseResult],
    metadata: Mapping[str, Mapping[str, JsonValue]],
    slice_by: Sequence[str],
) -> tuple[FailureSlice, ...]:
    """The cases routed to ``harness``, grouped by each key of ``slice_by`` in their metadata:
    largest share of the misses first, then by key and value. A case without the key is in
    no slice of it."""
    harness = {r.case_id: r for r in routed if r.route == "harness"}
    if not harness:
        return ()
    scored = {c.case_id for c in cells if c.status == "scored"}
    out: list[FailureSlice] = []
    for key in slice_by:
        members: dict[str, set[str]] = {}
        for case_id in scored:
            for value in _values(metadata.get(case_id, {}).get(key)):
                members.setdefault(value, set()).add(case_id)
        for value, cases in members.items():
            failed = tuple(sorted(cases & harness.keys()))
            if not failed:
                continue
            levers: set[Lever] = {lever for c in failed for lever in harness[c].levers}
            out.append(
                FailureSlice(
                    key=key,
                    value=value,
                    failed=failed,
                    cases=len(cases),
                    share=len(failed) / len(harness),
                    levers=tuple(sorted(levers)),
                )
            )
    return tuple(sorted(out, key=lambda s: (-s.share, slice_by.index(s.key), s.value)))


def render_slices(slices: Sequence[FailureSlice]) -> str:
    """``feedback/slices.md``: one line per slice."""
    total = len({c for s in slices for c in s.failed})
    lines = [
        "# Where the misses an arm can fix fall",
        "",
        f"{total} failed cases. Each line: a case key and value, the failed cases with it, and "
        "the levers their failed criteria are declared to move.",
        "",
    ]
    for s in slices:
        levers = f". Levers: {', '.join(s.levers)}" if s.levers else ""
        lines.append(
            f"- {s.key} = {s.value}: {len(s.failed)} of {s.cases} cases failed "
            f"({s.share:.0%} of the misses): {', '.join(s.failed)}{levers}"
        )
    return "\n".join(lines) + "\n"


def render_slot_aims(slices: Sequence[FailureSlice], slots: Sequence[str]) -> str:
    """``feedback/slots.md``: slot ``a1`` aims at the largest slice, ``a2`` the next, and so
    on; a slot past the last slice is free."""
    lines = [
        "# One slice of the misses per slot",
        "",
        "Each slot aims its arm at one slice, largest first. Every arm is still scored on every "
        "case.",
        "",
    ]
    for i, slot in enumerate(slots):
        if i < len(slices):
            s = slices[i]
            levers = f". Levers: {', '.join(s.levers)}" if s.levers else ""
            lines.append(
                f"- {slot}: {s.key} = {s.value}: {len(s.failed)} of {s.cases} cases failed "
                f"({s.share:.0%} of the misses): {', '.join(s.failed)}{levers}"
            )
        else:
            lines.append(f"- {slot}: no slice left; aim it where the evidence points")
    return "\n".join(lines) + "\n"


_PROCEDURE = (
    "procedure: change how the agent works: the order of its steps, when and how it uses its "
    "tools, how it checks its own work, when it stops. Leave what it knows as it is."
)
_DOMAIN = (
    "domain: change what the agent knows: the facts, rules, definitions and worked examples "
    "of the subject. Leave how it works as it is."
)


def render_procedure_domain(slots: Sequence[str], epoch: int) -> str:
    """``feedback/slots.md`` for ``slots_from: procedure_domain``: ``a1`` aims at procedure,
    ``a2`` at domain, and so on in turn. An epoch of one slot takes the aims in turn by epoch
    instead (procedure in epoch 1), so a line climb tries both."""
    lines = [
        "# One aim per slot: procedure or domain",
        "",
        "Each slot changes one side of the harness, so a win names which side did the work. "
        "Every arm is still scored on every case.",
        "",
    ]
    for i, slot in enumerate(slots):
        turn = epoch - 1 if len(slots) == 1 else i
        lines.append(f"- {slot}: {_DOMAIN if turn % 2 else _PROCEDURE}")
    return "\n".join(lines) + "\n"
