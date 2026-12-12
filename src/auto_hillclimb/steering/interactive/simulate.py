"""A simulated owner in the person's seat: it answers through the same functions a person
does, and every answer is audited."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from auto_hillclimb.core.decisions import (
    Ask,
    InvalidAnswer,
    OwnerCall,
    OwnerTurn,
    OwnerView,
    SimulatedArm,
    audit_answer,
    simulated_by,
    view_hash,
)
from auto_hillclimb.core.errors import BudgetExhausted
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Meter,
    OwnerSimulator,
    Proposer,
    TargetAdapter,
    UserSource,
)
from auto_hillclimb.core.types import (
    CellKey,
    Climb,
    Terminal,
)
from auto_hillclimb.engine.runner import owner_call
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, iso
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive.drive import DriveResult, drive
from auto_hillclimb.steering.interactive.messages import _proposed_epoch, give_arm, tell
from auto_hillclimb.steering.interactive.record import _now
from auto_hillclimb.steering.interactive.release import redirect
from auto_hillclimb.steering.interactive.review import decide
from auto_hillclimb.steering.interactive.seat import NoProposer, try_answer, try_climb
from auto_hillclimb.steering.workflow import climb_gate

__all__ = [
    "SimulationResult",
    "owner_log",
    "owner_view",
    "simulate",
]


def owner_view(run_dir: Path, result: DriveResult | None) -> OwnerView:
    """What a person would see now, as a simulated owner is shown it: progress, the asks it
    may answer, their diffs. Asks only a person may answer are left out, and so is every
    score, held-out ones included."""
    ledger = FileLedger(run_dir)
    if result is None or not ledger.exists():
        climb_id = ledger.load_climb().id if ledger.exists() else run_dir.name
        return OwnerView(climb_id=climb_id, phase="start")
    state = ledger.load_state()
    terminal = state.terminal
    asks = tuple(a for a in result.pending if not a.person_only)
    diffs = {
        a.subject: (run_dir / "arms" / a.subject / "patch.diff").read_text("utf-8")
        for a in asks
        if a.kind == "review_arms"
    }
    return OwnerView(
        climb_id=state.climb_id,
        phase="ended" if terminal is not None else "paused",
        said=terminal.reason if terminal is not None else result.paused,
        terminal=terminal.kind if terminal is not None else None,
        winner_id=terminal.winner_id if terminal is not None else None,
        epoch=_proposed_epoch(ledger),
        asks=asks,
        diffs=diffs,
    )


def _write_arm(arm: SimulatedArm, folder: Path) -> Path:
    if folder.exists():
        shutil.rmtree(folder)
    for rel, text in arm.files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    return folder


@dataclass
class SimulationResult:
    terminal: Terminal | None
    #: Whether the climb ended in the simulated owner's one valid end state.
    goal_met: bool
    turns: int
    paused: str = ""
    pending: list[Ask] = field(default_factory=list)
    invalid: list[InvalidAnswer] = field(default_factory=list)
    #: The ``try`` run directory, when the owner asked one (I-1).
    tried: Path | None = None
    #: The child declaration a redirect wrote (I-4).
    child: Path | None = None
    log: list[str] = field(default_factory=list)


async def _metered_turn(
    climb: Climb,
    owner: OwnerSimulator,
    view: OwnerView,
    *,
    run_dir: Path,
    meter: Meter,
    log: list[str],
) -> OwnerTurn:
    """One turn of an owner that calls a model (`OwnerSimulator.estimate_usd` is not None):
    given again from ``owner-calls.jsonl`` when this view was already answered, else reserved
    against the climb's cap, settled and recorded. An owner the cap cannot cover, or whose
    call raised, stops."""
    record = OwnerRecord(run_dir)
    recorded = record.owner_calls()
    shown = view_hash(view)
    earlier = next((c for c in recorded if c.view_hash == shown), None)
    if earlier is not None:
        return earlier.turn or OwnerTurn(stop=True)
    estimate = owner.estimate_usd or 0.0
    ledger = FileLedger(run_dir)
    n = len(recorded) + 1
    try:
        call = await owner_call(
            owner,
            view,
            n=n,
            gate=climb_gate(climb, run_dir, owner_estimate_usd=estimate),
            meter=meter,
            journal=ledger.journal,
        )
    except BudgetExhausted as exc:
        log.append(f"the simulated owner stopped: {exc}")
        return OwnerTurn(stop=True)
    record.record_owner_call(
        OwnerCall(n=n, view_hash=shown, turn=call.turn, cost_usd=call.cost_usd, error=call.error)
    )
    ledger.journal("close", call.reservation)
    if call.turn is None:
        log.append(f"the simulated owner's turn failed and was charged: {call.error}")
        return OwnerTurn(stop=True)
    return call.turn


def _goal_met(owner: OwnerSimulator, terminal: Terminal | None) -> bool:
    goal = owner.instruction.goal
    if terminal is None or terminal.kind != goal.terminal:
        return False
    if goal.winner == "any":
        return terminal.winner_id is not None
    if goal.winner == "none":
        return terminal.winner_id is None
    return terminal.winner_id == goal.winner


async def simulate(
    climb: Climb,
    owner: OwnerSimulator,
    *,
    run_dir: Path,
    runs_dir: Path,
    target: TargetAdapter,
    benchmark: BenchmarkAdapter,
    proposer: Proposer,
    meter: Meter,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = _now,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
    floor: BenchmarkAdapter | None = None,
    users: UserSource | None = None,
    max_turns: int = 50,
) -> SimulationResult:
    """Drive ``climb`` with a simulated owner in the person's seat. Everything it says goes
    through the functions the commands call (`decide`, `tell`, `give_arm`, `try`,
    `redirect`), marked ``by: simulated:<name>``; an answer that breaks its own instruction
    is recorded as invalid and is not a decision. Asks only a person may answer (the
    release) are left for a person. An owner that calls a model has each turn after the start
    metered against the climb's cap and recorded (`_metered_turn`)."""
    by = simulated_by(owner.instruction.name)
    record = OwnerRecord(run_dir)
    log: list[str] = []
    tried: Path | None = None
    start = await owner.turn(owner_view(run_dir, None))
    if start.try_arm is not None:
        source = _write_arm(start.try_arm, runs_dir / ".owner-arms" / f"{climb.id}-try")
        child = try_climb(climb, source)
        tried = runs_dir / child.id
        if not OwnerRecord(tried).messages():
            give_arm(
                tried,
                source,
                changes=start.try_arm.changes,
                provenance=start.try_arm.provenance,
                now=now(),
                declared=False,
                by=by,
            )
        await drive(
            child,
            run_dir=tried,
            target=target,
            benchmark=benchmark,
            proposer=NoProposer(),
            meter=meter,
            clock=clock,
            now=now,
            users=users,
        )
        log.append(try_answer(tried).strip())

    def watch(key: CellKey) -> None:
        done = len(FileLedger(run_dir).case_results())
        for message in owner.watch(key, done):
            said = tell(run_dir, message.text, message.policy, now=now(), by=by)
            line = f"said {said.id} ({said.policy}) while running: {said.status} {said.reason}"
            log.append(line.rstrip())

    child_yaml: Path | None = None
    result: DriveResult | None = None
    turns = 0
    while turns < max_turns:
        result = await drive(
            climb,
            run_dir=run_dir,
            target=target,
            benchmark=benchmark,
            proposer=proposer,
            meter=meter,
            clock=clock,
            now=now,
            classifier=classifier,
            carry_targets=carry_targets,
            floor=floor,
            users=users,
            watch=watch,
        )
        view = owner_view(run_dir, result)
        turn = (
            await owner.turn(view)
            if owner.estimate_usd is None
            else await _metered_turn(climb, owner, view, run_dir=run_dir, meter=meter, log=log)
        )
        turns += 1
        acted = False
        for answer in turn.answers:
            why = audit_answer(answer, view, owner.instruction)
            if why is None:
                try:
                    made = decide(
                        run_dir, answer.ask_id, answer.answer, answer.reason, now=now(), by=by
                    )
                except DecisionRefused as exc:
                    why = str(exc)
                else:
                    acted = acted or made is not None
                    log.append(f"decided {answer.ask_id}: {answer.answer}")
            if why is not None:
                record.record_invalid(
                    InvalidAnswer(
                        by=by, ask_id=answer.ask_id, answer=answer.answer, reason=why, at=iso(now())
                    )
                )
                log.append(f"invalid answer to {answer.ask_id}: {why}")
        for message in turn.messages:
            said = tell(run_dir, message.text, message.policy, now=now(), by=by)
            acted = acted or said.status == "queued"
            log.append(f"said {said.id} ({said.policy}): {said.status} {said.reason}".rstrip())
        for index, arm in enumerate(turn.arms):
            folder = run_dir / ".owner-arms" / f"turn-{turns}-{index + 1}"
            given = give_arm(
                run_dir,
                _write_arm(arm, folder),
                changes=arm.changes,
                provenance=arm.provenance,
                now=now(),
                by=by,
            )
            acted = acted or given.status == "queued"
            log.append(f"gave an arm as {given.id}: {given.status} {given.reason}".rstrip())
        if turn.redirect is not None:
            text, written = redirect(run_dir, turn.redirect, now=now(), by=by)
            child_yaml = written or child_yaml
            acted = True
            log.append(text.strip())
        if result.terminal is not None or turn.stop:
            break
        if not acted and record.pending():
            # Only a person can move it on now.
            break
    final = FileLedger(run_dir).load_state().terminal if FileLedger(run_dir).exists() else None
    return SimulationResult(
        terminal=final,
        goal_met=_goal_met(owner, final),
        turns=turns,
        paused=result.paused if result is not None and final is None else "",
        pending=record.pending(),
        invalid=record.invalid(),
        tried=tried,
        child=child_yaml,
        log=log,
    )


def owner_log(run_dir: Path) -> str:
    """Every decision and message, with who made it: a person, a simulated owner or the
    loop. From a fixed template."""
    record = OwnerRecord(run_dir)
    lines = ["decisions:"]
    lines += [
        f"  {d.at}  {d.ask_id}  {d.answer}  by {d.by}" + (f"  ({d.reason})" if d.reason else "")
        for d in record.decisions()
    ] or ["  none"]
    lines.append("messages:")
    lines += [
        f"  {m.at}  {m.id}  {m.policy}  {m.status}  by {m.by}  {m.text!r}"
        + (f"  ({m.reason})" if m.reason else "")
        for m in record.messages()
    ] or ["  none"]
    lines.append("admitted:")
    # A pause is admitted at no epoch: it holds the climb where the interrupt stopped it.
    pauses = {m.id for m in record.messages() if m.directive == "pause"}
    lines += [
        f"  {a.at}  {a.message_id}  {a.status}"
        + (
            ""
            if a.status != "applied"
            else " as a pause (no epoch)"
            if a.message_id in pauses
            else f" at epoch {a.epoch}"
        )
        + (f"  ({a.reason})" if a.reason else "")
        for a in record.admissions()
    ] or ["  none"]
    invalid = record.invalid()
    if invalid:
        lines.append("invalid simulated answers (not decisions):")
        lines += [f"  {i.at}  {i.ask_id}  {i.answer}  by {i.by}: {i.reason}" for i in invalid]
    return "\n".join(lines) + "\n"
