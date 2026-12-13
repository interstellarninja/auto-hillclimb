"""Thresholds declared before a climb runs, read on an arm's scored cells.

    criterion:<id>   the share of scored cells carrying the criterion that passed it
    gate:<name>      the share of scored cells carrying the gate that failed it (an unsafe rate)
    fact:<name>      the mean over scored cells reporting it of a number or a yes-or-no fact

Unscored cells (crashed, timed out, inconclusive) are left out, as they are of the reward. A
metric no scored cell carries is not measured, and its threshold is not met.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from auto_hillclimb.core.routes import floor_fell
from auto_hillclimb.core.types import Attempt, CaseResult, Climb, Threshold, ThresholdResult

__all__ = [
    "CONFIRMED",
    "ENDED_AFTER_BASELINE",
    "UNCONFIRMED",
    "all_met",
    "check_thresholds",
    "hard_misses",
    "held_out_verdict",
    "measure",
    "misses",
    "winner_reason",
]

_EPSILON = 1e-9

#: The terminal reason of a winner the held-out set confirmed, or of one kept before the
#: held-out check had its own reason.
CONFIRMED = "a winner cleared the noise reading"
#: The terminal reason of a winner no held-out case could confirm: the climb declares none, or
#: its ``case_ids`` keep none of them. Such a winner is never released.
UNCONFIRMED = "a winner cleared the noise reading; unconfirmed: no held-out cases"
#: The reason of a climb ended before its first epoch (``last-epoch 0``, at a pause after the
#: baseline): no proposer call was made and no held-out cell scored.
ENDED_AFTER_BASELINE = "no epoch ran: the climb was ended after the baseline (last-epoch 0)"


def winner_reason(held_out: bool) -> str:
    """The terminal reason of a climb that ended with a winner: ``held_out``, whether the
    climb scored any held-out case."""
    return CONFIRMED if held_out else UNCONFIRMED


def measure(metric: str, cells: Iterable[CaseResult]) -> float | None:
    kind, _, name = metric.partition(":")
    values: list[float] = []
    for cell in cells:
        if cell.status != "scored":
            continue
        if kind == "criterion":
            verdicts = [c.verdict for c in cell.criteria if c.id == name]
            values += [1.0 if v == "pass" else 0.0 for v in verdicts]
        elif kind == "gate" and name in cell.gates:
            values.append(0.0 if cell.gates[name] else 1.0)
        elif kind == "fact" and name in cell.facts:
            fact = cell.facts[name]
            if isinstance(fact, bool | int | float):
                values.append(float(fact))
    return sum(values) / len(values) if values else None


def _met(threshold: Threshold, measured: float | None) -> bool:
    if measured is None:
        return False
    if threshold.op == ">=":
        return measured >= threshold.value - _EPSILON
    return measured <= threshold.value + _EPSILON


def check_thresholds(
    thresholds: Sequence[Threshold], cells: Sequence[CaseResult]
) -> tuple[ThresholdResult, ...]:
    out: list[ThresholdResult] = []
    for threshold in thresholds:
        measured = measure(threshold.metric, cells)
        out.append(
            ThresholdResult(
                **threshold.model_dump(), measured=measured, met=_met(threshold, measured)
            )
        )
    return tuple(out)


def _shown(result: ThresholdResult) -> str:
    measured = "not measured" if result.measured is None else f"{result.measured:.4f}"
    return f"{result.metric} {measured} {result.op} {result.value:.4f}"


def hard_misses(results: Sequence[ThresholdResult]) -> str:
    """The hard thresholds missed, as one line; empty when none was."""
    return ", ".join(_shown(r) for r in results if r.hard and not r.met)


def all_met(results: Sequence[ThresholdResult]) -> bool:
    return all(r.met for r in results)


def misses(results: Sequence[ThresholdResult]) -> str:
    return ", ".join(_shown(r) for r in results if not r.met)


def held_out_verdict(winner_id: str, base: Attempt, won: Attempt, climb: Climb) -> str:
    """Why the held-out set does not confirm ``winner_id``; empty when it does. Unless the win
    rule is only to reach the thresholds, the winner must beat the base there; unless it is only to
    beat the base, its held-out cells must reach every threshold. A hard threshold is read
    there whatever the win rule."""
    if climb.win_rule != "reach_thresholds" and not (
        base.status == "scored"
        and won.status == "scored"
        and base.mean_reward is not None
        and won.mean_reward is not None
        and won.mean_reward > base.mean_reward + _EPSILON
    ):
        scores = (
            f"{won.mean_reward:.4f} against {base.mean_reward:.4f}"
            if won.mean_reward is not None and base.mean_reward is not None
            else f"{won.status} against {base.status}"
        )
        return (
            f"{winner_id} cleared the noise reading and did not beat the base on the held-out "
            f"set ({scores}), so it is not the winner"
        )
    fell = floor_fell(won.case_results, base.case_results, climb.route, climb.aggregate)
    if fell:
        return (
            f"{winner_id} cleared the noise reading and fell below the base on the held-out "
            f"floor: {', '.join(fell)}, so it is not the winner"
        )
    results = check_thresholds(climb.thresholds, won.case_results)
    missed = hard_misses(results) if climb.win_rule == "beat_incumbent" else misses(results)
    if missed:
        return (
            f"{winner_id} cleared the noise reading and its held-out cells miss a threshold: "
            f"{missed}, so it is not the winner"
        )
    return ""
