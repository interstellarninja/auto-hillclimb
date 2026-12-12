"""The frontier: the arms best on at least one case; each epoch's parent is drawn from them.

    case:      c1   c2   c3
    a1         0.9  0.2  0.5   on the front of c1 and c3
    a2         0.4  0.8  0.5   on the front of c2 and c3
    a3         0.3  0.3  0.4   on no front

    front(c)   the workable arms whose score on c is the top score on c
    pruned     arms taken out, lowest mean first, while every front they are on keeps another
    weight(a)  the number of pruned fronts a is on; parent ~ weight, drawn with the climb's id
               and epoch

This is GEPA's parent choice over its per-case Pareto front (MIT). Above, a3 is on no front;
a1 and a2 each hold a front alone, so neither is pruned, and each is drawn with weight 2. An
arm whose every front is shared with arms that stay is pruned from all of them: another arm
already covers each case it is best on.

The front decides parents only. The epoch's arms are compared with the incumbent by the keep
rule (`strategies.keep`); its winner becomes the incumbent and is the arm the held-out set
confirms or not. An epoch whose parent is not the incumbent runs no control.
"""

from __future__ import annotations

from collections.abc import Sequence

from auto_hillclimb.core.aggregate import Aggregate, case_scores
from auto_hillclimb.core.types import Attempt, EpochPlan, Pool, Selection
from auto_hillclimb.strategies.keep import KeepRule
from auto_hillclimb.strategies.sampling import epoch_rng, parents

__all__ = ["FrontierStrategy"]

_EPSILON = 1e-9


class FrontierStrategy:
    def __init__(
        self,
        keep: KeepRule,
        *,
        arms_per_epoch: int,
        control: bool,
        seed: str,
        aggregate: Aggregate = "mean",
    ) -> None:
        self._keep = keep
        self._arms_per_epoch = arms_per_epoch
        self._control = control
        self._seed = seed
        self._aggregate: Aggregate = aggregate

    def fronts(self, pool: Pool) -> dict[str, frozenset[str]]:
        """Case id to the workable arms with the top score on it, after pruning."""
        workable = parents(pool, self._keep)
        scores = {a.arm_id: case_scores(a.case_results, self._aggregate) for a in workable}
        cases = sorted({case for by_case in scores.values() for case in by_case})
        fronts: dict[str, set[str]] = {}
        for case in cases:
            top = max(by_case[case] for by_case in scores.values() if case in by_case)
            fronts[case] = {
                arm for arm, by_case in scores.items() if by_case.get(case, -1.0) >= top - _EPSILON
            }
        means = {a.arm_id: a.mean_reward or 0.0 for a in workable}
        for arm in sorted(means, key=lambda a: (means[a], a)):
            held = [case for case, front in fronts.items() if arm in front]
            if held and all(len(fronts[case]) > 1 for case in held):
                for case in held:
                    fronts[case].discard(arm)
        return {case: frozenset(front) for case, front in fronts.items()}

    def weights(self, pool: Pool) -> dict[str, int]:
        """Each arm on the front to the number of cases it is on, in arm id order."""
        counts: dict[str, int] = {}
        for front in self.fronts(pool).values():
            for arm in front:
                counts[arm] = counts.get(arm, 0) + 1
        return dict(sorted(counts.items()))

    def plan(self, pool: Pool, epoch: int) -> EpochPlan:
        weights = self.weights(pool)
        parent = (
            epoch_rng(self._seed, epoch).choices(list(weights), list(weights.values()))[0]
            if weights
            else pool.incumbent_id
        )
        return EpochPlan(
            epoch=epoch,
            parent_id=parent,
            arms=self._arms_per_epoch,
            control=self._control and parent == pool.incumbent_id,
        )

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        return self._keep.select(pool, attempts, noise_reading)
