"""The operator proposer: each epoch is handed to the operator, a person or their coding agent
at the command line, instead of a sandboxed proposer (`Handover`).

At propose, the epoch's working copy (the same surface copy and evidence a sandboxed proposer
gets) is written once to ``<run>/operator/epoch-<n>/workcopy/`` and the climb pauses, with
nothing charged. The operator edits the slots there, writes each one's ``manifest.json``, and
hands them in (``auto-hillclimb propose <run_dir>``, which writes ``handed-in.json``). On the
next run each handed-in slot is laid into the epoch's fresh working copy, and the engine
diffs and checks it as it checks any proposal. No model is called and nothing is charged: the
operator's own work is outside the meter.

The operator can read the run directory, the evaluation included, so every arm it writes is
marked ``origin: operator``, a climb with this proposer needs held-out cases, and a winner
whose lineage holds such an arm is released only after a held-out confirmation.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.core.handover import HANDED_IN_FILE, WORKCOPY_DIR
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb, ProposerBrief, ProposerResult

__all__ = ["OperatorProposer", "create"]


def _copy(source: Path, dest: Path) -> None:
    """Copy ``source`` to ``dest`` file by file, writable, a symlink as a symlink (so the arm
    check sees it and refuses the arm)."""
    if source.is_symlink():
        dest.symlink_to(os.readlink(source))
        return
    for folder, dirnames, filenames in os.walk(source, followlinks=False):
        here = Path(folder)
        target = dest / here.relative_to(source)
        target.mkdir(parents=True, exist_ok=True)
        for name in [*dirnames, *filenames]:
            path = here / name
            if path.is_symlink():
                (target / name).symlink_to(os.readlink(path))
            elif path.is_file():
                shutil.copyfile(path, target / name)


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


class OperatorProposer:
    def hand_over(self, workcopy: Path, brief: ProposerBrief, n: int, folder: Path) -> str:
        copy = folder / WORKCOPY_DIR
        slots = brief.slots[:n]
        if (folder / HANDED_IN_FILE).is_file():
            for slot in slots:
                given = copy / "arms" / slot
                if not (given.exists() or given.is_symlink()):
                    continue
                dest = workcopy / "arms" / slot
                _remove(dest)
                _copy(given, dest)
            return ""
        if not copy.exists():
            # Written beside the epoch's folder first, so a copy cut short is never read.
            partial = folder / f"{WORKCOPY_DIR}.partial"
            _remove(partial)
            folder.mkdir(parents=True, exist_ok=True)
            _copy(workcopy, partial)
            partial.rename(copy)
        return (
            f"epoch {brief.epoch} waits on the operator: edit the slots "
            f"({', '.join(slots)}) under {copy / 'arms'}, write each one's manifest.json, then "
            "hand them in with propose and run the climb again"
        )

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        """The handed-in slots are already in ``workcopy``; nothing is charged."""
        return ProposerResult(slots=brief.slots[:n], cost_usd=0.0)


def create(climb: Climb, meter: Meter) -> OperatorProposer:
    """``proposer: operator``; it takes no options."""
    refuse_unknown(climb.proposer_options, (), "proposer_options", "operator")
    return OperatorProposer()
