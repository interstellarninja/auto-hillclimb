"""How an arm's cells become one score, and the same score per group of cases.

    mean         per case, the mean reward over its trials; then the mean over cases
    pass_hat_k   per case, the lowest reward over its trials (with pass-or-fail rewards: 1
                 only when every trial passed); then the mean over cases. With k trials
                 this is pass^k, the share of cases the arm gets right every time

``single_run`` is the mean over every cell (pass@1 with pass-or-fail rewards), reported beside
pass^k. A case whose trials include an unscored cell (reward None) counts on the cells it has.
Groups are the cases a benchmark puts together under one value of a case metadata key (a
rule, a skill, a route): `group_scores` is the arm's score per group.

The noise reading compares two identical runs case by case (`case_disagreement`): the mean over
the cases both scored of the difference between their two case scores. With pass-or-fail case
scores it is the share of cases that flipped. Two runs can have equal means while cases flip
in both directions, so the difference of the means would read zero where the runs disagree.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from statistics import mean
from typing import Literal

from auto_hillclimb.core.types import AttemptStatus, CaseResult

__all__ = [
    "Aggregate",
    "aggregate_reward",
    "case_disagreement",
    "case_scores",
    "cells_status",
    "group_scores",
    "single_run",
]

Aggregate = Literal["mean", "pass_hat_k"]


def _by_case(results: Iterable[CaseResult]) -> dict[str, list[float]]:
    by_case: dict[str, list[float]] = {}
    for result in results:
        if result.reward is not None:
            by_case.setdefault(result.case_id, []).append(result.reward)
    return by_case


def case_scores(results: Iterable[CaseResult], how: Aggregate = "mean") -> dict[str, float]:
    """Case id to the case's score over its trials: the mean, or the lowest for pass^k. A
    case with no rewarded cell is absent."""
    per_case = min if how == "pass_hat_k" else mean
    return {case: per_case(rewards) for case, rewards in _by_case(results).items()}


def aggregate_reward(results: Iterable[CaseResult], how: Aggregate = "mean") -> float | None:
    """The arm's score over ``results``; None when no cell has a reward."""
    scores = case_scores(results, how)
    return mean(scores.values()) if scores else None


def case_disagreement(
    first: Iterable[CaseResult], second: Iterable[CaseResult], how: Aggregate = "mean"
) -> float | None:
    """The mean, over the cases both runs scored, of the difference between their case
    scores; None when they share no case. Never less than the difference of their means."""
    a, b = case_scores(first, how), case_scores(second, how)
    shared = sorted(a.keys() & b.keys())
    if not shared:
        return None
    return mean(abs(a[case] - b[case]) for case in shared)


def single_run(results: Iterable[CaseResult]) -> float | None:
    """The mean reward over every scored cell: one run's expected score."""
    rewards = [r.reward for r in results if r.reward is not None]
    return mean(rewards) if rewards else None


def group_scores(
    results: Iterable[CaseResult], groups: Mapping[str, str], how: Aggregate = "mean"
) -> dict[str, float]:
    """The score per group, over the cells of the cases ``groups`` places (case id to group).
    A case not in ``groups`` is left out; a group with no scored cell is absent."""
    placed: dict[str, list[CaseResult]] = {}
    for result in results:
        group = groups.get(result.case_id)
        if group is not None:
            placed.setdefault(group, []).append(result)
    scores = {group: aggregate_reward(cells, how) for group, cells in placed.items()}
    return {group: score for group, score in sorted(scores.items()) if score is not None}


def cells_status(
    results: Sequence[CaseResult], max_inconclusive_share: float
) -> tuple[AttemptStatus, str]:
    """What an arm's cells at one stage, all of them run, make of it, and why: timed out or
    crashed when any cell did; crashed when more than ``max_inconclusive_share`` of them are
    inconclusive; else scored, with any inconclusive cells named."""

    def named(status: str) -> list[str]:
        return [f"{r.case_id}#{r.trial}" for r in results if r.status == status]

    if timed_out := named("timeout"):
        return "timeout", "timed out on " + ", ".join(timed_out)
    if crashed := named("crashed"):
        return "crashed", "crashed on " + ", ".join(crashed)
    unsure = named("inconclusive")
    if not unsure:
        return "scored", ""
    reason = f"inconclusive on {len(unsure)} of {len(results)} cells"
    if len(unsure) > max_inconclusive_share * len(results) + 1e-9:
        return (
            "crashed",
            f"{reason}, more than the declared share {max_inconclusive_share:.2f}: "
            + ", ".join(unsure),
        )
    return "scored", f"{reason}: " + ", ".join(unsure)
