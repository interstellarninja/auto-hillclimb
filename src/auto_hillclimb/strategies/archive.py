"""The archive: every workable arm stays a possible parent; each epoch's parent is drawn from
all of them.

        base                  weight(a) = s(a) · h(a)
       /  |  \\               s(a) = 1 / (1 + exp(-10 · (score(a) - 0.5)))
     a1   a2   a3             h(a) = 1 / (1 + children(a))
    / \\        |
  a4   a5      a6             parent ~ weight / Σ weight, drawn with the climb's id and epoch

The weight is the Darwin Gödel Machine's parent choice (``score_child_prop``): it rises with
the arm's score and falls with how many of its children reached the full run, so a weaker
arm can still lead to a later win. ``score`` is the arm's full-stage score in [0, 1].

The archive decides parents only. The epoch's arms are compared with the incumbent by the
keep rule (`strategies.keep`); its winner becomes the incumbent and is the arm the held-out set
confirms or not. An epoch whose parent is not the incumbent runs no control: the control is a
rerun of the incumbent beside its challengers.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from auto_hillclimb.core.types import Attempt, EpochPlan, Pool, Selection
from auto_hillclimb.strategies.keep import KeepRule
from auto_hillclimb.strategies.sampling import epoch_rng, parents

__all__ = ["ArchiveStrategy"]

#: The slope and midpoint of the score's sigmoid.
_SLOPE = 10.0
_MIDPOINT = 0.5


class ArchiveStrategy:
    def __init__(self, keep: KeepRule, *, arms_per_epoch: int, control: bool, seed: str) -> None:
        self._keep = keep
        self._arms_per_epoch = arms_per_epoch
        self._control = control
        self._seed = seed

    def weights(self, pool: Pool) -> dict[str, float]:
        """Each possible parent's weight, unnormalised, in pool order."""
        children: dict[str, int] = {}
        for arm in pool.arms:
            if arm.kind == "candidate" and arm.parent_id is not None:
                children[arm.parent_id] = children.get(arm.parent_id, 0) + 1
        out: dict[str, float] = {}
        for attempt in parents(pool, self._keep):
            assert attempt.mean_reward is not None
            score = 1.0 / (1.0 + math.exp(-_SLOPE * (attempt.mean_reward - _MIDPOINT)))
            out[attempt.arm_id] = score / (1 + children.get(attempt.arm_id, 0))
        return out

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
