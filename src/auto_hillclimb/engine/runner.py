"""The choke point: every evaluation cell, every proposer and classifier call, every auto
steering driver call and every simulated owner's model call reserves spend here before it
starts and settles here after it ends. Nothing else in the package touches the gate.

In mode ``auto`` a cell's own model calls go through here too (`CellCalls`): each one
reserves inside the cell's ceiling before it starts, under the loop's caps, and settles after;
the cell then settles at the gate with their sum. In mode ``interactive`` a simulated user's
replies are priced here and charged to the cell (`MeteredUser`).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from auto_hillclimb.core.auto import DriverTurn, DriverView
from auto_hillclimb.core.decisions import OwnerTurn, OwnerView
from auto_hillclimb.core.errors import (
    BudgetExhausted,
    ClimbPaused,
    LoopStopped,
    TargetError,
    UnpricedModel,
)
from auto_hillclimb.core.loop import (
    LOOP_FACTS,
    LoopCap,
    NestedRecord,
    NestedReply,
    NestedRequest,
    loop_facts,
)
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    Composer,
    Conversing,
    Driver,
    FailureClassifier,
    LedgerStore,
    LoopRunner,
    Meter,
    OwnerSimulator,
    Proposer,
    Reflector,
    SpendGate,
    TargetAdapter,
    UserSimulator,
    UserSource,
)
from auto_hillclimb.core.reward import Reward
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CLASSIFIER_KEY,
    DRIVER_KEY,
    OWNER_KEY,
    PROPOSER_KEY,
    Budget,
    CaseInput,
    CaseResult,
    CaseScore,
    CellKey,
    Classification,
    FailureRoute,
    Limits,
    ProposerBrief,
    ProposerResult,
    ReflectBrief,
    Reflection,
    Reservation,
    RunMode,
    RunOutcome,
    UsageRow,
    Variant,
)
from auto_hillclimb.core.users import (
    USER_CALLS_FILE,
    UserCall,
    UserReply,
    UserRequest,
    user_calls_file,
)

__all__ = [
    "Batch",
    "Cell",
    "CellCalls",
    "ClassifierCall",
    "DriverCall",
    "MeteredUser",
    "OwnerCallResult",
    "ProposerCall",
    "ReflectCall",
    "Runner",
    "classifier_key",
    "compose_key",
    "drive_call",
    "driver_key",
    "owner_call",
    "owner_key",
    "proposer_key",
    "reflect_key",
]

_EPSILON = 1e-9


def _unpriced(exc: UnpricedModel) -> str:
    return f"its usage could not be priced (no price for model {exc.model!r})"


@dataclass(frozen=True)
class Cell:
    variant: Variant
    case: Case
    trial: int

    @property
    def key(self) -> CellKey:
        return (self.variant.arm_id, self.case.id, self.trial)


@dataclass(frozen=True)
class Batch:
    results: dict[CellKey, CaseResult]
    #: True when the cap could not cover a cell: some asked-for cells have no result.
    exhausted: bool
    #: True when a cell cost more than was reserved and took the spend past the cap.
    over_cap: bool = False
    #: True when the operator's limit on new cells, or the pause hook, left some asked-for
    #: cells unstarted.
    paused: bool = False
    #: What the pause hook said, when it was the hook that paused the batch.
    pause_reason: str = ""
    wall_refused: bool = False


def _refusal(gate: SpendGate, spend_reason: str) -> BudgetExhausted:
    if gate.wall_refused:
        return BudgetExhausted("the wall-time bound (max_wall_s) was reached")
    return BudgetExhausted(spend_reason)


def proposer_key(epoch: int) -> CellKey:
    """The reservation key of an epoch's proposer call. ``round-<n>`` is the spelling it was
    first written with in ``reservations.jsonl``: a resumed run matches its open calls on it."""
    return (PROPOSER_KEY, f"round-{epoch}", 0)


def classifier_key(epoch: int, stage: str, case_id: str) -> CellKey:
    """The reservation key of one classifier call: one per case, epoch and stage."""
    return (CLASSIFIER_KEY, f"{stage}-{epoch}:{case_id}", 0)


@dataclass(frozen=True)
class ClassifierCall:
    route: FailureRoute | None
    cost_usd: float
    error: str | None


@dataclass(frozen=True)
class ProposerCall:
    result: ProposerResult | None
    cost_usd: float
    error: str | None


@dataclass(frozen=True)
class ReflectCall:
    reflection: Reflection | None
    cost_usd: float
    error: str | None


def compose_key(epoch: int) -> CellKey:
    """The reservation key of one compose call: a proposer call, one per epoch."""
    return (PROPOSER_KEY, f"compose-{epoch}", 0)


def reflect_key(epoch: int) -> CellKey:
    """The reservation key of one reflect call: a proposer call, one per epoch."""
    return (PROPOSER_KEY, f"reflect-{epoch}", 0)


class CellCalls:
    """The nested model calls of one cell (`core.ports.NestedCalls`): each reserves its
    estimate inside the cell's ``ceiling`` before it starts, under the loop's caps, and settles
    what it cost after. A cap that would be passed stops the call before it starts
    (`LoopStopped`), and every later call of the run with it. Records go to the ledger as they
    happen, so a cell whose process died keeps what it spent; a call an earlier attempt
    settled is given back from its record and counted at its recorded cost, never made again,
    so the cell records what an uninterrupted run would."""

    def __init__(
        self,
        key: CellKey,
        *,
        ceiling: float,
        limits: Limits,
        meter: Meter,
        ledger: LedgerStore,
    ) -> None:
        self._key = key
        self._ceiling = ceiling
        self._limits = limits
        self._meter = meter
        self._ledger = ledger
        earlier = list(ledger.nested(key))
        self.attempt = 1 + max((r.attempt for r in earlier), default=0)
        self._recorded = {
            (r.call_id, r.request_hash): r for r in earlier if r.status in ("settled", "replayed")
        }
        self._depth: dict[str, int] = {}
        self._children: dict[str, int] = {}
        self._made = 0
        self._spent = 0.0
        self._in_flight = 0.0
        self._stopped: LoopCap | None = None
        self.records: list[NestedRecord] = []

    @property
    def spent_usd(self) -> float:
        """What this attempt's calls cost, settled and in flight at what they reserved."""
        return round(self._spent + self._in_flight, 6)

    @property
    def stopped_by(self) -> LoopCap | None:
        return self._stopped

    def _record(self, record: NestedRecord) -> None:
        self.records.append(record)
        self._ledger.add_nested(self._key, record)

    def _cap(self, request: NestedRequest, depth: int) -> tuple[LoopCap, str] | None:
        limits = self._limits
        if self._stopped is not None:
            return self._stopped, f"the loop was stopped earlier by {self._stopped}"
        if limits.max_steps is not None and self._made >= limits.max_steps:
            return "max_steps", f"{self._made} model calls made, max_steps is {limits.max_steps}"
        if limits.max_depth is not None and depth > limits.max_depth:
            return "max_depth", f"depth {depth} is past max_depth {limits.max_depth}"
        parent = request.parent_id
        if (
            parent is not None
            and limits.max_fan_out is not None
            and self._children.get(parent, 0) >= limits.max_fan_out
        ):
            return "max_fan_out", (
                f"call {parent} made {self._children[parent]} calls, "
                f"max_fan_out is {limits.max_fan_out}"
            )
        if self._spent + self._in_flight + request.estimate_usd > self._ceiling + _EPSILON:
            return "cell_ceiling", (
                f"the call may cost {request.estimate_usd:g} and the cell has "
                f"{max(self._ceiling - self._spent - self._in_flight, 0.0):g} of its "
                f"{self._ceiling:g} ceiling left"
            )
        return None

    async def call(
        self, request: NestedRequest, make: Callable[[], Awaitable[NestedReply]]
    ) -> NestedReply:
        if request.call_id in self._depth:
            raise ValueError(f"nested call {request.call_id!r} was already made in this run")
        if request.parent_id is not None and request.parent_id not in self._depth:
            raise ValueError(
                f"nested call {request.call_id!r} names a parent this run never made: "
                f"{request.parent_id!r}"
            )
        depth = 1 if request.parent_id is None else self._depth[request.parent_id] + 1
        base = {
            "attempt": self.attempt,
            "call_id": request.call_id,
            "parent_id": request.parent_id,
            "depth": depth,
            "model": request.model,
            "request_hash": request.request_hash,
        }
        refused = self._cap(request, depth)
        if refused is not None:
            cap, why = refused
            self._stopped = cap
            self._record(NestedRecord(**base, status="refused", stopped_by=cap, error=why))
            raise LoopStopped(cap, f"nested call {request.call_id} refused: {why}")
        self._depth[request.call_id] = depth
        if request.parent_id is not None:
            self._children[request.parent_id] = self._children.get(request.parent_id, 0) + 1
        self._made += 1
        earlier = self._recorded.get((request.call_id, request.request_hash))
        if earlier is not None:
            # Not made again, and counted at its recorded cost: the cell then records what an
            # uninterrupted run would (its lost reservation was charged at the gate as well).
            self._spent += earlier.cost_usd
            self._record(
                NestedRecord(
                    **base,
                    status="replayed",
                    cost_usd=earlier.cost_usd,
                    usage=earlier.usage,
                    text=earlier.text,
                )
            )
            return NestedReply(text=earlier.text, usage=earlier.usage, cost_usd=earlier.cost_usd)
        reserved = request.estimate_usd
        self._in_flight += reserved
        try:
            reply = await make()
        except BaseException as exc:
            self._in_flight -= reserved
            usage = exc.usage if isinstance(exc, TargetError) and exc.usage is not None else None
            cost, note = self._charge(usage, None, reserved)
            self._spent += cost
            self._record(
                NestedRecord(
                    **base,
                    status="failed",
                    reserved_usd=reserved,
                    cost_usd=cost,
                    usage=usage or (),
                    error=f"{type(exc).__name__}{f': {exc}' if str(exc) else ''}{note}",
                )
            )
            raise
        self._in_flight -= reserved
        cost, note = self._charge(reply.usage, reply.cost_usd, reserved)
        self._spent += cost
        self._record(
            NestedRecord(
                **base,
                status="settled",
                reserved_usd=reserved,
                cost_usd=cost,
                usage=reply.usage,
                text=reply.text,
                error=note.removeprefix("; ") or None,
            )
        )
        return reply.model_copy(update={"cost_usd": cost})

    def _charge(
        self, usage: Sequence[UsageRow] | None, reported: float | None, reserved: float
    ) -> tuple[float, str]:
        """What a call is charged: what it reported, else its usage priced, else (no usage
        known, or a model with no price) what was reserved for it."""
        if reported is not None:
            return round(reported, 6), ""
        if usage is None:
            return reserved, "; it is charged what was reserved"
        try:
            return round(self._meter.cost(usage), 6), ""
        except UnpricedModel as exc:
            return reserved, f"; {_unpriced(exc)}, so it is charged what was reserved"


class MeteredUser:
    """A simulated user as the engine hands it to a target in an interactive cell. Each reply
    is priced by the meter (its usage rows, role ``user``, or the cost it reports), added to
    the cell's cost and appended to ``record`` (`core.users.UserCall`). A cell run again
    after an interruption is given the replies its earlier run recorded, in order, and the
    simulator is told them (`UserSimulator.heard`) instead of asked again: no recorded reply
    is asked for twice, and none is charged twice (the interrupted run's reservation was).
    ``earlier``: where a run directory written before the record moved out of the cell's
    folder holds it (`core.users.user_calls_file`); its replies come first, then
    ``record``'s. It is read, never written or moved."""

    def __init__(
        self, inner: UserSimulator, meter: Meter, record: Path, earlier: Path | None = None
    ) -> None:
        self._inner = inner
        self._meter = meter
        self._record = record
        self._recorded: list[UserCall] = [
            UserCall.model_validate_json(line)
            for path in (earlier, record)
            if path is not None and path.is_file()
            for line in path.read_text("utf-8").splitlines()
            if line.strip()
        ]
        self._n = 0
        #: What this run's replies cost; a replayed reply costs nothing here.
        self.cost_usd = 0.0
        self.usage: list[UsageRow] = []
        #: How many replies were taken from the record instead of asked for.
        self.replayed = 0

    async def reply(self, request: UserRequest) -> UserReply:
        n = self._n
        self._n += 1
        if n < len(self._recorded):
            reply = self._recorded[n].reply
            self._inner.heard(request, reply)
            self.replayed += 1
            return reply
        reply = await self._inner.reply(request)
        cost = round(self._meter.cost(reply.usage) if reply.cost_usd is None else reply.cost_usd, 6)
        self.cost_usd = round(self.cost_usd + cost, 6)
        self.usage.extend(reply.usage)
        self._record.parent.mkdir(parents=True, exist_ok=True)
        line = UserCall(n=n, request=request, reply=reply, cost_usd=cost).model_dump(mode="json")
        with self._record.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line, sort_keys=True) + "\n")
        return reply

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        self._inner.heard(request, reply)


class Runner:
    def __init__(
        self,
        *,
        target: TargetAdapter,
        benchmark: BenchmarkAdapter,
        reward: Reward,
        gate: SpendGate,
        meter: Meter,
        ledger: LedgerStore,
        budget: Budget,
        clock: Callable[[], float] = time.monotonic,
        max_new_cells: int | None = None,
        pause: Callable[[CellKey], str | None] | None = None,
        mode: RunMode = "workflow",
        users: UserSource | None = None,
    ) -> None:
        """``mode`` ``auto`` with a target that runs its own loop through the choke point
        (`LoopRunner`): each cell's model calls are metered one by one (`CellCalls`).
        ``max_new_cells``: the most cells this process may start (None: no limit). Once
        they have run, the next cell or proposer call pauses the climb instead of starting.
        ``pause``: asked with the key of each cell and proposer call before it starts; a
        reason pauses the climb there. A call already started is never stopped.
        ``mode``: ``interactive`` plays each cell as a conversation with a simulated user
        from ``users``, metered here (`MeteredUser`)."""
        self._mode: RunMode = mode
        self._users = users
        self._max_new_cells = max_new_cells
        self._pause = pause
        self._started = 0
        self._target = target
        self._benchmark = benchmark
        self._reward = reward
        self._gate = gate
        self._meter = meter
        self._ledger = ledger
        self._budget = budget
        self._clock = clock

    async def run(self, cells: Sequence[Cell]) -> Batch:
        """Run every cell that has no recorded result; a recorded cell is never run again."""
        done = {result.key: result for result in self._ledger.case_results()}
        todo = [cell for cell in cells if cell.key not in done]
        semaphore = asyncio.Semaphore(self._budget.concurrency)
        exhausted = False
        wall_refused = False
        paused = False
        pause_reason = ""

        async def one(cell: Cell) -> CaseResult | None:
            nonlocal exhausted, wall_refused, paused, pause_reason
            async with semaphore:
                if exhausted or paused:
                    return None
                if self._allowance_spent():
                    paused = True
                    return None
                held = self._pause(cell.key) if self._pause is not None else None
                if held:
                    paused, pause_reason = True, held
                    return None
                self._started += 1
                reservation = self._gate.reserve(cell.key)
                if reservation is None:
                    exhausted = True
                    wall_refused = self._gate.wall_refused
                    return None
                try:
                    result = await self._cell(cell, reservation)
                except BaseException:
                    # Left open in the journal when it was opened: a resume charges it.
                    self._gate.release(reservation)
                    raise
                self._ledger.append_case(result)
                self._gate.settle(reservation, result.cost_usd)
                self._ledger.journal("close", reservation)
                return result

        tasks = [asyncio.ensure_future(one(cell)) for cell in todo]
        try:
            finished = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        results = {cell.key: done[cell.key] for cell in cells if cell.key in done}
        results.update({result.key: result for result in finished if result is not None})
        over_cap = self._gate.spent_usd > self._gate.cap_usd + _EPSILON
        return Batch(
            results=results,
            exhausted=exhausted,
            wall_refused=wall_refused,
            over_cap=over_cap,
            paused=paused,
            pause_reason=pause_reason,
        )

    def _allowance_spent(self) -> bool:
        return self._max_new_cells is not None and self._started >= self._max_new_cells

    async def _cell(self, cell: Cell, reservation: Reservation) -> CaseResult:
        started = self._clock()
        ceiling = self._budget.cell_ceiling_usd or reservation.amount
        limits = Limits(
            timeout_s=self._budget.case_timeout_s,
            max_cost_usd=ceiling,
            max_turns=self._budget.max_turns,
            max_consecutive_errors=self._budget.max_consecutive_errors,
            max_total_errors=self._budget.max_total_errors,
            max_depth=self._budget.max_depth,
            max_fan_out=self._budget.max_fan_out,
            max_steps=self._budget.max_steps,
        )
        calls = (
            CellCalls(
                cell.key, ceiling=ceiling, limits=limits, meter=self._meter, ledger=self._ledger
            )
            if self._mode == "auto" and isinstance(self._target, LoopRunner)
            else None
        )
        outcome: RunOutcome | None = None
        score: CaseScore | None = None
        agent_cost: float | None = None
        judge_cost = 0.0
        error: str | None = None
        timed_out = False
        staged: CaseInput | None = None
        failed_usage: tuple[UsageRow, ...] = ()
        user: MeteredUser | None = None
        try:
            # Off the event loop: a benchmark that builds and starts an environment blocks.
            staged = await asyncio.to_thread(
                self._benchmark.stage, cell.case, self._ledger.cell_dir(cell.key)
            )
            case_input = staged.model_copy(update={"trial": cell.trial})
            # From here the cell may spend: a process that dies before it is settled leaves
            # this entry open, and the next run charges its reservation.
            self._ledger.journal("open", reservation)
            if self._mode == "interactive":
                user = self._user(cell, case_input)
                assert isinstance(self._target, Conversing)
                run = self._target.converse(cell.variant, case_input, limits, user)
            elif calls is not None:
                run = cast(LoopRunner, self._target).run_loop(
                    cell.variant, case_input, limits, calls
                )
            else:
                run = self._target.run_case(cell.variant, case_input, limits)
            ran = await asyncio.wait_for(run, limits.timeout_s)
            if calls is not None:
                ran = self._with_nested(ran, calls)
            outcome = ran.model_copy(update={"workdir": staged.workdir})
            self._ledger.save_output(cell.key, outcome.output)
            agent_cost = self._price(outcome.cost_usd, outcome)
            spent = agent_cost + (user.cost_usd if user is not None else 0.0)
            left = limits.model_copy(update={"max_cost_usd": max(ceiling - spent, 0.0)})
            score = await self._benchmark.score(cell.case, outcome, left)
            judge_cost = self._price(score.cost_usd, score)
        except TimeoutError:
            timed_out = True
            error = f"no result within {limits.timeout_s:g}s"
            if calls is not None:
                # A call cut off in flight is charged what was reserved for it.
                failed_usage = tuple(row for r in calls.records for row in r.usage)
                agent_cost = calls.spent_usd
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if staged is None:
                # Staging failed: the target was never called, so no model was.
                agent_cost = 0.0
            elif outcome is None and calls is not None:
                # Every model call of the loop went through the choke point: its cost is known.
                failed_usage = tuple(row for r in calls.records for row in r.usage)
                agent_cost = calls.spent_usd
            elif outcome is None and isinstance(exc, TargetError) and exc.usage is not None:
                failed_usage = exc.usage
                try:
                    agent_cost = round(self._meter.cost(failed_usage), 6)
                except UnpricedModel as unpriced:
                    error += f"; {_unpriced(unpriced)}, so it is charged what was reserved"
        finally:
            # Also on a cancellation: whatever the case was staged in is given back.
            if staged is not None:
                self._benchmark.release(staged)
        usage = [
            *(outcome.usage if outcome else failed_usage),
            *(score.usage if score else ()),
            *(user.usage if user is not None else ()),
        ]
        result = CaseResult(
            arm_id=cell.variant.arm_id,
            case_id=cell.case.id,
            trial=cell.trial,
            route=cell.case.route,
            split=cell.case.split,
            status="timeout"
            if timed_out
            else "inconclusive"
            if error and outcome is not None and score is None
            else "crashed"
            if error
            else "scored",
            criteria=score.criteria if score else (),
            gates=score.gates if score else {},
            # A run that ended without a known cost is charged what was reserved for it.
            agent_cost_usd=reservation.amount if agent_cost is None else agent_cost,
            judge_cost_usd=judge_cost,
            user_cost_usd=user.cost_usd if user is not None else 0.0,
            cost_estimated=agent_cost is None,
            input_tokens=sum(row.input_tokens for row in usage),
            output_tokens=sum(row.output_tokens for row in usage),
            wall_time_s=round(self._clock() - started, 3),
            trace_path=outcome.trace_path if outcome else None,
            error=error,
            facts=outcome.facts if outcome else {},
        )
        if result.cost_usd > ceiling + _EPSILON:
            result = result.model_copy(update={"over_ceiling": True})
            self._ledger.event(
                "cell_over_ceiling",
                {
                    "arm": result.arm_id,
                    "case": result.case_id,
                    "trial": result.trial,
                    "cost_usd": round(result.cost_usd, 6),
                    "ceiling_usd": round(ceiling, 6),
                    "reserved_usd": round(reservation.amount, 6),
                },
            )
        if result.status != "scored":
            return result
        return result.model_copy(update={"reward": self._reward.compute(result)})

    def _with_nested(self, outcome: RunOutcome, calls: CellCalls) -> RunOutcome:
        """A loop's outcome with its nested calls added: their usage rows, their cost on top
        of what the loop spent outside them, and the loop facts. A target fact named like a
        loop fact is a `ValueError`: the cell crashes."""
        shadowed = sorted(set(outcome.facts) & set(LOOP_FACTS))
        if shadowed:
            raise ValueError(f"a target's own facts may not take a loop fact's name: {shadowed}")
        own = self._price(outcome.cost_usd, outcome)
        return outcome.model_copy(
            update={
                "usage": (*outcome.usage, *(u for r in calls.records for u in r.usage)),
                "cost_usd": round(own + calls.spent_usd, 6),
                "facts": {**outcome.facts, **loop_facts(calls.records)},
            }
        )

    def _user(self, cell: Cell, case: CaseInput) -> MeteredUser:
        """The cell's simulated user, metered and recorded beside the cell's folder, out of
        the agent's reach; a record a run directory written before holds inside the folder is
        read first."""
        if self._users is None or not isinstance(self._target, Conversing):
            raise TargetError(
                "an interactive cell needs a simulated user and a target that converses"
            )
        folder = self._ledger.cell_dir(cell.key)
        return MeteredUser(
            self._users.simulator(case),
            self._meter,
            user_calls_file(folder),
            earlier=folder / USER_CALLS_FILE,
        )

    def _price(self, reported: float | None, source: RunOutcome | CaseScore) -> float:
        """What a call cost: what it reported, else its usage priced. Raises `UnpricedModel`."""
        return round(self._meter.cost(source.usage) if reported is None else reported, 6)

    def _open_call(self, key: CellKey, what: str, uncovered: str) -> Reservation:
        """Pause, refuse or reserve one proposer-rated call (``what`` names it in a pause) and
        journal its reservation open."""
        if self._allowance_spent():
            raise ClimbPaused(
                f"paused before {what}: this run was limited to {self._max_new_cells} new cell(s)"
            )
        held = self._pause(key) if self._pause is not None else None
        if held:
            raise ClimbPaused(f"paused before {what}: {held}")
        reservation = self._gate.reserve(key)
        if reservation is None:
            raise _refusal(self._gate, f"the spend cap cannot cover the next {uncovered}")
        self._ledger.journal("open", reservation)
        return reservation

    async def propose(
        self, proposer: Proposer, workcopy: Path, brief: ProposerBrief, n: int
    ) -> ProposerCall:
        """One proposer call through the gate. A proposer that raises is charged what was
        reserved for it and returns no arms."""
        reservation = self._open_call(
            proposer_key(brief.epoch),
            f"the epoch {brief.epoch} proposer call",
            "proposer call",
        )
        capped = brief.model_copy(update={"max_cost_usd": reservation.amount or None})
        return await self._settle_proposal(reservation, proposer.propose(workcopy, capped, n))

    async def compose(
        self, composer: Composer, workcopy: Path, brief: ProposerBrief
    ) -> ProposerCall:
        """One compose call through the gate, rated as a proposer call. A composer that
        raises is charged what was reserved for it and returns no arm."""
        reservation = self._open_call(
            compose_key(brief.epoch),
            f"the epoch {brief.epoch} compose call",
            "compose call",
        )
        capped = brief.model_copy(update={"max_cost_usd": reservation.amount or None})
        return await self._settle_proposal(reservation, composer.compose(workcopy, capped))

    async def _settle_proposal(
        self, reservation: Reservation, call: Coroutine[object, object, ProposerResult]
    ) -> ProposerCall:
        try:
            result = await call
            cost = round(
                self._meter.cost(result.usage) if result.cost_usd is None else result.cost_usd, 6
            )
        except Exception as exc:
            self._gate.settle(reservation, reservation.amount)
            return ProposerCall(None, reservation.amount, f"{type(exc).__name__}: {exc}")
        except BaseException:
            self._gate.release(reservation)
            raise
        self._gate.settle(reservation, cost)
        return ProposerCall(result, cost, None)

    async def reflect(
        self, reflector: Reflector, workcopy: Path, brief: ReflectBrief
    ) -> ReflectCall:
        """One reflect call through the gate, rated as a proposer call. A reflector that
        raises, or whose usage cannot be priced, is charged what was reserved for it and reads
        nothing, as a proposer call is."""
        reservation = self._open_call(
            reflect_key(brief.epoch),
            f"the epoch {brief.epoch} reflect call",
            "reflect call",
        )
        capped = brief.model_copy(update={"max_cost_usd": reservation.amount or None})
        try:
            reflection = await reflector.reflect(workcopy, capped)
            cost = round(
                self._meter.cost(reflection.usage)
                if reflection.cost_usd is None
                else reflection.cost_usd,
                6,
            )
        except Exception as exc:
            self._gate.settle(reservation, reservation.amount)
            return ReflectCall(None, reservation.amount, f"{type(exc).__name__}: {exc}")
        except BaseException:
            self._gate.release(reservation)
            raise
        self._gate.settle(reservation, cost)
        return ReflectCall(reflection, cost, None)

    async def classify(
        self,
        classifier: FailureClassifier,
        key: CellKey,
        case_id: str,
        cells: Sequence[CaseResult],
    ) -> ClassifierCall:
        """One failure classifier call through the gate. A classifier that raises is charged
        what was reserved for it and has no opinion; one that names a route without a cost is
        charged nothing; a cost it cannot have priced is charged its reservation."""
        reservation = self._gate.reserve(key)
        if reservation is None:
            raise _refusal(self._gate, "the spend cap cannot cover the next classifier call")
        self._ledger.journal("open", reservation)
        try:
            said = await classifier.classify(case_id, cells)
        except Exception as exc:
            self._gate.settle(reservation, reservation.amount)
            return ClassifierCall(None, reservation.amount, f"{type(exc).__name__}: {exc}")
        except BaseException:
            self._gate.release(reservation)
            raise
        if not isinstance(said, Classification):
            self._gate.settle(reservation, 0.0)
            return ClassifierCall(said, 0.0, None)
        error: str | None = None
        try:
            cost = round(
                self._meter.cost(said.usage) if said.cost_usd is None else said.cost_usd, 6
            )
        except UnpricedModel as exc:
            cost = reservation.amount
            error = f"{_unpriced(exc)}, so it is charged what was reserved"
        self._gate.settle(reservation, cost)
        return ClassifierCall(said.route, cost, error)


def driver_key(step: int) -> CellKey:
    """The reservation key of one driver call: one per step of a goal."""
    return (DRIVER_KEY, f"step-{step}", 0)


@dataclass(frozen=True)
class DriverCall:
    turn: DriverTurn | None
    cost_usd: float
    error: str | None
    reservation: Reservation


async def drive_call(
    driver: Driver,
    view: DriverView,
    *,
    gate: SpendGate,
    meter: Meter,
    journal: Callable[[str, Reservation], None],
) -> DriverCall:
    """One auto steering driver call through the gate, for step ``view.step``. A driver that
    raises is charged what was reserved for it and gives no answer; a cost it cannot have
    priced is charged its reservation. The caller records the answer, then journals
    ``close`` with the returned reservation."""
    reservation = gate.reserve(driver_key(view.step))
    if reservation is None:
        raise _refusal(gate, "the goal's budget cannot cover the next driver call")
    journal("open", reservation)
    try:
        turn = await driver.step(view)
    except Exception as exc:
        gate.settle(reservation, reservation.amount)
        return DriverCall(None, reservation.amount, f"{type(exc).__name__}: {exc}", reservation)
    except BaseException:
        gate.release(reservation)
        raise
    error: str | None = None
    try:
        cost = round(meter.cost(turn.usage) if turn.cost_usd is None else turn.cost_usd, 6)
    except UnpricedModel as exc:
        cost = reservation.amount
        error = f"{_unpriced(exc)}, so it is charged what was reserved"
    gate.settle(reservation, cost)
    return DriverCall(turn, cost, error, reservation)


def owner_key(n: int) -> CellKey:
    """The reservation key of a simulated owner's ``n``-th metered turn in a climb."""
    return (OWNER_KEY, f"turn-{n}", 0)


@dataclass(frozen=True)
class OwnerCallResult:
    turn: OwnerTurn | None
    cost_usd: float
    error: str | None
    reservation: Reservation


async def owner_call(
    owner: OwnerSimulator,
    view: OwnerView,
    *,
    n: int,
    gate: SpendGate,
    meter: Meter,
    journal: Callable[[str, Reservation], None],
) -> OwnerCallResult:
    """A simulated owner's ``n``-th metered turn through the climb's gate. An owner that
    raises is charged what was reserved for it and gives no turn; a cost it cannot have
    priced is charged its reservation. The caller records the turn, then journals ``close``
    with the returned reservation."""
    reservation = gate.reserve(owner_key(n))
    if reservation is None:
        raise _refusal(gate, "the climb's cap cannot cover the simulated owner's next turn")
    journal("open", reservation)
    try:
        turn = await owner.turn(view)
    except Exception as exc:
        gate.settle(reservation, reservation.amount)
        return OwnerCallResult(
            None, reservation.amount, f"{type(exc).__name__}: {exc}", reservation
        )
    except BaseException:
        gate.release(reservation)
        raise
    error: str | None = None
    try:
        cost = round(meter.cost(turn.usage) if turn.cost_usd is None else turn.cost_usd, 6)
    except UnpricedModel as exc:
        cost = reservation.amount
        error = f"{_unpriced(exc)}, so it is charged what was reserved"
    gate.settle(reservation, cost)
    return OwnerCallResult(turn, cost, error, reservation)
