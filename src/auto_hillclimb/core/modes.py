"""Run modes: which ones a target plays, and the refusal of a climb whose target does not
play its mode (`Climb.mode`, `core.ports.ModeCapable`)."""

from __future__ import annotations

from typing import Final, get_args

from auto_hillclimb.core.climb import Climb, RunMode
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Conversing, ModeCapable, TargetAdapter

__all__ = ["RUN_MODES", "refuse_mode", "target_modes"]

#: Every run mode, in the order they are listed.
RUN_MODES: Final[tuple[RunMode, ...]] = get_args(RunMode)


def target_modes(target: TargetAdapter) -> frozenset[RunMode]:
    """The modes ``target`` plays: what it names (`ModeCapable`), else ``workflow`` alone."""
    return target.modes() if isinstance(target, ModeCapable) else frozenset({"workflow"})


def refuse_mode(climb: Climb, target: TargetAdapter) -> None:
    """A `ClimbRefused` when ``target`` does not play the climb's mode."""
    modes = target_modes(target)
    if climb.mode not in modes:
        runs = ", ".join(mode for mode in RUN_MODES if mode in modes)
        raise ClimbRefused(f"target {climb.target} does not run mode {climb.mode}: it runs {runs}")
    if climb.mode == "interactive" and not isinstance(target, Conversing):
        raise ClimbRefused(
            f"target {climb.target} says it runs mode interactive and cannot hold a "
            "conversation (no `converse` method)"
        )
