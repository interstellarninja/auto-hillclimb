"""Workflow mode: no person in the loop. The climb runs to a terminal and reports; nothing
is promoted."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Meter,
    Proposer,
    SearchStrategy,
    TargetAdapter,
)
from auto_hillclimb.core.types import PROPOSER_KEY, CellKey, Climb, Reservation, Terminal
from auto_hillclimb.engine.machine import ClimbMachine, case_groups
from auto_hillclimb.engine.runner import classifier_key
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.sandbox import DirSandbox
from auto_hillclimb.strategies.race import RaceStrategy

__all__ = ["recover_in_flight", "run_workflow"]


def _strategy(climb: Climb, benchmark: BenchmarkAdapter) -> SearchStrategy:
    if climb.topology == "race":
        return RaceStrategy(
            arms_per_round=climb.arms_per_round,
            min_effect=climb.min_effect,
            control=climb.control,
            comparison_slots=climb.comparison_slots,
            aggregate=climb.aggregate,
            groups=None
            if climb.group_key is None
            else case_groups(benchmark, climb.group_key, climb.quarantine),
            margin=climb.verifier_margin(),
            thresholds=climb.thresholds,
            goal=climb.goal,
        )
    raise ClimbRefused(f"no strategy for topology {climb.topology!r}")


def recover_in_flight(ledger: FileLedger) -> float:
    """Mark every call the journal shows still open as ``lost`` (the process died while it was
    in flight) and return what every lost call was reserved at, this run's and earlier ones'.
    A call whose result was recorded before its close line was written is not lost."""
    entries = ledger.reservations()
    state = ledger.load_state()
    recorded: set[CellKey] = {r.key for r in ledger.case_results()}
    recorded |= {(PROPOSER_KEY, f"round-{p.round}", 0) for p in state.proposals}
    recorded |= {classifier_key(c.round, c.stage, c.case_id) for c in state.classifications}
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
    last_round: int | None = None,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
) -> Terminal:
    """Run ``climb`` in ``run_dir``, resuming whatever is already recorded there. With
    ``max_new_cells`` the run raises `ClimbPaused` once that many cells have been run; with
    ``review``, once a round's arms are built and before any is run. ``owner_refusals`` and
    ``last_round`` are the owner's two decisions after a review (`ClimbMachine`)."""
    ledger = FileLedger(run_dir)
    gate = BudgetGuard(
        cap_usd=climb.budget.cap_usd,
        cell_estimate_usd=climb.budget.cell_estimate_usd,
        proposer_estimate_usd=climb.budget.proposer_estimate_usd,
        classifier_estimate_usd=climb.budget.classifier_estimate_usd,
        baseline_cap_usd=climb.budget.baseline_cap_usd,
        rounds_cap_usd=climb.budget.rounds_cap_usd,
    )
    if ledger.exists():
        for result in ledger.case_results():
            gate.restore(result.key, result.cost_usd)
        state = ledger.load_state()
        for proposal in state.proposals:
            gate.restore((PROPOSER_KEY, f"round-{proposal.round}", 0), proposal.cost_usd)
        for call in state.classifications:
            gate.restore(classifier_key(call.round, call.stage, call.case_id), call.cost_usd)
        recover_in_flight(ledger)
        for entry in ledger.reservations():
            if entry.event == "lost":
                gate.restore(entry.key, entry.amount)
    machine = ClimbMachine(
        climb=climb,
        target=target,
        benchmark=benchmark,
        proposer=proposer,
        strategy=_strategy(climb, benchmark),
        ledger=ledger,
        sandbox=DirSandbox(),
        gate=gate,
        meter=meter,
        clock=clock,
        max_new_cells=max_new_cells,
        review=review,
        owner_refusals=owner_refusals,
        last_round=last_round,
        classifier=classifier,
        carry_targets=carry_targets,
    )
    return await machine.run()
