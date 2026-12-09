"""Replay: recompute a finished climb's decisions from its run directory, with no inference.

    climb.json + cases.jsonl + ledger.jsonl + state.json ─▶ baseline ─▶ noise ─▶ each round's
    selection ─▶ held-out check ─▶ terminal, once under the rule the climb was run with
    (``recorded``) and once under the engine's rule today (``current``)

Nothing is run and nothing in the run directory is written. The recorded cells stand in for a
frozen case set: each stage reads the cells the climb recorded for it. The ``recorded`` rule
must reproduce the terminal on record, which is how the replay is checked against the engine.

What differs between the two rules:

    noise floor     recorded: |mean of base - mean of base-repeat|
                    current:  the mean per-case difference (`case_disagreement`)
    inconclusive    recorded: a cell the judge could not mark crashed its arm
                    current:  it is left out, up to the climb's `max_inconclusive_share`
    held-out        recorded: the round's selection is the winner
                    current:  the selection wins only when it beats the base on the held-out set
    verifier        recorded: the margin of the class the climb declared, if any
                    current:  the same, or, for a climb that declared none, the margin of the
                              class the replay is told the reward was verified by

A cell recorded before `inconclusive` existed is read as inconclusive when it crashed with its
agent cost measured and no criteria: under the runner of that time, only an error raised while
scoring left a measured agent cost behind.

When the current rule keeps a different arm than the record did, a later round's arms were
still proposed from the recorded one. The replay scores them against the arm the current rule
keeps and says so (`RoundVerdict.parent_differs`); what a proposer would have written from the
other parent cannot be replayed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from auto_hillclimb.core.aggregate import (
    aggregate_reward,
    case_disagreement,
    case_scores,
    cells_status,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.routing import route_failures
from auto_hillclimb.core.thresholds import held_out_verdict
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    Arm,
    Attempt,
    CaseResult,
    Climb,
    ClimbState,
    FailureRouting,
    LedgerRow,
    Pool,
    RoutedCase,
    Terminal,
    VerifierClass,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.strategies.race import RaceStrategy

__all__ = [
    "Replay",
    "ReplayVerdict",
    "RoundRouting",
    "RoundVerdict",
    "Rule",
    "render_replay",
    "render_routing",
    "replay_run",
    "route_run",
]

Rule = Literal["recorded", "current"]

_EPSILON = 1e-9


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RoundVerdict(_Frozen):
    round: int
    #: The arm the round's arms were compared with under this rule.
    base_id: str
    #: The arm they were proposed from, when that is not ``base_id``.
    parent_differs: str | None = None
    winner_id: str | None
    reason: str


class ReplayVerdict(_Frozen):
    rule: Rule
    #: The verifier class the rule read the climb with, and the margin it added.
    verifier: VerifierClass | None = None
    verifier_margin: float = 0.0
    noise_floor: float | None
    #: Cases of the noise reading whose scores differ between the base and its repeat.
    noise_cases: tuple[str, ...] = ()
    #: Cases both runs of the noise reading scored.
    noise_shared: int = 0
    #: The cells left out as inconclusive, ``arm case#trial``.
    inconclusive: tuple[str, ...] = ()
    rounds: tuple[RoundVerdict, ...] = ()
    #: Why the held-out set did not confirm the rounds' last selection; empty when it did or
    #: was not asked to.
    unconfirmed: str = ""
    terminal: Terminal | None
    #: Climb fields the current rule read as declared for this replay (`replay_run`).
    declared: tuple[str, ...] = ()


class Replay(_Frozen):
    climb_id: str
    recorded: Terminal | None
    recorded_noise_floor: float | None
    #: What the recorded cells were charged without a measured cost (their reservation).
    estimated_usd: float
    old: ReplayVerdict
    new: ReplayVerdict

    @property
    def reproduces_record(self) -> bool:
        return self.old.terminal == self.recorded

    @property
    def changed(self) -> bool:
        return self.old.terminal != self.new.terminal


def _upgrade(cell: CaseResult) -> CaseResult:
    if (
        cell.status == "crashed"
        and not cell.cost_estimated
        and not cell.criteria
        and cell.reward is None
    ):
        return cell.model_copy(update={"status": "inconclusive"})
    return cell


def _not_measured(climb: Climb) -> str:
    return (
        "no arm cleared the noise reading"
        if climb.noise_reading == "repeat"
        else "the noise reading was not measured, so no arm could be selected"
    )


class _Replayer:
    def __init__(
        self,
        climb: Climb,
        state: ClimbState,
        cells: Sequence[CaseResult],
        rows: Sequence[LedgerRow],
        rule: Rule,
        verifier: VerifierClass | None = None,
        declared: tuple[str, ...] = (),
    ) -> None:
        self._declared = declared
        self._climb = climb
        self._verifier = climb.verifier or (verifier if rule == "current" else None)
        self._margin = climb.verifier_margin(self._verifier)
        self._state = state
        self._rule: Rule = rule
        self._cells = [_upgrade(c) for c in cells] if rule == "current" else list(cells)
        self._rows = list(rows)
        self._share = climb.max_inconclusive_share if rule == "current" else 0.0
        self._inconclusive: list[str] = []

    def _results(self, arm_id: str, held_out: bool) -> tuple[CaseResult, ...]:
        return tuple(
            c for c in self._cells if c.arm_id == arm_id and (c.split == "held_out") == held_out
        )

    def _attempt(self, arm_id: str, round_number: int, held_out: bool = False) -> Attempt:
        results = self._results(arm_id, held_out)
        recorded = next(
            (r for r in self._rows if r.arm_id == arm_id and (r.stage == "finalise") == held_out),
            None,
        )
        if recorded is not None and recorded.status == "stopped":
            status, reason = "stopped", recorded.reason
        else:
            status, reason = cells_status(results, self._share)
        for cell in results:
            name = f"{arm_id} {cell.case_id}#{cell.trial}"
            if cell.status == "inconclusive" and name not in self._inconclusive:
                self._inconclusive.append(name)
        return Attempt(
            arm_id=arm_id,
            round=round_number,
            stage="finalise" if held_out else "full",
            status=status,
            case_results=results,
            mean_reward=aggregate_reward(results, self._climb.aggregate),
            # Ties go to the cheaper arm: the cost is the engine's, rounded the same way.
            cost_usd=round(sum(c.cost_usd for c in results), 6),
            reason=reason,
        )

    def _noise(self, base: Attempt, repeat: Attempt) -> tuple[float | None, tuple[str, ...], int]:
        """The floor under this rule, the cases whose scores differ, and how many were shared."""
        how = self._climb.aggregate
        if self._rule == "recorded":
            assert base.mean_reward is not None and repeat.mean_reward is not None
            floor: float | None = abs(base.mean_reward - repeat.mean_reward)
        else:
            floor = case_disagreement(base.case_results, repeat.case_results, how)
        a, b = case_scores(base.case_results, how), case_scores(repeat.case_results, how)
        shared = a.keys() & b.keys()
        differ = tuple(sorted(c for c in shared if abs(a[c] - b[c]) > _EPSILON))
        return floor, differ, len(shared)

    def verdict(self) -> ReplayVerdict:
        climb, state = self._climb, self._state
        bases = (
            (BASE_ARM_ID, BASE_REPEAT_ARM_ID) if climb.noise_reading == "repeat" else (BASE_ARM_ID,)
        )
        baseline = {arm_id: self._attempt(arm_id, 0) for arm_id in bases}
        broken = [a for a in baseline.values() if a.status != "scored" or a.mean_reward is None]
        if broken:
            # An unfinished climb, or one the cap stopped, keeps the terminal it has.
            stopped = any(a.status == "stopped" for a in broken)
            return self._finish(
                None,
                (),
                0,
                (),
                (None if state.terminal is None else self._ended(state.terminal))
                if stopped or state.terminal is None
                else Terminal(
                    kind="failed",
                    reason="BaselineFailed: the base arm was not scored on every case: "
                    + ", ".join(f"{a.arm_id} {a.status}" for a in broken),
                ),
            )
        floor: float | None = None
        differ: tuple[str, ...] = ()
        shared = 0
        if climb.noise_reading == "repeat":
            floor, differ, shared = self._noise(baseline[BASE_ARM_ID], baseline[BASE_REPEAT_ARM_ID])

        strategy = RaceStrategy(
            arms_per_round=climb.arms_per_round,
            min_effect=climb.min_effect,
            control=climb.control,
            comparison_slots=climb.comparison_slots,
            aggregate=climb.aggregate,
            groups=state.groups or None,
            margin=self._margin,
            thresholds=climb.thresholds,
            goal=climb.goal,
        )
        base_arm = Arm(id=BASE_ARM_ID, kind="base", fingerprint="")
        pool = Pool(base_id=BASE_ARM_ID, arms=(base_arm,), attempts=(baseline[BASE_ARM_ID],))
        rounds: list[RoundVerdict] = []
        for round in sorted({r.round for r in self._rows if r.stage == "full"}):
            entrants = [r for r in self._rows if r.stage == "full" and r.round == round]
            arms = tuple(
                Arm(
                    id=r.arm_id,
                    parent_id=r.parent_id,
                    kind="control" if r.kind == "control" else "candidate",
                    fingerprint=r.fingerprint,
                )
                for r in entrants
            )
            attempts = tuple(self._attempt(arm.id, round) for arm in arms)
            entered = Pool(base_id=pool.base_id, arms=(*pool.arms, *arms), attempts=pool.attempts)
            selection = strategy.select(entered, attempts, floor)
            parents = {arm.parent_id for arm in arms if arm.kind == "candidate"}
            parent = next(iter(parents)) if len(parents) == 1 else None
            rounds.append(
                RoundVerdict(
                    round=round,
                    base_id=pool.base_id,
                    parent_differs=parent if parent not in (None, pool.base_id) else None,
                    winner_id=selection.winner_id,
                    reason=selection.reason,
                )
            )
            pool = Pool(
                base_id=selection.winner_id or pool.base_id,
                arms=entered.arms,
                attempts=(*pool.attempts, *attempts),
            )

        if state.terminal is not None and state.terminal.kind == "stopped":
            return self._finish(floor, differ, shared, tuple(rounds), self._ended(state.terminal))
        winner = None if pool.base_id == BASE_ARM_ID else pool.base_id
        unconfirmed = ""
        if winner is not None and self._rule == "current":
            unconfirmed = self._held_out(winner)
            if unconfirmed:
                winner = None
        if state.terminal is None:
            return self._finish(floor, differ, shared, tuple(rounds), None, unconfirmed)
        reason = (
            "a winner cleared the noise reading" if winner else unconfirmed or _not_measured(climb)
        )
        return self._finish(
            floor,
            differ,
            shared,
            tuple(rounds),
            Terminal(kind="reported", reason=reason, winner_id=winner),
            unconfirmed,
        )

    def _ended(self, terminal: Terminal) -> Terminal:
        """A stopped or failed terminal as this rule writes it. Before ``leader_id`` existed the
        engine put such a climb's unconfirmed incumbent in ``winner_id``; the current rule
        names it the leader instead."""
        if self._rule == "recorded" or terminal.kind == "reported" or not terminal.winner_id:
            return terminal
        return terminal.model_copy(
            update={"winner_id": None, "leader_id": terminal.leader_id or terminal.winner_id}
        )

    def _held_out(self, winner: str) -> str:
        """Why the held-out set does not confirm ``winner``; empty when it does or there is no
        held-out set."""
        if not any(c.split == "held_out" for c in self._cells):
            return ""
        base, won = self._attempt(BASE_ARM_ID, 0, True), self._attempt(winner, 0, True)
        if not won.case_results:
            return (
                f"{winner} cleared the noise reading and was never scored on the held-out set, "
                "so it is not the winner"
            )
        return held_out_verdict(winner, base, won, self._climb)

    def _finish(
        self,
        floor: float | None,
        differ: tuple[str, ...],
        shared: int,
        rounds: tuple[RoundVerdict, ...],
        terminal: Terminal | None,
        unconfirmed: str = "",
    ) -> ReplayVerdict:
        return ReplayVerdict(
            rule=self._rule,
            verifier=self._verifier,
            verifier_margin=self._margin,
            noise_floor=floor,
            noise_cases=differ,
            noise_shared=shared,
            inconclusive=tuple(self._inconclusive),
            rounds=rounds,
            unconfirmed=unconfirmed,
            terminal=terminal,
            declared=self._declared,
        )


#: The fields a replay may read a recorded climb as if it had declared: the ones that change
#: only how recorded cells are judged, never which cells were run.
DECLARABLE = ("thresholds", "goal")


def replay_run(
    run_dir: Path,
    verifier: VerifierClass | None = None,
    declare: Mapping[str, JsonValue] | None = None,
) -> Replay:
    """Both rules' decisions for the climb recorded in ``run_dir``. ``verifier``: how its
    reward was verified, for a climb that declared none; the current rule reads it so.
    ``declare``: climb fields (`DECLARABLE`) the current rule reads as declared."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    cells, rows = ledger.case_results(), ledger.rows()
    declared = dict(declare or {})
    stray = sorted(set(declared) - set(DECLARABLE))
    if stray:
        raise ClimbRefused(f"not a field a replay may declare: {', '.join(stray)}")
    try:
        current = Climb.model_validate({**climb.model_dump(mode="json"), **declared})
    except ValidationError as exc:
        raise ClimbRefused(f"the declared fields are malformed: {exc}") from exc
    return Replay(
        climb_id=climb.id,
        recorded=state.terminal,
        recorded_noise_floor=state.noise_floor,
        estimated_usd=round(sum(c.cost_usd for c in cells if c.cost_estimated), 6),
        old=_Replayer(climb, state, cells, rows, "recorded").verdict(),
        new=_Replayer(
            current, state, cells, rows, "current", verifier, tuple(sorted(declared))
        ).verdict(),
    )


def _floor(verdict: ReplayVerdict) -> str:
    if verdict.noise_floor is None:
        return "not measured"
    return (
        f"{verdict.noise_floor:.4f}  ({len(verdict.noise_cases)} of {verdict.noise_shared} "
        "cases differ between base and base-repeat)"
    )


def _number(value: float | None) -> str:
    return "not measured" if value is None else f"{value:.4f}"


def _terminal(terminal: Terminal | None) -> str:
    if terminal is None:
        return "no terminal (the climb was not finished)"
    leader = f", leader {terminal.leader_id}" if terminal.leader_id else ""
    return f"{terminal.kind}, winner {terminal.winner_id or 'none'}{leader}: {terminal.reason}"


def render_replay(replay: Replay) -> str:
    """The replay as text: the record, then each rule's decisions, then what changed."""
    lines = [
        f"climb      {replay.climb_id}",
        f"recorded   {_terminal(replay.recorded)}",
        f"           noise {_number(replay.recorded_noise_floor)}; "
        f"charged as estimates ${replay.estimated_usd:.4f}",
    ]
    for verdict in (replay.old, replay.new):
        lines += ["", f"{verdict.rule} rule", f"  noise      {_floor(verdict)}"]
        if verdict.declared:
            lines.append(f"  declared   {', '.join(verdict.declared)}")
        if verdict.verifier is not None:
            lines.append(f"  verifier   {verdict.verifier} (margin {verdict.verifier_margin:.4f})")
        if verdict.noise_cases:
            lines.append(f"             cases that differ: {', '.join(verdict.noise_cases)}")
        if verdict.inconclusive:
            lines.append(
                f"  inconclusive {len(verdict.inconclusive)}: {', '.join(verdict.inconclusive)}"
            )
        for r in verdict.rounds:
            note = f" (its arms were proposed from {r.parent_differs})" if r.parent_differs else ""
            lines.append(f"  round {r.round} against {r.base_id}{note}: {r.reason}")
        if verdict.unconfirmed:
            lines.append(f"  held-out   {verdict.unconfirmed}")
        lines.append(f"  terminal   {_terminal(verdict.terminal)}")
    lines += [
        "",
        f"the recorded rule reproduces the record: {'yes' if replay.reproduces_record else 'NO'}",
        f"the verdict changes under the current rule: {'yes' if replay.changed else 'no'}",
    ]
    return "\n".join(lines)


class RoundRouting(_Frozen):
    #: The round whose proposer call the routing comes before; None: over every cell, the
    #: held-out set included, as the climb ended.
    round: int | None
    cases: tuple[RoutedCase, ...]


def _arm_round(arm_id: str) -> int:
    head = arm_id.partition("-")[0]
    return int(head[1:]) if head.startswith("r") and head[1:].isdigit() else 0


def route_run(run_dir: Path, routing: FailureRouting | None = None) -> tuple[RoundRouting, ...]:
    """How the failed cases of a recorded climb route with the deterministic signals: before
    each round's proposer call, over what that call would have been shown (the development
    cells of the arms of earlier rounds), and once over every cell. ``routing``: the
    settings, when the climb declared none (default: `FailureRouting`'s defaults)."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    settings = climb.failure_routing or routing or FailureRouting()
    # A carry-over cell runs an arm on another model: not one of the race's runs.
    cells = [c for c in ledger.case_results() if "@" not in c.arm_id]
    rounds = sorted(
        {p.round for p in state.proposals}
        | {r.round for r in ledger.rows() if r.round > 0 and r.stage != "finalise"}
    )
    out = [
        RoundRouting(
            round=round,
            cases=route_failures(
                [c for c in cells if c.split != "held_out" and _arm_round(c.arm_id) < round],
                settings,
            ),
        )
        for round in rounds
    ]
    out.append(RoundRouting(round=None, cases=route_failures(cells, settings)))
    return tuple(out)


def render_routing(climb_id: str, routing: Sequence[RoundRouting]) -> str:
    lines = [f"climb      {climb_id}"]
    for step in routing:
        when = (
            f"before round {step.round}'s proposer call"
            if step.round is not None
            else "over every cell, the held-out set included"
        )
        lines += ["", f"{when}: {len(step.cases)} failed case(s)"]
        lines += [
            f"  {c.case_id}  {c.route}  {c.signal}  {c.failed_cells}/{c.cells} cells  "
            f"{', '.join(c.arms)}"
            for c in step.cases
        ]
    return "\n".join(lines)
