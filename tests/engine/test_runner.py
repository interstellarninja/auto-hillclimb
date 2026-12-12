from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import ANY

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.classifiers.fake import FakeClassifier
from auto_hillclimb.adapters.proposers.fake import FakeProposer
from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget
from auto_hillclimb.core.errors import BenchmarkError, BudgetExhausted, TargetError
from auto_hillclimb.core.reward import CriterionPassRate
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    PROPOSER_KEY,
    Arm,
    CaseInput,
    CaseResult,
    CaseScore,
    CellKey,
    Climb,
    CriterionResult,
    Limits,
    ProposerBrief,
    ProposerResult,
    Reservation,
    RunOutcome,
    UsageRow,
    Variant,
)
from auto_hillclimb.engine.runner import Batch, Cell, ClassifierCall, ProposerCall, Runner
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CELL_USD, METER, Killed, cases_path, clock, make_climb

BASE = Arm(id="base", kind="base", fingerprint="f")


class SpyGate(BudgetGuard):
    """The real guard, recording the order of what is asked of it."""

    def __init__(self, cap_usd: float = 1.0) -> None:
        super().__init__(cap_usd=cap_usd, cell_estimate_usd=CELL_USD)
        self.calls: list[tuple[str, CellKey]] = []

    def reserve(self, key: CellKey) -> Reservation | None:
        reservation = super().reserve(key)
        self.calls.append(("reserve" if reservation else "refuse", key))
        return reservation

    def settle(self, reservation: Reservation, actual_usd: float) -> None:
        self.calls.append(("settle", reservation.key))
        super().settle(reservation, actual_usd)

    def release(self, reservation: Reservation) -> None:
        self.calls.append(("release", reservation.key))
        super().release(reservation)


class SlowTarget(FakeTarget):
    """Counts how many cases are in flight at once, and may die on one case."""

    in_flight = 0
    peak = 0
    ran: list[str]
    limits: list[Limits]
    die_on: str | None = None
    cost_usd: float | None = None
    fail_with: Exception | None = None
    usage_model: str | None = None

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        if case.case_id == self.die_on:
            raise Killed
        if self.fail_with is not None:
            raise self.fail_with
        self.ran.append(case.case_id)
        self.limits.append(limits)
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0.01)
        self.in_flight -= 1
        outcome = await super().run_case(variant, case, limits)
        usage = outcome.usage
        if self.usage_model is not None:
            usage = tuple(row.model_copy(update={"model": self.usage_model}) for row in usage)
        return outcome.model_copy(update={"cost_usd": self.cost_usd, "usage": usage})


class SpyBenchmark(FakeBenchmark):
    """Records what the engine hands the scorer: the cell's folder and what is left to spend;
    and each case it staged and each it was told to release, with the thread it was staged
    on."""

    limits: list[float | None]
    workdirs: list[str | None]
    staged: list[str]
    released: list[str]
    stage_threads: list[int]
    break_stage_on: str | None = None
    no_verdict_on: str | None = None

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        if case.id == self.break_stage_on:
            raise RuntimeError(f"no environment for {case.id}")
        self.staged.append(case.id)
        self.stage_threads.append(threading.get_ident())
        return super().stage(case, workdir)

    def release(self, staged: CaseInput) -> None:
        self.released.append(staged.case_id)

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        if case.id == self.no_verdict_on:
            raise BenchmarkError(f"case {case.id}: the judge gave no verdict twice")
        self.limits.append(limits.max_cost_usd)
        self.workdirs.append(outcome.workdir)
        return await super().score(case, outcome, limits)


class World:
    def __init__(
        self,
        tmp_path: Path,
        *,
        faults: tuple[FakeFault, ...] = (),
        cap_usd: float = 1.0,
        concurrency: int = 1,
        case_timeout_s: float = 5.0,
        cell_ceiling_usd: float | None = None,
    ) -> None:
        climb = make_climb(tmp_path, concurrency=concurrency, case_timeout_s=case_timeout_s)
        budget = climb.budget.model_copy(update={"cell_ceiling_usd": cell_ceiling_usd})
        self.climb: Climb = climb.model_copy(update={"budget": budget})
        self.target = SlowTarget(self.climb.surface, faults)
        self.target.ran = []
        self.target.limits = []
        self.benchmark = SpyBenchmark(cases_path(self.climb))
        self.benchmark.limits = []
        self.benchmark.workdirs = []
        self.benchmark.staged = []
        self.benchmark.released = []
        self.benchmark.stage_threads = []
        self.ledger = FileLedger(tmp_path / "run")
        self.ledger.declare(self.climb, benchmark_hash="b", scorer_hash="s")
        self.gate = SpyGate(cap_usd)
        self.runner = Runner(
            target=self.target,
            benchmark=self.benchmark,
            reward=CriterionPassRate(),
            gate=self.gate,
            meter=METER,
            ledger=self.ledger,
            budget=self.climb.budget,
            clock=clock,
        )
        self.cases: dict[str, Case] = {c.id: c for c in self.benchmark.cases("full")}

    async def cells(self, *case_ids: str, trials: int = 1) -> list[Cell]:
        variant = await self.target.build(
            Path(self.climb.surface.root), BASE, self.ledger.variant_dir("base")
        )
        return [
            Cell(variant=variant, case=self.cases[case_id], trial=trial)
            for case_id in case_ids
            for trial in range(trials)
        ]


def scored_c2() -> CaseResult:
    return CaseResult(
        arm_id="base",
        case_id="c2",
        trial=0,
        route="capabilities",
        split="full",
        status="scored",
        criteria=(
            CriterionResult(id="cites", verdict="fail", reason="looked for 'cite sources'"),
            CriterionResult(id="steps", verdict="fail", reason="looked for 'show your steps'"),
        ),
        reward=0.0,
        agent_cost_usd=0.01,
        judge_cost_usd=0.001,
        input_tokens=9_000,
        output_tokens=1_000,
    )


class TestRunnerRun:
    async def test_given_a_cell_when_run_then_it_is_scored_recorded_and_settled(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        batch = await world.runner.run(await world.cells("c2"))
        assert batch == Batch(results={("base", "c2", 0): scored_c2()}, exhausted=False)
        assert world.ledger.case_results() == [scored_c2()]
        assert world.gate.calls == [("reserve", ("base", "c2", 0)), ("settle", ("base", "c2", 0))]
        assert world.gate.spent_usd == pytest.approx(0.011)

    async def test_given_a_recorded_cell_when_run_again_then_the_target_is_not_called(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        cells = await world.cells("c1", "c2")
        await world.runner.run(cells[:1])
        batch = await world.runner.run(cells)
        assert world.target.ran == ["c1", "c2"]
        assert sorted(batch.results) == [("base", "c1", 0), ("base", "c2", 0)]
        assert [r.key for r in world.ledger.case_results()] == [
            ("base", "c1", 0),
            ("base", "c2", 0),
        ]
        assert world.gate.spent_usd == pytest.approx(0.022)

    async def test_given_a_concurrency_of_two_when_six_cells_run_then_two_are_in_flight_at_most(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, concurrency=2)
        batch = await world.runner.run(await world.cells("c1", "c2", "c3", trials=2))
        assert (world.target.peak, len(batch.results)) == (2, 6)

    async def test_given_a_case_that_crashes_when_run_then_one_crashed_row_is_recorded(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, faults=(FakeFault(kind="crash", case="c2"),))
        batch = await world.runner.run(await world.cells("c2", "c3"))
        crashed = CaseResult(
            arm_id="base",
            case_id="c2",
            trial=0,
            route="capabilities",
            split="full",
            status="crashed",
            agent_cost_usd=CELL_USD,
            cost_estimated=True,
            error="RuntimeError: fake target crashed on c2",
        )
        assert batch.results[("base", "c2", 0)] == crashed
        assert [(r.case_id, r.status) for r in world.ledger.case_results()] == [
            ("c2", "crashed"),
            ("c3", "scored"),
        ]

    async def test_given_a_case_that_hangs_when_run_then_one_timeout_row_is_recorded(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, faults=(FakeFault(kind="hang", case="c2"),), case_timeout_s=0.05)
        batch = await world.runner.run(await world.cells("c2", "c3"))
        assert batch.results[("base", "c2", 0)] == CaseResult(
            arm_id="base",
            case_id="c2",
            trial=0,
            route="capabilities",
            split="full",
            status="timeout",
            agent_cost_usd=CELL_USD,
            cost_estimated=True,
            error="no result within 0.05s",
        )
        assert [(r.case_id, r.status) for r in world.ledger.case_results()] == [
            ("c2", "timeout"),
            ("c3", "scored"),
        ]
        assert world.gate.spent_usd == pytest.approx(0.022)

    async def test_given_a_declared_timeout_when_a_cell_runs_then_the_target_is_given_that_value(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, case_timeout_s=7.5)
        await world.runner.run(await world.cells("c2"))
        assert world.climb.budget.case_timeout_s == 7.5
        assert [limits.timeout_s for limits in world.target.limits] == [7.5]

    async def test_given_a_declared_timeout_when_a_case_outlasts_it_then_it_ends_at_that_value(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, faults=(FakeFault(kind="hang", case="c2"),), case_timeout_s=0.2)
        started = time.monotonic()
        batch = await world.runner.run(await world.cells("c2"))
        elapsed = time.monotonic() - started
        assert batch.results[("base", "c2", 0)].error == "no result within 0.2s"
        assert 0.2 <= elapsed < 2.0

    async def test_given_a_cell_costing_more_than_reserved_when_run_then_the_true_cost_is_settled(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, cap_usd=0.1)
        world.target.cost_usd = 0.2
        batch = await world.runner.run(await world.cells("c2", "c3"))
        result = batch.results[("base", "c2", 0)]
        assert (result.agent_cost_usd, result.judge_cost_usd, result.over_ceiling) == (
            0.2,
            0.001,
            True,
        )
        assert (sorted(batch.results), batch.exhausted, batch.over_cap) == (
            [("base", "c2", 0)],
            True,
            True,
        )
        assert world.gate.spent_usd == pytest.approx(0.201)
        assert world.target.ran == ["c2"]
        assert [e for e in world.ledger.events() if e["event"] == "cell_over_ceiling"] == [
            {
                "at": ANY,
                "event": "cell_over_ceiling",
                "arm": "base",
                "case": "c2",
                "trial": 0,
                "cost_usd": 0.201,
                "ceiling_usd": 0.011,
                "reserved_usd": 0.011,
            }
        ]

    async def test_given_a_declared_cell_ceiling_when_a_cell_runs_then_both_adapters_are_told(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, cell_ceiling_usd=0.05)
        batch = await world.runner.run(await world.cells("c2"))
        assert batch.results[("base", "c2", 0)].over_ceiling is False
        assert [limits.max_cost_usd for limits in world.target.limits] == [0.05]
        assert world.benchmark.limits == [pytest.approx(0.04)]
        assert world.benchmark.workdirs == [str(world.ledger.cell_dir(("base", "c2", 0)))]

    async def test_given_a_cap_for_two_cells_when_three_are_asked_then_the_third_never_starts(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, cap_usd=0.025)
        batch = await world.runner.run(await world.cells("c1", "c2", "c3"))
        assert (sorted(batch.results), batch.exhausted) == (
            [("base", "c1", 0), ("base", "c2", 0)],
            True,
        )
        assert world.target.ran == ["c1", "c2"]
        assert world.gate.spent_usd == pytest.approx(0.022)
        assert world.gate.calls[-1] == ("refuse", ("base", "c3", 0))

    async def test_given_the_process_dies_in_a_cell_when_run_then_its_reservation_is_released(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.target.die_on = "c2"
        with pytest.raises(Killed):
            await world.runner.run(await world.cells("c1", "c2", "c3"))
        assert [r.case_id for r in world.ledger.case_results()] == ["c1"]
        assert world.gate.calls == [
            ("reserve", ("base", "c1", 0)),
            ("settle", ("base", "c1", 0)),
            ("reserve", ("base", "c2", 0)),
            ("release", ("base", "c2", 0)),
            ("reserve", ("base", "c3", 0)),
            ("release", ("base", "c3", 0)),
        ]
        assert world.gate.reserved_usd == 0.0
        assert world.gate.spent_usd == pytest.approx(0.011)


class TestRunnerCrashCost:
    """A crashed cell is charged what it is known to have used, not its reservation."""

    async def test_given_a_target_that_fails_before_any_model_call_when_run_then_it_costs_nothing(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.target.fail_with = TargetError("the model refuses an effort knob", usage=())
        batch = await world.runner.run(await world.cells("c2"))
        assert batch.results[("base", "c2", 0)] == CaseResult(
            arm_id="base",
            case_id="c2",
            trial=0,
            route="capabilities",
            split="full",
            status="crashed",
            agent_cost_usd=0.0,
            cost_estimated=False,
            error="TargetError: the model refuses an effort knob",
        )
        assert world.gate.spent_usd == 0.0

    async def test_given_a_target_that_fails_after_some_calls_when_run_then_they_are_priced(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        usage = (UsageRow(model="fake-model", input_tokens=1_000, output_tokens=500),)
        world.target.fail_with = TargetError("the turn failed", usage=usage)
        batch = await world.runner.run(await world.cells("c2"))
        result = batch.results[("base", "c2", 0)]
        assert result.agent_cost_usd == pytest.approx(0.002)
        assert (result.cost_estimated, result.input_tokens) == (False, 1_000)
        assert world.gate.spent_usd == pytest.approx(0.002)

    async def test_given_a_target_error_with_no_usage_when_run_then_the_reservation_is_charged(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.target.fail_with = TargetError("lost track of the run")
        batch = await world.runner.run(await world.cells("c2"))
        result = batch.results[("base", "c2", 0)]
        assert (result.agent_cost_usd, result.cost_estimated) == (CELL_USD, True)

    async def test_given_a_failed_run_on_an_unpriced_model_when_run_then_its_reservation_is_charged(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        usage = (UsageRow(model="unpriced-model", input_tokens=1_000, output_tokens=500),)
        world.target.fail_with = TargetError("the turn failed", usage=usage)
        batch = await world.runner.run(await world.cells("c2"))
        result = batch.results[("base", "c2", 0)]
        assert (result.status, result.agent_cost_usd, result.cost_estimated) == (
            "crashed",
            CELL_USD,
            True,
        )
        assert result.error == (
            "TargetError: the turn failed; its usage could not be priced (no price for model "
            "'unpriced-model'), so it is charged what was reserved"
        )
        assert world.ledger.case_results() == [result]
        assert world.gate.calls == [("reserve", ("base", "c2", 0)), ("settle", ("base", "c2", 0))]
        assert world.gate.spent_usd == pytest.approx(CELL_USD)

    async def test_given_a_run_on_an_unpriced_model_when_it_ends_then_it_is_inconclusive(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.target.usage_model = "unpriced-model"
        batch = await world.runner.run(await world.cells("c2"))
        result = batch.results[("base", "c2", 0)]
        assert (result.status, result.agent_cost_usd, result.cost_estimated) == (
            "inconclusive",
            CELL_USD,
            True,
        )
        assert world.gate.spent_usd == pytest.approx(CELL_USD)

    async def test_given_a_case_that_cannot_be_staged_when_run_then_it_costs_nothing(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.benchmark.break_stage_on = "c2"
        batch = await world.runner.run(await world.cells("c2"))
        result = batch.results[("base", "c2", 0)]
        assert (result.status, result.agent_cost_usd, result.cost_estimated) == (
            "crashed",
            0.0,
            False,
        )
        assert world.target.ran == []
        assert world.gate.spent_usd == 0.0


class TestRunnerInconclusive:
    async def test_given_a_judge_with_no_verdict_when_run_then_the_cell_is_inconclusive(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.benchmark.no_verdict_on = "c2"
        batch = await world.runner.run(await world.cells("c2"))
        assert batch.results[("base", "c2", 0)] == CaseResult(
            arm_id="base",
            case_id="c2",
            trial=0,
            route="capabilities",
            split="full",
            status="inconclusive",
            agent_cost_usd=0.01,
            input_tokens=8_000,
            output_tokens=1_000,
            error="BenchmarkError: case c2: the judge gave no verdict twice",
        )
        assert world.gate.spent_usd == pytest.approx(0.01)


class TestRunnerRelease:
    async def test_given_a_scored_cell_when_run_then_what_it_was_staged_in_is_given_back(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        await world.runner.run(await world.cells("c1", "c2"))
        assert world.benchmark.staged == ["c1", "c2"]
        assert world.benchmark.released == ["c1", "c2"]

    async def test_given_a_case_that_crashes_when_run_then_it_is_still_given_back(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, faults=(FakeFault(kind="crash", case="c2"),))
        batch = await world.runner.run(await world.cells("c2"))
        assert batch.results[("base", "c2", 0)].status == "crashed"
        assert world.benchmark.released == ["c2"]

    async def test_given_a_case_that_hangs_when_its_time_runs_out_then_it_is_still_given_back(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, faults=(FakeFault(kind="hang", case="c2"),), case_timeout_s=0.05)
        batch = await world.runner.run(await world.cells("c2"))
        assert batch.results[("base", "c2", 0)].status == "timeout"
        assert world.benchmark.released == ["c2"]

    async def test_given_the_process_dies_in_a_cell_when_run_then_it_is_still_given_back(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.target.die_on = "c2"
        with pytest.raises(Killed):
            await world.runner.run(await world.cells("c2"))
        assert world.benchmark.released == ["c2"]

    async def test_given_a_case_that_cannot_be_staged_when_run_then_it_crashes_with_none_to_give(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        world.benchmark.break_stage_on = "c2"
        batch = await world.runner.run(await world.cells("c2", "c3"))
        assert batch.results[("base", "c2", 0)].error == "RuntimeError: no environment for c2"
        assert world.benchmark.released == ["c3"]

    async def test_given_a_cell_when_staged_then_it_is_off_the_event_loops_thread(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        await world.runner.run(await world.cells("c1"))
        assert world.benchmark.stage_threads != [threading.get_ident()]
        assert len(world.benchmark.stage_threads) == 1


class CostlyProposer:
    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        return ProposerResult(slots=("a1",), cost_usd=0.2)


class BrokenProposer:
    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        raise RuntimeError("no session")


BRIEF = ProposerBrief(
    climb_id="t",
    epoch=1,
    parent_id="base",
    slots=("a1",),
    reward_id="r",
    noise_reading=0.0,
    max_files_changed=1,
    include=("prompt.txt",),
)
PROPOSE: CellKey = (PROPOSER_KEY, "round-1", 0)


class TestRunnerPropose:
    async def test_given_a_proposer_when_called_then_its_cost_passes_the_gate(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        call = await world.runner.propose(CostlyProposer(), tmp_path, BRIEF, 1)
        assert call == ProposerCall(ProposerResult(slots=("a1",), cost_usd=0.2), 0.2, None)
        assert world.gate.calls == [("reserve", PROPOSE), ("settle", PROPOSE)]
        assert world.gate.spent_usd == 0.2

    async def test_given_a_spent_cap_when_the_proposer_is_called_then_the_climb_must_stop(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, cap_usd=0.01)
        world.gate.restore(("base", "c1", 0), 0.02)
        with pytest.raises(BudgetExhausted, match="cannot cover the next proposer call"):
            await world.runner.propose(FakeProposer([]), tmp_path, BRIEF, 1)

    async def test_given_a_proposer_that_raises_when_called_then_the_error_is_returned(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        call = await world.runner.propose(BrokenProposer(), tmp_path, BRIEF, 1)
        assert call == ProposerCall(None, 0.0, "RuntimeError: no session")
        assert world.gate.calls == [("reserve", PROPOSE), ("settle", PROPOSE)]


class RaisingClassifier:
    async def classify(self, case_id: str, cells: Sequence[CaseResult]) -> None:
        raise RuntimeError("no verdict")


CLASSIFY: CellKey = ("classifier", "propose-1:c2", 0)


class TestRunnerClassify:
    async def test_given_a_classifier_with_a_cost_when_called_then_it_passes_the_gate(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        call = await world.runner.classify(
            FakeClassifier({"c2": "context"}, cost_usd=0.03), CLASSIFY, "c2", ()
        )
        assert call == ClassifierCall("context", 0.03, None)
        assert world.gate.calls == [("reserve", CLASSIFY), ("settle", CLASSIFY)]
        assert world.gate.spent_usd == pytest.approx(0.03)

    async def test_given_a_classifier_that_raises_when_called_then_its_reservation_is_charged(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path)
        gate = BudgetGuard(cap_usd=1.0, cell_estimate_usd=CELL_USD, classifier_estimate_usd=0.02)
        runner = Runner(
            target=world.target,
            benchmark=world.benchmark,
            reward=CriterionPassRate(),
            gate=gate,
            meter=METER,
            ledger=world.ledger,
            budget=world.climb.budget,
            clock=clock,
        )
        call = await runner.classify(RaisingClassifier(), CLASSIFY, "c2", ())
        assert call == ClassifierCall(None, 0.02, "RuntimeError: no verdict")
        assert gate.spent_usd == pytest.approx(0.02)

    async def test_given_a_cap_that_cannot_cover_a_classifier_call_when_called_then_it_stops(
        self, tmp_path: Path
    ) -> None:
        world = World(tmp_path, cap_usd=0.01)
        world.gate.restore(("base", "c1", 0), 0.02)
        with pytest.raises(BudgetExhausted, match="cannot cover the next classifier call"):
            await world.runner.classify(FakeClassifier({}), CLASSIFY, "c2", ())
