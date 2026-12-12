"""Auto steering: an agent drives. The workflow engine with a driver in the seat a declaration
would fill.

    run_auto ─▶ driver call (reserved at the choke point) ─▶ one step, judged here
        ▲          ├─ climb: a template, allowed overrides only ─▶ run_climb ─▶ terminal ─┐
        │          ├─ hold: issue_pick | public | release ─▶ person-only ask ─▶ pause    │
        │          └─ stop ─▶ end.json                                                    │
        └──────────────────────────────────────────────────────────────────────────────────┘

What the driver cannot do, held here rather than by its good behaviour: raise a budget (the
climbs' declared caps and its own calls add up to at most the goal's budget, and each climb
keeps its template's cap); touch the evaluation (only `OVERRIDES` may differ from a template:
never the benchmark, its options, the quarantine, the reward, the thresholds, the held-out
split, the verifier or the noise reading; the cases only in a widen step, which runs an earlier
climb's winner on every case or a strict superset of its cases, never fewer); skip a baseline
(every climb is an ordinary climb, and a template must declare the noise reading and, for a
race, a control); pass a hold (every hold is a ``person_only`` ask, and the goal waits); start
while halted (the runs root's halt flag is read before every driver call and every climb); go
past the spend window (read before a climb is declared). Run one climb per target at a time:
``run_climb`` takes the lock. Never schedule: nothing here starts a goal or a climb later;
a trigger outside does.

A run is a replay: every answer is a line of ``drive.jsonl``, written once, and a recorded
answer is never asked for again. An interrupted goal resumes its last climb from its ledger.
"""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from auto_hillclimb.core.auto import (
    HOLD_SUBJECT,
    OVERRIDES,
    AutoGoal,
    ClimbStatus,
    ClimbSummary,
    DriveEntry,
    DriverStep,
    DriverView,
    GoalEnd,
    GoalEndKind,
    HoldAnswer,
    HoldName,
    HoldSummary,
    StepStatus,
    StepSummary,
    TemplateSummary,
    climb_id_for,
    hold_hash,
    hold_summary,
)
from auto_hillclimb.core.decisions import Ask, ask_id, release_hash
from auto_hillclimb.core.errors import BudgetExhausted, ClimbRefused
from auto_hillclimb.core.ports import Driver, Meter
from auto_hillclimb.core.status import COMMAND
from auto_hillclimb.core.types import Climb, Terminal
from auto_hillclimb.engine.checks import surface_hash
from auto_hillclimb.engine.runner import drive_call, driver_key
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, iso
from auto_hillclimb.services.goals import GoalRecord, goal_dir
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import write_arm, write_incumbent
from auto_hillclimb.services.standing import check_new_climb, halted
from auto_hillclimb.steering.interactive.release import ask_release, release_ask_id, release_basis
from auto_hillclimb.steering.strategy import strategy_for
from auto_hillclimb.steering.widen import widen_source, widened_body

__all__ = [
    "AutoResult",
    "RunClimb",
    "check_template",
    "pending_holds",
    "render_goal",
    "run_auto",
]

#: Runs one climb in its run directory (new or resumed) to its terminal. The caller's
#: function: it builds the adapters and holds the one-climb-per-target lock.
type RunClimb = Callable[[Climb, Path], Awaitable[Terminal]]

_EPSILON = 1e-9
#: A hold whose ask lives in the goal's own folder.
_GOAL_HOLDS = ("issue_pick", "public")


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class AutoResult:
    #: Set once the goal has ended.
    end: GoalEnd | None
    #: Why the goal paused, when it has not ended: a hold waits for a person, or a halt.
    paused: str = ""
    #: The hold asks waiting for a person, with the folder each is in.
    pending: list[tuple[Path, Ask]] = field(default_factory=list)


def check_template(name: str, climb: Climb) -> None:
    """Refuse a template a driver could use to skip the baseline or the noise reading: it
    must measure the noise reading, and every topology but a line runs a control."""
    if climb.noise_reading != "repeat":
        raise ClimbRefused(
            f"template {name}: an auto climb measures the noise reading; declare "
            "noise_reading: repeat"
        )
    if climb.control != (climb.topology != "line"):
        raise ClimbRefused(
            f"template {name}: an auto climb runs a control unless it is a line; declare "
            f"control: {'false' if climb.topology == 'line' else 'true'}"
        )
    strategy_for(climb)


@dataclass
class _Goal:
    goal: AutoGoal
    templates: Mapping[str, Climb]
    runs_root: Path
    record: GoalRecord
    now: Callable[[], datetime]

    @property
    def root(self) -> Path:
        return self.record.root

    def started(self) -> list[DriveEntry]:
        return [e for e in self.record.entries() if e.status == "started"]

    def climb_of(self, entry: DriveEntry) -> Climb:
        """The climb a started step declared: rebuilt from its template and overrides, the
        same way every time (a ratchet step's surface is the goal's copy)."""
        assert entry.climb_id is not None
        number = next(i for i, e in enumerate(self.started(), 1) if e.step == entry.step)
        made = _build(self, entry.action, number)
        assert isinstance(made, Climb)
        return made

    def committed(self) -> float:
        return round(sum(self.climb_of(e).budget.cap_usd for e in self.started()), 6)

    def driver_spent(self) -> float:
        lost = sum(e.amount for e in self.record.reservations() if e.event == "lost")
        return round(sum(e.cost_usd for e in self.record.entries()) + lost, 6)


def _build(g: _Goal, action: DriverStep, number: int) -> Climb | str:
    """The climb ``action`` asks for, as the goal's ``number``-th climb, or why it is refused."""
    template = g.templates.get(action.template)
    if template is None:
        return f"no template named {action.template!r}; the goal declares {sorted(g.templates)}"
    # A widen step (`source_climb` and `case_ids`) is the one way a driver changes the cases:
    # only to every case, or to a strict superset of the source climb's, on its arm's files.
    allowed = OVERRIDES | ({"case_ids"} if action.source_climb is not None else set())
    other = sorted(set(action.overrides) - allowed)
    if other:
        return (
            f"a driver may set only {', '.join(sorted(OVERRIDES))}; not {', '.join(other)}: "
            "the evaluation, the budget and the baseline are the template's"
        )
    body = template.model_dump(mode="json")
    body["id"] = climb_id_for(g.goal.id, number)
    overrides = action.overrides
    for key in ("topology", "arms_per_epoch", "proposer_options"):
        if key in overrides:
            body[key] = overrides[key]
    if "max_epochs" in overrides:
        body["budget"] = {**body["budget"], "max_epochs": overrides["max_epochs"]}
    if body["topology"] == "line" and "arms_per_epoch" not in overrides:
        body["arms_per_epoch"] = 1
    body["control"] = body["topology"] != "line"
    body["noise_reading"] = "repeat"
    if action.source_climb is not None:
        parent = next(
            (e for e in g.started() if e.climb_id == action.source_climb),
            None,
        )
        if parent is None:
            return f"{action.source_climb} is not a climb of this goal"
        if parent.action.template != action.template:
            return (
                f"{action.source_climb} was declared from template {parent.action.template}, "
                f"not {action.template}: a ratchet step keeps the template"
            )
        root = g.record.surface_dir(body["id"])
        if "case_ids" in overrides:
            cases = overrides["case_ids"]
            if not isinstance(cases, list) or not all(isinstance(c, str) for c in cases):
                return "the overrides make no valid climb: case_ids: a list of case ids"
            try:
                source = widen_source(g.runs_root / action.source_climb)
            except DecisionRefused as exc:
                return str(exc)
            if cases and not set(source.case_ids) < set(cases):
                return (
                    f"a widen step runs every case or more than the {len(source.case_ids)} of "
                    f"{source.climb}: case_ids must hold all of them and more"
                )
            body = widened_body(body, source, [str(c) for c in cases], root)
        else:
            body["surface"] = {**body["surface"], "root": str(root.resolve())}
    try:
        climb = Climb.model_validate(body)
        strategy_for(climb)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        return f"the overrides make no valid climb: {where}: {first['msg']}"
    except ClimbRefused as exc:
        return f"the overrides make no valid climb: {exc}"
    return climb


def _verdict_climb(
    g: _Goal, action: DriverStep, this_call_usd: float
) -> tuple[StepStatus, str, str | None]:
    """``this_call_usd``: what the driver call that gave ``action`` cost, not yet recorded."""
    number = len(g.started()) + 1
    made = _build(g, action, number)
    if isinstance(made, str):
        return "refused", made, None
    if action.source_climb is not None:
        parent = FileLedger(g.runs_root / action.source_climb)
        if not parent.exists() or parent.load_state().terminal is None:
            return "refused", f"{action.source_climb} has not ended", None
    left = g.goal.cap_usd - g.committed() - g.driver_spent() - this_call_usd
    if made.budget.cap_usd > left + _EPSILON:
        return (
            "refused",
            f"its cap of {made.budget.cap_usd:.4f} USD is more than the goal has left "
            f"({max(left, 0.0):.4f} of {g.goal.cap_usd:.4f})",
            None,
        )
    if FileLedger(g.runs_root / made.id).exists():
        return "refused", f"{g.runs_root / made.id} holds another climb already", None
    try:
        check_new_climb(g.runs_root, made, g.now())
    except ClimbRefused as exc:
        return "refused", str(exc), None
    return "started", "", made.id


def _verdict_hold(
    g: _Goal, step: int, action: DriverStep
) -> tuple[StepStatus, str, str | None, str | None]:
    """The status, the reason, the ask's id and its run (None: the goal's folder)."""
    if action.hold not in ("issue_pick", "public", "release"):
        return "refused", f"no hold named {action.hold!r}", None, None
    if not HOLD_SUBJECT.fullmatch(action.subject):
        return "refused", "a hold's subject is an id or a reference, not text", None, None
    if action.hold in _GOAL_HOLDS:
        shown = hold_hash(g.goal.id, step, action.hold, action.subject)
        return "asked", "", ask_id(f"hold-{step}", action.hold, shown), None
    if action.subject not in {e.climb_id for e in g.started()}:
        return "refused", f"{action.subject} is not a climb of this goal", None, None
    try:
        winner, patch, _ = release_basis(g.runs_root / action.subject)
    except DecisionRefused:
        # The reason may name the held-out check; the driver is told only that it is not.
        return "refused", f"{action.subject} has no winner that may be released", None, None
    shown = release_hash(winner, patch)
    return "asked", "", release_ask_id(g.runs_root / action.subject, winner, shown), action.subject


def _write_ask(g: _Goal, entry: DriveEntry) -> None:
    """Write the ask an ``asked`` entry names, once: an ask already there is left alone."""
    assert entry.ask_id is not None
    if entry.ask_run is not None:
        run = g.runs_root / entry.ask_run
        if not any(a.id == entry.ask_id for a in OwnerRecord(run).asks()):
            ask_release(run, now=g.now())
        return
    hold = cast(HoldName, entry.action.hold)
    shown = hold_hash(g.goal.id, entry.step, hold, entry.action.subject)
    OwnerRecord(g.root).ask(
        Ask(
            id=entry.ask_id,
            batch=f"hold-{entry.step}",
            kind="hold",
            subject=f"{hold}:{entry.action.subject}",
            shown_hash=shown,
            summary=hold_summary(g.goal.id, entry.step, hold, entry.action.subject),
            asked_at=iso(g.now()),
            person_only=True,
        )
    )


def _answer(g: _Goal, entry: DriveEntry) -> HoldAnswer:
    """``waiting``, or the first answer recorded for the entry's ask."""
    assert entry.ask_id is not None
    run = g.root if entry.ask_run is None else g.runs_root / entry.ask_run
    decision = OwnerRecord(run).decision(entry.ask_id)
    return "waiting" if decision is None else decision.answer


def _climb_summary(g: _Goal, entry: DriveEntry) -> ClimbSummary:
    climb = g.climb_of(entry)
    ledger = FileLedger(g.runs_root / climb.id)
    status: ClimbStatus = "running"
    winner = leader = None
    epochs, lead, spent = 0, None, 0.0
    if ledger.exists():
        state = ledger.load_state()
        if state.terminal is not None:
            status = state.terminal.kind
            winner, leader = state.terminal.winner_id, state.terminal.leader_id
        epochs = len(state.selections)
        kept = [s for s in state.selections if s.winner_id is not None]
        if kept:
            standing = next((x for x in kept[-1].standings if x.arm_id == kept[-1].winner_id), None)
            lead = None if standing is None else standing.lead
        spent = round(
            sum(c.cost_usd for c in ledger.case_results())
            + sum(p.cost_usd for p in state.proposals)
            + sum(c.cost_usd for c in state.classifications),
            6,
        )
    return ClimbSummary(
        id=climb.id,
        template=entry.action.template,
        source_climb=entry.action.source_climb,
        case_ids=climb.case_ids,
        status=status,
        winner_id=winner,
        leader_id=leader,
        epochs=epochs,
        kept_lead=lead,
        spent_usd=spent,
        cap_usd=climb.budget.cap_usd,
    )


def _view(g: _Goal, step: int) -> DriverView:
    entries = g.record.entries()
    committed, spent = g.committed(), g.driver_spent()
    return DriverView(
        goal_id=g.goal.id,
        goal=g.goal.goal,
        step=step,
        max_steps=g.goal.max_steps,
        cap_usd=g.goal.cap_usd,
        committed_usd=committed,
        driver_spent_usd=spent,
        left_usd=round(max(g.goal.cap_usd - committed - spent, 0.0), 6),
        templates={
            name: TemplateSummary(
                climb_id=t.id,
                target=t.target,
                benchmark=t.benchmark,
                topology=t.topology,
                arms_per_epoch=t.arms_per_epoch,
                max_epochs=t.budget.max_epochs,
                cap_usd=t.budget.cap_usd,
            )
            for name, t in sorted(g.templates.items())
        },
        steps=tuple(
            StepSummary(
                step=e.step,
                kind=e.action.kind,
                status=e.status,
                reason=e.reason,
                climb_id=e.climb_id,
            )
            for e in entries
        ),
        climbs=tuple(_climb_summary(g, e) for e in entries if e.status == "started"),
        holds=tuple(
            HoldSummary(
                step=e.step,
                hold=cast(HoldName, e.action.hold),
                subject=e.action.subject,
                ask_id=e.ask_id,
                answer=_answer(g, e),
            )
            for e in entries
            if e.status == "asked" and e.ask_id is not None
        ),
    )


def _finish(g: _Goal, kind: GoalEndKind, reason: str) -> AutoResult:
    end = g.record.finish(
        GoalEnd(
            kind=kind,
            reason=reason,
            at=iso(g.now()),
            steps=len(g.record.entries()),
            climbs=tuple(e.climb_id for e in g.started() if e.climb_id is not None),
        )
    )
    return AutoResult(end=end, pending=pending_holds(g.runs_root, g.goal.id))


def _halt(g: _Goal, before: str) -> AutoResult | None:
    flag = halted(g.runs_root)
    if flag is None:
        return None
    return AutoResult(
        end=None,
        paused=f"halted before {before}: {g.runs_root} is halted since {flag.at}: "
        f"{flag.reason}; a person clears it with `{COMMAND} halt --clear`",
        pending=pending_holds(g.runs_root, g.goal.id),
    )


async def run_auto(
    goal: AutoGoal,
    templates: Mapping[str, Climb],
    driver: Driver,
    run_climb: RunClimb,
    *,
    runs_root: Path,
    meter: Meter,
    now: Callable[[], datetime] = _now,
) -> AutoResult:
    """Pursue ``goal`` with ``driver`` until it stops, the budget or the steps run out, a hold
    waits for a person, or the runs root is halted. Resumes whatever ``drive.jsonl`` holds."""
    for name, climb in templates.items():
        check_template(name, climb)
    g = _Goal(
        goal=goal,
        templates=templates,
        runs_root=runs_root,
        record=GoalRecord(goal_dir(runs_root, goal.id)),
        now=now,
    )
    g.record.declare(goal, {name: t.fingerprint() for name, t in templates.items()})
    held = g.record.end()
    if held is not None:
        return AutoResult(end=held, pending=pending_holds(runs_root, goal.id))
    g.record.recover_in_flight({driver_key(e.step) for e in g.record.entries()})
    while True:
        entries = g.record.entries()
        last = entries[-1] if entries else None
        if last is not None and last.status == "started":
            climb = g.climb_of(last)
            run_dir = runs_root / climb.id
            ledger = FileLedger(run_dir)
            if not ledger.exists() or ledger.load_state().terminal is None:
                stop = _halt(g, f"climb {climb.id}")
                if stop is not None:
                    return stop
                if not ledger.exists() and last.action.source_climb is not None:
                    surface = g.record.surface_dir(climb.id)
                    if surface.exists():
                        shutil.rmtree(surface)
                    source = runs_root / last.action.source_climb
                    if climb.widened_from is not None:
                        arm = climb.widened_from.arm_id
                        write_arm(source, surface, arm, surface_hash=surface_hash)
                    else:
                        write_incumbent(source, surface, surface_hash=surface_hash)
                await run_climb(climb, run_dir)
        if last is not None and last.status == "asked":
            _write_ask(g, last)
            if _answer(g, last) == "waiting":
                where = runs_root / last.ask_run if last.ask_run else g.root
                return AutoResult(
                    end=None,
                    paused=f"step {last.step}: the {last.action.hold} hold waits for a person "
                    f"(ask {last.ask_id} in {where})",
                    pending=pending_holds(runs_root, goal.id),
                )
        if last is not None and last.status == "done":
            return _finish(g, "done", last.action.reason or "the driver stopped")
        if last is not None and last.status == "failed":
            return _finish(g, "failed", last.reason)
        if len(entries) >= goal.max_steps:
            return _finish(g, "steps", f"the goal allows {goal.max_steps} driver answers")
        stop = _halt(g, "the next driver call")
        if stop is not None:
            return stop
        step = len(entries) + 1
        gate = BudgetGuard(
            cap_usd=round(goal.cap_usd - g.committed(), 6),
            cell_estimate_usd=0.0,
            driver_estimate_usd=goal.driver_estimate_usd,
        )
        for entry in entries:
            gate.restore(driver_key(entry.step), entry.cost_usd)
        for lost in (e for e in g.record.reservations() if e.event == "lost"):
            gate.restore(lost.key, lost.amount)
        try:
            call = await drive_call(
                driver, _view(g, step), gate=gate, meter=meter, journal=g.record.journal
            )
        except BudgetExhausted as exc:
            return _finish(g, "budget", str(exc))
        status: StepStatus
        reason = call.error or ""
        climb_id = ask = ask_run = None
        if call.turn is None:
            action = DriverStep(kind="stop")
            status = "failed"
        else:
            action = call.turn.step
            if action.kind == "stop":
                status = "done"
            elif action.kind == "climb":
                status, refused, climb_id = _verdict_climb(g, action, call.cost_usd)
                reason = refused or reason
            else:
                status, refused, ask, ask_run = _verdict_hold(g, step, action)
                reason = refused or reason
        g.record.append(
            DriveEntry(
                step=step,
                at=iso(now()),
                action=action,
                status=status,
                reason=reason,
                climb_id=climb_id,
                ask_id=ask,
                ask_run=ask_run,
                cost_usd=call.cost_usd,
            )
        )
        g.record.journal("close", call.reservation)


def pending_holds(runs_root: Path, goal_id: str) -> list[tuple[Path, Ask]]:
    """Every hold ask of the goal still waiting for a person, with its folder."""
    root = goal_dir(runs_root, goal_id)
    found: list[tuple[Path, Ask]] = []
    for entry in GoalRecord(root).entries():
        if entry.status != "asked" or entry.ask_id is None:
            continue
        where = root if entry.ask_run is None else runs_root / entry.ask_run
        for ask in OwnerRecord(where).pending():
            if ask.id == entry.ask_id:
                found.append((where, ask))
    return found


def render_goal(runs_root: Path, goal_id: str) -> str:
    """The goal's steps, climbs and holds, from a fixed template."""
    root = goal_dir(runs_root, goal_id)
    record = GoalRecord(root)
    lines = [f"goal {goal_id}"]
    for entry in record.entries():
        what = {
            "climb": f"climb from {entry.action.template}"
            + (
                f" {'widening' if 'case_ids' in entry.action.overrides else 'after'} "
                f"{entry.action.source_climb}"
                if entry.action.source_climb
                else ""
            ),
            "hold": f"hold {entry.action.hold} {entry.action.subject}",
            "stop": "stop",
        }[entry.action.kind]
        line = f"  step {entry.step}: {what}: {entry.status}"
        if entry.climb_id:
            ledger = FileLedger(runs_root / entry.climb_id)
            terminal = ledger.load_state().terminal if ledger.exists() else None
            line += f" {entry.climb_id} ({terminal.kind if terminal else 'running'}"
            line += f", winner {terminal.winner_id})" if terminal and terminal.winner_id else ")"
        if entry.ask_id:
            line += f" ask {entry.ask_id}"
        if entry.reason:
            line += f": {entry.reason}"
        if entry.cost_usd:
            line += f" (driver ${entry.cost_usd:.4f})"
        lines.append(line)
    end = record.end()
    lines.append(f"ended: {end.kind}: {end.reason}" if end else "not ended")
    return "\n".join(lines) + "\n"
