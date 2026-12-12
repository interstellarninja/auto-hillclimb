"""Driving a climb with the owner in the loop: the walk, its one pause hook, and the release
ask at the terminal."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from auto_hillclimb.core.decisions import (
    Ask,
)
from auto_hillclimb.core.errors import ClimbPaused, ClimbRefused, ProposalWaiting
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Meter,
    Proposer,
    TargetAdapter,
    UserSource,
)
from auto_hillclimb.core.types import (
    CellKey,
    Climb,
    Terminal,
)
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.handover import ask_operator
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.sandbox import DirSandbox
from auto_hillclimb.steering.interactive.messages import _by_epoch, _last_epoch, admit
from auto_hillclimb.steering.interactive.record import _event, _now
from auto_hillclimb.steering.interactive.release import _releasable, ask_release
from auto_hillclimb.steering.interactive.review import OwnerGate, owner_refusals, write_review_batch
from auto_hillclimb.steering.interactive.seat import OwnerSandbox, owner_proposer
from auto_hillclimb.steering.workflow import climb_machine

__all__ = [
    "DriveResult",
    "drive",
]


#: Restarts of the walk in one ``drive`` before it gives up: each must admit a message or
#: apply a decision, so a loop past this is a fault.
_MAX_WALKS = 20


@dataclass
class DriveResult:
    terminal: Terminal | None
    #: Why the climb paused; empty when it reached its terminal.
    paused: str = ""
    pending: list[Ask] = field(default_factory=list)


async def drive(
    climb: Climb,
    *,
    run_dir: Path,
    target: TargetAdapter,
    benchmark: BenchmarkAdapter,
    proposer: Proposer,
    meter: Meter,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = _now,
    max_new_cells: int | None = None,
    ask_ttl: timedelta | None = None,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
    floor: BenchmarkAdapter | None = None,
    users: UserSource | None = None,
    earlier: Sequence[Path] = (),
    watch: Callable[[CellKey], None] | None = None,
) -> DriveResult:
    """Run or resume ``climb`` with the owner in the loop. Returns at a pause, with the one
    batch the owner has to answer, or at the terminal, with the release ask when the
    winner may be released."""
    record = OwnerRecord(run_dir)
    ledger = FileLedger(run_dir)
    allowance = max_new_cells
    for _ in range(_MAX_WALKS):
        admit(record, climb, now())
        for made in record.expire(now()):
            _event(run_dir, "decided", {"ask": made.ask_id, "answer": made.answer, "by": made.by})
        gate = OwnerGate(record, ledger, watch)
        before = len(ledger.case_results()) if ledger.exists() else 0
        machine = climb_machine(
            climb,
            run_dir=run_dir,
            target=target,
            benchmark=benchmark,
            proposer=owner_proposer(
                proposer,
                {r: [m.value for m in ms] for r, ms in _by_epoch(record, "note").items()},
            ),
            meter=meter,
            clock=clock,
            max_new_cells=allowance,
            owner_refusals=owner_refusals(record),
            last_epoch=_last_epoch(record),
            classifier=classifier,
            carry_targets=carry_targets,
            floor=floor,
            users=users,
            sandbox=OwnerSandbox(
                DirSandbox(),
                {r: [run_dir / m.value for m in ms] for r, ms in _by_epoch(record, "arm").items()},
            ),
            pause=gate,
        )
        try:
            terminal = await machine.run()
        except ClimbPaused as exc:
            if allowance is not None:
                allowance -= len(ledger.case_results()) - before
            if gate.reason == "boundary":
                continue
            if isinstance(exc, ProposalWaiting):
                # The epoch waits on the operator to hand its arms in, not on a review.
                ask_operator(run_dir, exc, now())
                return DriveResult(terminal=None, paused=str(exc), pending=record.pending())
            if gate.reason == "interrupt":
                admit(record, climb, now())
            write_review_batch(record, ledger, now(), ask_ttl)
            if gate.reason == "review" and not record.pending():
                # Every arm is answered; a refusal given while the walk ran applies now.
                continue
            return DriveResult(terminal=None, paused=str(exc), pending=record.pending())
        admit(record, climb, now())
        if _releasable(run_dir, earlier) == "":
            ask_release(run_dir, earlier, now=now(), ttl=ask_ttl)
        return DriveResult(terminal=terminal, pending=record.pending())
    raise ClimbRefused(f"the walk restarted {_MAX_WALKS} times without a pause or a terminal")
