"""The choke point: every evaluation cell and every proposer call reserves spend here before
it starts and settles here after it ends. Nothing else in the package touches the gate.

The batch loop (a semaphore and a gather) is adapted from deepgym envs/environment.py.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from auto_hillclimb.core.errors import BudgetExhausted, ClimbPaused, TargetError, UnpricedModel
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    LedgerStore,
    Meter,
    Proposer,
    SpendGate,
    TargetAdapter,
)
from auto_hillclimb.core.reward import Reward
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CLASSIFIER_KEY,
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
    Reservation,
    RunOutcome,
    UsageRow,
    Variant,
)

__all__ = ["Batch", "Cell", "ClassifierCall", "ProposerCall", "Runner", "classifier_key"]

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
    #: True when the operator's limit on new cells left some asked-for cells unstarted.
    paused: bool = False


def classifier_key(round: int, stage: str, case_id: str) -> CellKey:
    """The reservation key of one classifier call: one per case, round and stage."""
    return (CLASSIFIER_KEY, f"{stage}-{round}:{case_id}", 0)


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
    ) -> None:
        """``max_new_cells``: the most cells this process may start (None: no limit). Once
        they have run, the next cell or proposer call pauses the climb instead of starting."""
        self._max_new_cells = max_new_cells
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
        paused = False

        async def one(cell: Cell) -> CaseResult | None:
            nonlocal exhausted, paused
            async with semaphore:
                if exhausted:
                    return None
                if self._allowance_spent():
                    paused = True
                    return None
                self._started += 1
                reservation = self._gate.reserve(cell.key)
                if reservation is None:
                    exhausted = True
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
        return Batch(results=results, exhausted=exhausted, over_cap=over_cap, paused=paused)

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
        )
        outcome: RunOutcome | None = None
        score: CaseScore | None = None
        agent_cost: float | None = None
        judge_cost = 0.0
        error: str | None = None
        timed_out = False
        staged: CaseInput | None = None
        failed_usage: tuple[UsageRow, ...] = ()
        try:
            # Off the event loop: a benchmark that builds and starts an environment blocks.
            staged = await asyncio.to_thread(
                self._benchmark.stage, cell.case, self._ledger.cell_dir(cell.key)
            )
            case_input = staged.model_copy(update={"trial": cell.trial})
            # From here the cell may spend: a process that dies before it is settled leaves
            # this entry open, and the next run charges its reservation.
            self._ledger.journal("open", reservation)
            outcome = await asyncio.wait_for(
                self._target.run_case(cell.variant, case_input, limits), limits.timeout_s
            )
            outcome = outcome.model_copy(update={"workdir": staged.workdir})
            self._ledger.save_output(cell.key, outcome.output)
            agent_cost = self._price(outcome.cost_usd, outcome)
            left = limits.model_copy(update={"max_cost_usd": max(ceiling - agent_cost, 0.0)})
            score = await self._benchmark.score(cell.case, outcome, left)
            judge_cost = self._price(score.cost_usd, score)
        except TimeoutError:
            timed_out = True
            error = f"no result within {limits.timeout_s:g}s"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if staged is None:
                # Staging failed: the target was never called, so no model was.
                agent_cost = 0.0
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

    def _price(self, reported: float | None, source: RunOutcome | CaseScore) -> float:
        """What a call cost: what it reported, else its usage priced. Raises `UnpricedModel`."""
        return round(self._meter.cost(source.usage) if reported is None else reported, 6)

    async def propose(
        self, proposer: Proposer, workcopy: Path, brief: ProposerBrief, n: int
    ) -> ProposerCall:
        """One proposer call through the gate. A proposer that raises is charged what was
        reserved for it and returns no arms."""
        if self._allowance_spent():
            raise ClimbPaused(
                f"paused before the round {brief.round} proposer call: "
                f"this run was limited to {self._max_new_cells} new cell(s)"
            )
        reservation = self._gate.reserve((PROPOSER_KEY, f"round-{brief.round}", 0))
        if reservation is None:
            raise BudgetExhausted("the spend cap cannot cover the next proposer call")
        capped = brief.model_copy(update={"max_cost_usd": reservation.amount or None})
        self._ledger.journal("open", reservation)
        try:
            result = await proposer.propose(workcopy, capped, n)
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
            raise BudgetExhausted("the spend cap cannot cover the next classifier call")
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
