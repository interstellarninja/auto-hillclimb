"""The search strategy a climb declares (`Climb.topology`), built the same way for a climb that
runs and for a replay of one."""

from __future__ import annotations

from collections.abc import Mapping

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import SearchStrategy
from auto_hillclimb.core.types import Climb
from auto_hillclimb.strategies.archive import ArchiveStrategy
from auto_hillclimb.strategies.frontier import FrontierStrategy
from auto_hillclimb.strategies.keep import KeepRule
from auto_hillclimb.strategies.line import LineStrategy
from auto_hillclimb.strategies.race import RaceStrategy

__all__ = ["strategy_for"]


def strategy_for(
    climb: Climb, *, groups: Mapping[str, str] | None = None, margin: float | None = None
) -> SearchStrategy:
    """The strategy for ``climb``'s topology. ``groups``: case id to group, when the climb
    groups its cases. ``margin``: the verifier margin to apply; None, the climb's own."""
    raised = climb.verifier_margin() if margin is None else margin
    keep = KeepRule(
        min_effect=climb.min_effect,
        comparison_slots=climb.comparison_slots,
        aggregate=climb.aggregate,
        groups=groups,
        margin=raised,
        thresholds=climb.thresholds,
        win_rule=climb.win_rule,
        route=climb.route,
    )
    if climb.topology == "line":
        if climb.arms_per_epoch != 1 or climb.control:
            raise ClimbRefused(
                "a line runs one arm an epoch and no control: declare arms_per_epoch: 1 and "
                "control: false"
            )
        return LineStrategy(keep)
    if climb.topology == "archive":
        return ArchiveStrategy(
            keep, arms_per_epoch=climb.arms_per_epoch, control=climb.control, seed=climb.id
        )
    if climb.topology == "frontier":
        return FrontierStrategy(
            keep,
            arms_per_epoch=climb.arms_per_epoch,
            control=climb.control,
            seed=climb.id,
            aggregate=climb.aggregate,
        )
    if climb.topology == "race":
        return RaceStrategy(
            arms_per_epoch=climb.arms_per_epoch,
            min_effect=climb.min_effect,
            control=climb.control,
            comparison_slots=climb.comparison_slots,
            aggregate=climb.aggregate,
            groups=groups,
            margin=raised,
            thresholds=climb.thresholds,
            win_rule=climb.win_rule,
            route=climb.route,
        )
    raise ClimbRefused(f"the {climb.topology!r} topology is not built")
