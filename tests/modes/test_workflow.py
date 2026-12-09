from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.core.types import Terminal
from auto_hillclimb.services.ledger import FileLedger
from tests.support import Killed, SpyTarget, make_climb, run_climb


class TestRunWorkflow:
    async def test_given_a_new_run_directory_when_run_then_the_ledger_layout_is_written(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path, max_rounds=1), run)
        assert sorted(p.name for p in run.iterdir()) == [
            "arms",
            "cases.jsonl",
            "climb.json",
            "events.jsonl",
            "ledger.jsonl",
            "outputs",
            "state.json",
            "variants",
            "work",
        ]
        assert sorted(p.name for p in (run / "arms").iterdir()) == [
            "base",
            "base-repeat",
            "r1-a1",
            "r1-a2",
            "r1-a3",
            "r1-a4",
            "r1-control",
        ]
        assert sorted(p.name for p in (run / "arms" / "r1-a1").iterdir()) == [
            "arm.json",
            "patch.diff",
        ]

    async def test_given_a_climb_when_run_then_every_state_is_an_event_in_order(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path, max_rounds=1), run)
        assert [e["event"] for e in FileLedger(run).events()] == [
            "declare",
            "baseline",
            "noise",
            "propose",
            "check",
            "build",
            "cheap",
            "full",
            "select",
            "record",
            "finalise",
            "terminal",
        ]

    async def test_given_a_killed_climb_under_a_cap_when_resumed_then_the_cap_counts_both_runs(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=0.12)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        resumed = SpyTarget(climb)
        terminal = await run_climb(climb, run, target=resumed)
        spent = sum(c.cost_usd for c in FileLedger(run).case_results())
        assert terminal == Terminal(
            kind="stopped", reason="the spend cap was reached during the full stage"
        )
        assert spent == pytest.approx(0.110)
        assert spent <= climb.budget.cap_usd
        assert len(resumed.ran) == 6
