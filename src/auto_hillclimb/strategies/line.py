"""The line: one arm an epoch from the incumbent, no control.

    v0 ─▶ v1 (kept) ─▶ v2 (not kept: epoch 3 starts from v1 again) ─▶ v3 (kept) ─▶ …

The arm is kept when it clears the keep rule against the incumbent (`strategies.keep`), so a
lead inside the noise is not kept. The published line loops reset the working tree on a loss;
here the loser stays in the ledger with its diff, and the next epoch is proposed from the same
incumbent, which is what a reset leaves behind.
"""

from __future__ import annotations

from collections.abc import Sequence

from auto_hillclimb.core.types import Attempt, EpochPlan, Pool, Selection
from auto_hillclimb.strategies.keep import KeepRule

__all__ = ["LineStrategy"]


class LineStrategy:
    def __init__(self, keep: KeepRule) -> None:
        self._keep = keep

    def plan(self, pool: Pool, epoch: int) -> EpochPlan:
        return EpochPlan(epoch=epoch, parent_id=pool.incumbent_id, arms=1, control=False)

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        return self._keep.select(pool, attempts, noise_reading)
