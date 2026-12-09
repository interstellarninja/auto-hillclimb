from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget, create
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    FileChange,
    Limits,
    RunOutcome,
    Threshold,
    UsageRow,
    Variant,
)
from auto_hillclimb.services.ledger import FileLedger
from tests.support import HARNESS, METER, make_climb, make_surface, make_world, run_climb

LIMITS = Limits(timeout_s=1.0)
BASE = Arm(id="base", kind="base", fingerprint="f")


def case(case_id: str = "c1", trial: int = 0) -> CaseInput:
    return CaseInput(case_id=case_id, prompt="Compare.", workdir="/unused", trial=trial)


def changed(content: str | None) -> Arm:
    return Arm(
        id="r1-a1",
        parent_id="base",
        kind="candidate",
        fingerprint="f",
        files=(FileChange(path="prompt.txt", content=content),),
    )


class TestFakeTargetBuild:
    async def test_given_the_base_arm_when_built_then_the_variant_is_a_copy_of_the_harness(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        variant = await target.build(root, BASE, tmp_path / "v" / "base")
        assert variant == Variant(arm_id="base", root=str(tmp_path / "v" / "base"))
        assert (tmp_path / "v" / "base" / "prompt.txt").read_text() == HARNESS
        assert target.surface() == make_surface(root)

    async def test_given_an_arm_when_built_then_its_files_replace_the_parents(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        await target.build(root, changed(HARNESS + "Cite sources.\n"), tmp_path / "v")
        assert (tmp_path / "v" / "prompt.txt").read_text() == HARNESS + "Cite sources.\n"
        assert (root / "prompt.txt").read_text() == HARNESS

    async def test_given_an_arm_that_empties_the_harness_when_built_then_the_build_crashes(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        for content in ("", None):
            with pytest.raises(TargetError, match="leaves the harness with no instructions"):
                await target.build(root, changed(content), tmp_path / "v")


class TestFakeTargetRunCase:
    async def test_given_a_harness_when_a_case_runs_then_the_output_recites_it(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path, harness="Answer.\n\nCite sources.\n")
        target = FakeTarget(make_surface(root))
        variant = await target.build(root, BASE, tmp_path / "v")
        assert await target.run_case(variant, case(), LIMITS) == RunOutcome(
            output="Answer.\nCite sources.\nCase: Compare.",
            usage=(UsageRow(model="fake-model", input_tokens=8_000, output_tokens=1_000),),
        )

    async def test_given_a_crash_fault_when_that_case_runs_then_it_raises(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root), [FakeFault(kind="crash", case="c2")])
        variant = await target.build(root, BASE, tmp_path / "v")
        assert (await target.run_case(variant, case("c1"), LIMITS)).output.startswith("Answer")
        with pytest.raises(RuntimeError, match="fake target crashed on c2"):
            await target.run_case(variant, case("c2"), LIMITS)

    async def test_given_a_hang_fault_when_that_case_runs_then_it_never_returns(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root), [FakeFault(kind="hang", case="c1")])
        variant = await target.build(root, BASE, tmp_path / "v")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(target.run_case(variant, case(), LIMITS), 0.02)

    async def test_given_an_omit_fault_for_one_arm_and_trial_when_run_then_only_it_loses_the_line(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path, harness="Answer.\nCite sources.\n")
        fault = FakeFault(kind="omit", case="c1", arm="base", trial=1, keyword="cite")
        target = FakeTarget(make_surface(root), [fault])
        base = await target.build(root, BASE, tmp_path / "base")
        other = base.model_copy(update={"arm_id": "other"})
        outputs = [
            (await target.run_case(variant, case("c1", trial), LIMITS)).output
            for variant, trial in ((base, 0), (base, 1), (other, 1))
        ]
        assert outputs == [
            "Answer.\nCite sources.\nCase: Compare.",
            "Answer.\nCase: Compare.",
            "Answer.\nCite sources.\nCase: Compare.",
        ]


class TestFakeTargetTrajectory:
    """With ``trace`` the fake target writes a trace and reports the stock trajectory facts, so
    a climb can declare a hard bar on the silent failure with no adapter code."""

    async def test_given_trace_on_when_run_then_the_stock_facts_are_reported(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_rounds=1).model_copy(
            update={"target_options": {"trace": True}}
        )
        await run_climb(climb, tmp_path / "run", target=create(climb, METER))
        cell = FileLedger(tmp_path / "run").case_results()[0]
        assert cell.facts == {
            "steps": 1,
            "repeated_tool_calls": 1,
            "tool_errors_unrecovered": 0,
            "claimed_done_after_error": False,
            "model_calls": 1,
        }
        assert cell.trace_path is not None and Path(cell.trace_path).name == "trace.jsonl"

    async def test_given_a_hard_bar_on_the_silent_failure_when_an_arm_shows_it_then_not_kept(
        self, tmp_path: Path
    ) -> None:
        options = {
            "trace": True,
            "faults": [{"kind": "tool_error", "case": "c2", "arm": "r1-a1"}],
        }
        bar = Threshold(metric="fact:claimed_done_after_error", op="<=", value=0.0, hard=True)
        climb = make_climb(tmp_path, max_rounds=1).model_copy(
            update={"target_options": options, "thresholds": (bar,)}
        )
        await run_climb(climb, tmp_path / "run", target=create(climb, METER))
        [selection] = FileLedger(tmp_path / "run").load_state().selections
        standing = {s.arm_id: s for s in selection.standings}
        assert standing["r1-a1"].eligible is False
        assert standing["r1-a1"].note.startswith(
            "hard threshold missed: fact:claimed_done_after_error"
        )
        assert selection.winner_id != "r1-a1"
