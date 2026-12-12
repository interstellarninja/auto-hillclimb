"""The race: several arms from one base plus a control.

    base ─┬─ control (no change)
          ├─ arm A
          └─ arm B        winner = the keep rule's pick (`strategies.keep`): the best arm whose
                                   lead over base exceeds the noise reading and is at least the
                                   declared minimum effect, else none; each bar raised by the
                                   verifier's margin

The base is the incumbent: the winner of the last epoch that had one. Losers stay in the pool.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from auto_hillclimb.core.aggregate import Aggregate
from auto_hillclimb.core.types import (
    Attempt,
    EpochPlan,
    Pool,
    Route,
    Selection,
    Threshold,
    WinRule,
)
from auto_hillclimb.strategies.keep import KeepRule

__all__ = ["RaceStrategy"]


class RaceStrategy:
    def __init__(
        self,
        *,
        arms_per_epoch: int,
        min_effect: float = 0.0,
        control: bool = True,
        comparison_slots: Sequence[str] = (),
        resamples: int = 2000,
        confidence: float = 0.95,
        seed: int = 0,
        aggregate: Aggregate = "mean",
        groups: Mapping[str, str] | None = None,
        margin: float = 0.0,
        thresholds: Sequence[Threshold] = (),
        win_rule: WinRule = "beat_incumbent",
        route: Route | None = None,
    ) -> None:
        """The keep rule's arguments are `KeepRule`'s."""
        self._arms_per_epoch = arms_per_epoch
        self._control = control
        self._keep = KeepRule(
            min_effect=min_effect,
            comparison_slots=comparison_slots,
            resamples=resamples,
            confidence=confidence,
            seed=seed,
            aggregate=aggregate,
            groups=groups,
            margin=margin,
            thresholds=thresholds,
            win_rule=win_rule,
            route=route,
        )

    def plan(self, pool: Pool, epoch: int) -> EpochPlan:
        return EpochPlan(
            epoch=epoch,
            parent_id=pool.incumbent_id,
            arms=self._arms_per_epoch,
            control=self._control,
        )

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        return self._keep.select(pool, attempts, noise_reading)
