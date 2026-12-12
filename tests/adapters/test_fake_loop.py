"""The fake target in mode ``auto``: a scripted recursive loop, offline, with every model call
through the choke point. Its harness's ``fan out:`` and ``depth:`` lines shape the loop, so an
arm that changes them changes the loop facts, the spend and, when a cap cuts the loop, the
score."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget, create
from auto_hillclimb.core.ports import LoopRunner, ModeCapable
from auto_hillclimb.core.types import Climb
from auto_hillclimb.services.ledger import FileLedger
from tests.support import Killed, SpyTarget, cases_path, make_climb, run_climb

LOOP = "Answer the question that is asked.\nCite sources.\nfan out: 2\ndepth: 3\n"


def auto_climb(tmp_path: Path, harness: str = LOOP, **caps: int) -> Climb:
    climb = make_climb(tmp_path, max_epochs=1)
    (Path(climb.surface.root) / "prompt.txt").write_text(harness, "utf-8")
    return climb.model_copy(update={"mode": "auto", "budget": climb.budget.model_copy(update=caps)})


def base_cell(run: Path) -> dict[str, object]:
    for line in (run / "cases.jsonl").read_text("utf-8").splitlines():
        cell = json.loads(line)
        if (cell["arm_id"], cell["case_id"], cell["trial"]) == ("base", "c1", 0):
            return dict(cell)
    raise AssertionError("no base cell for c1")


class TestFakeLoopDeclared:
    def test_given_the_fake_target_when_asked_its_modes_then_it_runs_all_three(
        self, tmp_path: Path
    ) -> None:
        target = create(auto_climb(tmp_path), None)  # type: ignore[arg-type]
        assert isinstance(target, ModeCapable)
        assert isinstance(target, LoopRunner)
        assert target.modes() == frozenset({"workflow", "interactive", "auto"})


class TestFakeLoopRun:
    async def test_given_a_fan_out_of_two_and_depth_three_when_run_then_five_calls_are_metered(
        self, tmp_path: Path
    ) -> None:
        climb = auto_climb(tmp_path)
        run = tmp_path / "run"
        terminal = await run_climb(climb, run, script=[[]])
        assert terminal.kind == "reported"
        cell = base_cell(run)
        facts = cell["facts"]
        assert isinstance(facts, dict)
        assert {k: facts[k] for k in ("depth", "fan_out", "nested_calls", "stopped_at_cap")} == {
            "depth": 3,
            "fan_out": 2,
            "nested_calls": 5,
            "stopped_at_cap": False,
        }
        assert (facts["steps"], facts["nested_cost_usd"]) == (2, 0.006)
        assert cell["agent_cost_usd"] == 0.006
        nested = FileLedger(run).nested(("base", "c1", 0))
        assert [(r.call_id, r.parent_id, r.depth) for r in nested] == [
            ("1", None, 1),
            ("1.1", "1", 2),
            ("1.1.1", "1.1", 3),
            ("1.2", "1", 2),
            ("1.2.1", "1.2", 3),
        ]
        output = (run / "outputs" / "base" / "c1" / "0.txt").read_text("utf-8")
        assert (
            output
            == "Answer the question that is asked.\nCite sources.\nCase: Summarise the terms."
        )

    async def test_given_a_depth_cap_when_run_then_the_loop_stops_and_the_score_drops(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(auto_climb(tmp_path, max_depth=2), run, script=[[]])
        cell = base_cell(run)
        facts = cell["facts"]
        assert isinstance(facts, dict)
        assert (facts["depth"], facts["stopped_at_cap"]) == (2, True)
        assert cell["agent_cost_usd"] == 0.0024
        output = (run / "outputs" / "base" / "c1" / "0.txt").read_text("utf-8")
        assert output == "Case: Summarise the terms.\n[stopped: max_depth]"
        assert cell["status"] == "scored"
        assert cell["reward"] == 0.0

    async def test_given_a_failing_sub_call_and_a_retry_line_when_run_then_it_recovers(
        self, tmp_path: Path
    ) -> None:
        climb = auto_climb(tmp_path, harness=LOOP + "Retry a failed tool.\n")
        target = FakeTarget(climb.surface, (FakeFault(kind="tool_error", case="c1"),))
        run = tmp_path / "run"
        await run_climb(climb, run, script=[[]], target=target)
        facts = base_cell(run)["facts"]
        assert isinstance(facts, dict)
        assert (facts["tool_errors"], facts["recovered_from_tool_error"]) == (2, True)
        assert facts["tool_errors_unrecovered"] == 0

    async def test_given_mode_workflow_when_the_same_harness_runs_then_nothing_is_nested(
        self, tmp_path: Path
    ) -> None:
        climb = auto_climb(tmp_path).model_copy(update={"mode": "workflow"})
        run = tmp_path / "run"
        await run_climb(climb, run, script=[[]])
        assert not (run / "nested").exists()
        assert "depth" not in base_cell(run)["facts"]  # type: ignore[operator]


class _KilledLoop(SpyTarget):
    """The fake loop, killed once mid-cell: after its first nested call on c1."""

    def __init__(self, climb: Climb) -> None:
        super().__init__(climb)
        self.killed = False

    def modes(self) -> frozenset[str]:
        return frozenset({"workflow", "auto"})

    async def run_loop(self, variant, case, limits, calls):  # type: ignore[no-untyped-def]
        inner = self._inner

        class Dying:
            def __init__(self, outer: _KilledLoop) -> None:
                self.outer = outer

            async def call(self, request, make):  # type: ignore[no-untyped-def]
                reply = await calls.call(request, make)
                if not self.outer.killed and case.case_id == "c1":
                    self.outer.killed = True
                    raise Killed
                return reply

        return await inner.run_loop(variant, case, limits, Dying(self))


class TestFakeLoopResumed:
    async def test_given_a_process_killed_mid_loop_when_resumed_then_the_ledger_is_the_same(
        self, tmp_path: Path
    ) -> None:
        once = tmp_path / "once"
        once.mkdir()
        climb = auto_climb(once)
        await run_climb(climb, once / "run", script=[[]])
        twice = tmp_path / "twice"
        twice.mkdir()
        climb = auto_climb(twice)
        dying = _KilledLoop(climb)
        with contextlib.suppress(Killed):
            await run_climb(climb, twice / "run", script=[[]], target=dying)
        await run_climb(climb, twice / "run", script=[[]])
        first = FileLedger(once / "run")
        second = FileLedger(twice / "run")
        assert [r.status for r in second.nested(("base", "c1", 0))] == [
            "settled",
            "replayed",
            "settled",
            "settled",
            "settled",
            "settled",
        ]
        assert [r.model_dump() for r in second.rows()] == [r.model_dump() for r in first.rows()]
        assert base_cell(twice / "run")["facts"] == base_cell(once / "run")["facts"]
        assert cases_path(climb).exists()
