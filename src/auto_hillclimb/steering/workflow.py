"""Workflow steering: no person in the loop. The climb runs to a terminal and reports; nothing
is released."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from auto_hillclimb.core.errors import ProposalWaiting
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Meter,
    Proposer,
    Sandbox,
    TargetAdapter,
    UserSource,
)
from auto_hillclimb.core.types import CellKey, Climb, Reservation, Terminal
from auto_hillclimb.engine.machine import ClimbMachine, case_groups
from auto_hillclimb.engine.runner import (
    classifier_key,
    compose_key,
    owner_key,
    proposer_key,
    reflect_key,
)
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.handover import ask_operator
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.priors import priors_note
from auto_hillclimb.services.sandbox import DirSandbox
from auto_hillclimb.steering.routes import route_adapters
from auto_hillclimb.steering.strategy import strategy_for

__all__ = ["climb_gate", "climb_machine", "recover_in_flight", "run_workflow"]


def recover_in_flight(ledger: FileLedger) -> float:
    """Mark every call the journal shows still open as ``lost`` (the process died while it was
    in flight) and return what every lost call was reserved at, this run's and earlier ones'.
    A call whose result was recorded before its close line was written is not lost."""
    entries = ledger.reservations()
    state = ledger.load_state()
    recorded: set[CellKey] = {r.key for r in ledger.case_results()}
    recorded |= {proposer_key(p.epoch) for p in state.proposals}
    recorded |= {classifier_key(c.epoch, c.stage, c.case_id) for c in state.classifications}
    recorded |= {reflect_key(r.epoch) for r in ledger.lessons()}
    recorded |= {compose_key(c.epoch) for c in state.compositions}
    recorded |= {owner_key(c.n) for c in OwnerRecord(ledger.root).owner_calls()}
    opened: Counter[CellKey] = Counter()
    ended: Counter[CellKey] = Counter()
    amounts: dict[CellKey, float] = {}
    for entry in entries:
        if entry.event == "open":
            opened[entry.key] += 1
            amounts[entry.key] = entry.amount
        else:
            ended[entry.key] += 1
    for key, count in opened.items():
        pending = count - ended[key] - (1 if key in recorded else 0)
        for _ in range(max(pending, 0)):
            ledger.journal("lost", Reservation(key=key, amount=amounts[key]))
    return sum(e.amount for e in ledger.reservations() if e.event == "lost")


def climb_gate(climb: Climb, run_dir: Path, *, owner_estimate_usd: float = 0.0) -> BudgetGuard:
    """The spend gate of ``climb`` in ``run_dir``, rebuilt from what is recorded there: every
    cell and call, a simulated owner's metered turns, and the calls lost in flight. A resumed
    climb keeps one cap. ``owner_estimate_usd``: what a simulated owner's turn is reserved at
    before one is measured."""
    ledger = FileLedger(run_dir)
    gate = BudgetGuard(
        cap_usd=climb.budget.cap_usd,
        cell_estimate_usd=climb.budget.cell_estimate_usd,
        proposer_estimate_usd=climb.budget.proposer_estimate_usd,
        classifier_estimate_usd=climb.budget.classifier_estimate_usd,
        owner_estimate_usd=owner_estimate_usd,
        baseline_cap_usd=climb.budget.baseline_cap_usd,
        epochs_cap_usd=climb.budget.epochs_cap_usd,
        max_wall_s=climb.budget.max_wall_s,
    )
    if ledger.exists():
        for result in ledger.case_results():
            gate.restore(result.key, result.cost_usd)
        state = ledger.load_state()
        for proposal in state.proposals:
            gate.restore(proposer_key(proposal.epoch), proposal.cost_usd)
        for call in state.classifications:
            gate.restore(classifier_key(call.epoch, call.stage, call.case_id), call.cost_usd)
        for composed in state.compositions:
            gate.restore(compose_key(composed.epoch), composed.cost_usd)
        for reflected in ledger.lessons():
            gate.restore(reflect_key(reflected.epoch), reflected.cost_usd)
        for turn in OwnerRecord(run_dir).owner_calls():
            gate.restore(owner_key(turn.n), turn.cost_usd)
        recover_in_flight(ledger)
        for entry in ledger.reservations():
            if entry.event == "lost":
                gate.restore(entry.key, entry.amount)
    return gate


async def run_workflow(
    climb: Climb,
    *,
    run_dir: Path,
    target: TargetAdapter,
    benchmark: BenchmarkAdapter,
    proposer: Proposer,
    meter: Meter,
    clock: Callable[[], float] = time.monotonic,
    max_new_cells: int | None = None,
    review: bool = False,
    owner_refusals: Mapping[str, str] | None = None,
    last_epoch: int | None = None,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
    floor: BenchmarkAdapter | None = None,
    users: UserSource | None = None,
) -> Terminal:
    """Run ``climb`` in ``run_dir``, resuming whatever is already recorded there. With
    ``max_new_cells`` the run raises `ClimbPaused` once that many cells have been run; with
    ``review``, once an epoch's arms are built and before any is run. ``owner_refusals`` and
    ``last_epoch`` are the owner's two decisions after a review (`ClimbMachine`). ``floor``:
    the benchmark the climb's `Climb.floor` names. An epoch its proposer handed to the operator
    raises `ProposalWaiting` once the epoch's ``propose`` ask is recorded."""
    machine = climb_machine(
        climb,
        run_dir=run_dir,
        target=target,
        benchmark=benchmark,
        proposer=proposer,
        meter=meter,
        clock=clock,
        max_new_cells=max_new_cells,
        review=review,
        owner_refusals=owner_refusals,
        last_epoch=last_epoch,
        classifier=classifier,
        carry_targets=carry_targets,
        floor=floor,
        users=users,
    )
    try:
        return await machine.run()
    except ProposalWaiting as waiting:
        # The epoch waits on the operator: the ask says what to do, and status reads it.
        ask_operator(run_dir, waiting, datetime.now(UTC))
        raise


def climb_machine(
    climb: Climb,
    *,
    run_dir: Path,
    target: TargetAdapter,
    benchmark: BenchmarkAdapter,
    proposer: Proposer,
    meter: Meter,
    clock: Callable[[], float] = time.monotonic,
    max_new_cells: int | None = None,
    review: bool = False,
    owner_refusals: Mapping[str, str] | None = None,
    last_epoch: int | None = None,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
    sandbox: Sandbox | None = None,
    pause: Callable[[CellKey], str | None] | None = None,
    floor: BenchmarkAdapter | None = None,
    users: UserSource | None = None,
) -> ClimbMachine:
    """The machine for ``climb`` in ``run_dir``, with the spend gate rebuilt from what is
    recorded there. Every kind of steering runs a climb through this. A red climb's target is the
    harness's own; it is run through the red route's wrapper, and a declared floor's cases are
    scored beside the climb's own (`steering.routes`)."""
    target, benchmark = route_adapters(
        climb, run_dir=run_dir, target=target, benchmark=benchmark, meter=meter, floor=floor
    )
    ledger = FileLedger(run_dir)
    gate = climb_gate(climb, run_dir)
    return ClimbMachine(
        climb=climb,
        target=target,
        benchmark=benchmark,
        proposer=proposer,
        strategy=strategy_for(
            climb,
            groups=None
            if climb.group_key is None
            else case_groups(benchmark, climb.group_key, climb.quarantine),
        ),
        ledger=ledger,
        sandbox=sandbox or DirSandbox(),
        gate=gate,
        meter=meter,
        clock=clock,
        max_new_cells=max_new_cells,
        review=review,
        owner_refusals=owner_refusals,
        last_epoch=last_epoch,
        classifier=classifier,
        carry_targets=carry_targets,
        pause=pause,
        priors=(lambda base: priors_note(run_dir, base)) if climb.priors else None,
        users=users,
    )
