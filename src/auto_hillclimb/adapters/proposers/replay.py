"""The owner's own arms: written ahead of the climb, they join the race like any proposal.

    <arms_path>/<name>/tree/...        the surface files this arm changes or adds, whole
    <arms_path>/<name>/manifest.json   {"changes": "...", "provenance": "..."}

Round 1 lays each arm, in name order, over one slot of the working copy. Nothing is trusted
because the owner wrote it: the engine diffs and checks these arms as it does any other, and
the target runs its own check of each. A later round proposes nothing. No model is called.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb, ProposerBrief, ProposerResult

__all__ = ["ReplayProposer", "create"]


class ReplayProposer:
    def __init__(self, arms_path: Path) -> None:
        self._arms_path = arms_path

    def arms(self) -> tuple[Path, ...]:
        return tuple(
            sorted(p for p in self._arms_path.iterdir() if p.is_dir() and not p.is_symlink())
        )

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        if brief.round != 1:
            return ProposerResult(cost_usd=0.0)
        arms = self.arms()
        if len(arms) > n:
            raise ProposerError(
                f"{self._arms_path} holds {len(arms)} arms and the round has {n} slot(s)"
            )
        filled: list[str] = []
        for slot, arm in zip(brief.slots[:n], arms, strict=False):
            folder = workcopy / "arms" / slot
            tree = arm / "tree"
            for path in sorted(p for p in tree.rglob("*") if p.is_file() and not p.is_symlink()):
                target = folder / "tree" / path.relative_to(tree)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            manifest = arm / "manifest.json"
            if manifest.is_file() and not manifest.is_symlink():
                shutil.copyfile(manifest, folder / "manifest.json")
            filled.append(slot)
        return ProposerResult(slots=tuple(filled), cost_usd=0.0)


def create(climb: Climb, meter: Meter) -> ReplayProposer:
    """``proposer: replay``, with ``proposer_options: {arms_path: <folder>}``."""
    options = climb.proposer_options
    refuse_unknown(options, ("arms_path",), "proposer_options for replay")
    arms_path = options.get("arms_path")
    if not isinstance(arms_path, str) or not Path(arms_path).is_dir():
        raise ClimbRefused(f"proposer_options.arms_path is not a folder: {arms_path}")
    return ReplayProposer(Path(arms_path))
