"""How an arm's cells become one score, and the same score per group of cases.

    mean         per case, the mean reward over its trials; then the mean over cases
    pass_hat_k   per case, the lowest reward over its trials (with pass-or-fail rewards: 1
                 only when every trial passed); then the mean over cases. With k trials
                 this is pass^k, the share of cases the arm gets right every time

``single_run`` is the mean over every cell (pass@1 with pass-or-fail rewards), reported beside
pass^k. A case whose trials include an unscored cell (reward None) counts on the cells it has.
Groups are the cases a benchmark puts together under one value of a case metadata key (a
rule, a skill, a route): `group_scores` is the arm's score per group.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from statistics import mean
from typing import Literal

from auto_hillclimb.core.types import CaseResult

__all__ = ["Aggregate", "aggregate_reward", "group_scores", "single_run"]

Aggregate = Literal["mean", "pass_hat_k"]


def _by_case(results: Iterable[CaseResult]) -> dict[str, list[float]]:
    by_case: dict[str, list[float]] = {}
    for result in results:
        if result.reward is not None:
            by_case.setdefault(result.case_id, []).append(result.reward)
    return by_case


def aggregate_reward(results: Iterable[CaseResult], how: Aggregate = "mean") -> float | None:
    """The arm's score over ``results``; None when no cell has a reward."""
    by_case = _by_case(results)
    if not by_case:
        return None
    per_case = min if how == "pass_hat_k" else mean
    return mean(per_case(rewards) for rewards in by_case.values())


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
