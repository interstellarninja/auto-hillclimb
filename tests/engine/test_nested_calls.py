"""Metered nested calls (mode ``auto``): every model call a target's own loop makes inside a
cell reserves inside the cell's ceiling before it starts, under the loop's caps, settles after,
carries its depth and parent, and is stopped cleanly before a cap would be passed. The cell
settles at the gate with their sum; a recorded call is never made again."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.targets.fake import FAKE_MODEL, FakeTarget
from auto_hillclimb.core.errors import LoopStopped, TargetError
from auto_hillclimb.core.loop import NestedRecord, NestedReply, NestedRequest
from auto_hillclimb.core.ports import LoopRunner, NestedCalls
from auto_hillclimb.core.reward import CriterionPassRate
from auto_hillclimb.core.types import (
    Budget,
    CaseInput,
    Limits,
    RunOutcome,
    UsageRow,
    Variant,
)
from auto_hillclimb.engine.runner import Cell, CellCalls, Runner
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CELL_USD, METER, cases_path, clock, make_climb

KEY = ("base", "c1", 0)
#: 1,000 input and 100 output tokens of the fake model: 0.0012.
ROW = UsageRow(model=FAKE_MODEL, input_tokens=1_000, output_tokens=100)


def ask(call_id: str, parent: str | None = None, estimate: float = 0.002) -> NestedRequest:
    return NestedRequest(
        call_id=call_id,
        parent_id=parent,
        model=FAKE_MODEL,
        request_hash=f"h-{call_id}",
        estimate_usd=estimate,
    )


async def answer() -> NestedReply:
    return NestedReply(text="ok", usage=(ROW,))


def calls(tmp_path: Path, *, ceiling: float = 1.0, **caps: int) -> CellCalls:
    ledger = FileLedger(tmp_path / "run")
    return CellCalls(
        KEY, ceiling=ceiling, limits=Limits(timeout_s=5.0, **caps), meter=METER, ledger=ledger
    )


class TestNestedCallsMetered:
    async def test_given_a_tree_of_calls_when_made_then_each_is_recorded_with_depth_and_parent(
        self, tmp_path: Path
    ) -> None:
        gate: NestedCalls = calls(tmp_path)
        for call_id, parent in (("1", None), ("1.1", "1"), ("1.1.1", "1.1"), ("2", None)):
            reply = await gate.call(ask(call_id, parent), answer)
            assert reply == NestedReply(text="ok", usage=(ROW,), cost_usd=0.0012)
        recorded = FileLedger(tmp_path / "run").nested(KEY)
        assert [(r.call_id, r.parent_id, r.depth, r.status) for r in recorded] == [
            ("1", None, 1, "settled"),
            ("1.1", "1", 2, "settled"),
            ("1.1.1", "1.1", 3, "settled"),
            ("2", None, 1, "settled"),
        ]
        assert recorded[0] == NestedRecord(
            attempt=1,
            call_id="1",
            depth=1,
            model=FAKE_MODEL,
            request_hash="h-1",
            status="settled",
            reserved_usd=0.002,
            cost_usd=0.0012,
            usage=(ROW,),
            text="ok",
        )
        assert isinstance(gate, CellCalls)
        assert gate.spent_usd == 0.0048
        assert gate.stopped_by is None

    async def test_given_a_parent_never_made_when_called_then_it_is_a_value_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ValueError, match="names a parent this run never made: '9'"):
            await calls(tmp_path).call(ask("1", "9"), answer)

    async def test_given_a_call_that_raises_with_usage_when_made_then_it_is_charged_its_usage(
        self, tmp_path: Path
    ) -> None:
        gate = calls(tmp_path)

        async def refused() -> NestedReply:
            raise TargetError("the provider refused the key", usage=(ROW,))

        with pytest.raises(TargetError):
            await gate.call(ask("1"), refused)

        async def lost() -> NestedReply:
            raise RuntimeError("connection reset")

        with pytest.raises(RuntimeError):
            await gate.call(ask("2"), lost)
        failed = FileLedger(tmp_path / "run").nested(KEY)
        assert [(r.status, r.cost_usd, r.error) for r in failed] == [
            ("failed", 0.0012, "TargetError: the provider refused the key"),
            (
                "failed",
                0.002,
                "RuntimeError: connection reset; it is charged what was reserved",
            ),
        ]
        assert gate.spent_usd == 0.0032


class TestNestedCallsCapped:
    @pytest.mark.parametrize(
        ("caps", "script", "cap", "why"),
        [
            (
                {"max_depth": 2},
                (("1", None), ("1.1", "1"), ("1.1.1", "1.1")),
                "max_depth",
                "depth 3 is past max_depth 2",
            ),
            (
                {"max_fan_out": 2},
                (("1", None), ("1.1", "1"), ("1.2", "1"), ("1.3", "1")),
                "max_fan_out",
                "call 1 made 2 calls, max_fan_out is 2",
            ),
            (
                {"max_steps": 2},
                (("1", None), ("2", None), ("3", None)),
                "max_steps",
                "2 model calls made, max_steps is 2",
            ),
        ],
    )
    async def test_given_a_cap_when_the_loop_would_pass_it_then_the_call_is_refused_unmade(
        self,
        tmp_path: Path,
        caps: dict[str, int],
        script: tuple[tuple[str, str | None], ...],
        cap: str,
        why: str,
    ) -> None:
        gate = calls(tmp_path, **caps)
        made: list[str] = []

        def making(call_id: str) -> Callable[[], Awaitable[NestedReply]]:
            async def make() -> NestedReply:
                made.append(call_id)
                return NestedReply(text="ok", usage=(ROW,))

            return make

        for call_id, parent in script[:-1]:
            await gate.call(ask(call_id, parent), making(call_id))
        last, parent = script[-1]
        with pytest.raises(LoopStopped) as stopped:
            await gate.call(ask(last, parent), making(last))
        assert (stopped.value.cap, str(stopped.value)) == (
            cap,
            f"nested call {last} refused: {why}",
        )
        assert made == [c for c, _ in script[:-1]]
        refused = FileLedger(tmp_path / "run").nested(KEY)[-1]
        assert (refused.status, refused.stopped_by, refused.cost_usd) == ("refused", cap, 0.0)
        with pytest.raises(LoopStopped, match=f"the loop was stopped earlier by {cap}"):
            await gate.call(ask("later"), answer)
        assert gate.stopped_by == cap

    async def test_given_a_call_the_ceiling_cannot_cover_when_asked_then_it_never_starts(
        self, tmp_path: Path
    ) -> None:
        gate = calls(tmp_path, ceiling=0.005)
        await gate.call(ask("1", estimate=0.002), answer)
        await gate.call(ask("2", estimate=0.002), answer)
        with pytest.raises(LoopStopped) as stopped:
            await gate.call(ask("3", estimate=0.003), answer)
        assert stopped.value.cap == "cell_ceiling"
        assert str(stopped.value) == (
            "nested call 3 refused: the call may cost 0.003 and the cell has 0.0026 of its "
            "0.005 ceiling left"
        )
        assert gate.spent_usd == 0.0024


class TestNestedCallsReplayed:
    async def test_given_an_attempt_that_died_when_the_cell_runs_again_then_no_call_is_remade(
        self, tmp_path: Path
    ) -> None:
        first = calls(tmp_path)
        await first.call(ask("1"), answer)
        await first.call(ask("1.1", "1"), answer)
        again = calls(tmp_path)
        assert again.attempt == 2

        async def never() -> NestedReply:
            raise AssertionError("a recorded call was made again")

        assert await again.call(ask("1"), never) == NestedReply(
            text="ok", usage=(ROW,), cost_usd=0.0012
        )
        changed = ask("1.1", "1").model_copy(update={"request_hash": "other"})
        assert await again.call(changed, answer) == NestedReply(
            text="ok", usage=(ROW,), cost_usd=0.0012
        )
        statuses = [
            (r.attempt, r.call_id, r.status) for r in FileLedger(tmp_path / "run").nested(KEY)
        ]
        assert statuses == [
            (1, "1", "settled"),
            (1, "1.1", "settled"),
            (2, "1", "replayed"),
            (2, "1.1", "settled"),
        ]
        assert again.spent_usd == 0.0024


async def _hang() -> NestedReply:
    await asyncio.sleep(60)
    raise AssertionError("never")


class LoopTarget(FakeTarget):
    """The fake target, run as a loop: three calls, one nested, through ``calls``; with
    ``crash_after`` set, it raises once that many calls were made."""

    crash_after: int | None = None
    hang: bool = False
    own_facts: dict[str, JsonValue] | None = None

    async def run_loop(
        self, variant: Variant, case: CaseInput, limits: Limits, calls: NestedCalls
    ) -> RunOutcome:
        outcome = await self.run_case(variant, case, limits)
        try:
            for made, (call_id, parent) in enumerate((("1", None), ("1.1", "1"), ("1.1.1", "1.1"))):
                if made == self.crash_after:
                    raise RuntimeError("the loop broke")
                await calls.call(ask(call_id, parent), _hang if self.hang else answer)
        except LoopStopped:
            pass
        return outcome.model_copy(
            update={"usage": (), "cost_usd": None, "facts": self.own_facts or {}}
        )


class TestRunnerMetersTheLoop:
    def _runner(
        self,
        tmp_path: Path,
        mode: str,
        crash_after: int | None = None,
        hang: bool = False,
        **caps: int,
    ) -> tuple[Runner, FileLedger, Cell]:
        climb = make_climb(tmp_path, case_timeout_s=0.2)
        budget: Budget = climb.budget.model_copy(update=caps)
        ledger = FileLedger(tmp_path / "run")
        ledger.declare(climb, benchmark_hash="b", scorer_hash="s")
        target = LoopTarget(climb.surface)
        target.crash_after = crash_after
        target.hang = hang
        assert isinstance(target, LoopRunner)
        benchmark = FakeBenchmark(cases_path(climb))
        runner = Runner(
            target=target,
            benchmark=benchmark,
            reward=CriterionPassRate(),
            gate=BudgetGuard(cap_usd=1.0, cell_estimate_usd=CELL_USD),
            meter=METER,
            ledger=ledger,
            budget=budget,
            clock=clock,
            mode="auto" if mode == "auto" else "workflow",
        )
        variant = Variant(arm_id="base", root=climb.surface.root)
        case = benchmark.cases("spike")[0]
        return runner, ledger, Cell(variant, case, 0)

    async def test_given_mode_auto_when_a_cell_runs_then_its_cost_is_the_nested_calls_sum(
        self, tmp_path: Path
    ) -> None:
        runner, ledger, cell = self._runner(tmp_path, "auto")
        batch = await runner.run([cell])
        result = batch.results[cell.key]
        assert (result.status, result.agent_cost_usd) == ("scored", 0.0036)
        assert (result.input_tokens, result.output_tokens) == (4_000, 300)
        assert [r.depth for r in ledger.nested(cell.key)] == [1, 2, 3]
        assert result.facts == {
            "depth": 3,
            "fan_out": 1,
            "nested_calls": 3,
            "nested_cost_usd": 0.0036,
            "stopped_at_cap": False,
        }

    async def test_given_a_depth_cap_when_a_cell_runs_then_it_is_cut_and_still_scored(
        self, tmp_path: Path
    ) -> None:
        runner, ledger, cell = self._runner(tmp_path, "auto", max_depth=2)
        result = (await runner.run([cell])).results[cell.key]
        assert (result.status, result.agent_cost_usd) == ("scored", 0.0024)
        assert [r.status for r in ledger.nested(cell.key)] == ["settled", "settled", "refused"]
        assert (result.facts["depth"], result.facts["stopped_at_cap"]) == (2, True)

    async def test_given_mode_workflow_when_a_loop_target_runs_then_no_call_is_nested(
        self, tmp_path: Path
    ) -> None:
        runner, ledger, cell = self._runner(tmp_path, "workflow")
        result = (await runner.run([cell])).results[cell.key]
        assert result.agent_cost_usd == 0.01
        assert ledger.nested(cell.key) == []

    async def test_given_a_loop_that_crashes_when_settled_then_it_is_charged_what_it_spent(
        self, tmp_path: Path
    ) -> None:
        runner, _ledger, cell = self._runner(tmp_path, "auto", crash_after=1)
        result = (await runner.run([cell])).results[cell.key]
        assert (result.status, result.error) == ("crashed", "RuntimeError: the loop broke")
        assert (result.agent_cost_usd, result.cost_estimated) == (0.0012, False)
        assert (result.input_tokens, result.output_tokens) == (1_000, 100)

    async def test_given_a_call_in_flight_at_the_timeout_when_settled_then_it_costs_its_estimate(
        self, tmp_path: Path
    ) -> None:
        runner, ledger, cell = self._runner(tmp_path, "auto", hang=True)
        result = (await runner.run([cell])).results[cell.key]
        assert (result.status, result.agent_cost_usd, result.cost_estimated) == (
            "timeout",
            0.002,
            False,
        )
        failed = ledger.nested(cell.key)[0]
        assert (failed.status, failed.cost_usd, failed.error) == (
            "failed",
            0.002,
            "CancelledError; it is charged what was reserved",
        )

    async def test_given_a_target_fact_named_like_a_loop_fact_when_run_then_the_cell_crashes(
        self, tmp_path: Path
    ) -> None:
        runner, _ledger, cell = self._runner(tmp_path, "auto")
        assert isinstance(runner._target, LoopTarget)
        runner._target.own_facts = {"depth": 0}
        result = (await runner.run([cell])).results[cell.key]
        assert (result.status, result.error) == (
            "crashed",
            "ValueError: a target's own facts may not take a loop fact's name: ['depth']",
        )
