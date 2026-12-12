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
        await run_climb(make_climb(tmp_path, max_epochs=1), run)
        assert sorted(p.name for p in run.iterdir()) == [
            "arms",
            "cases.jsonl",
            "climb.json",
            "events.jsonl",
            "ledger.jsonl",
            "outputs",
            "reservations.jsonl",
            "state.json",
            "variants",
            "work",
        ]
        assert sorted(p.name for p in (run / "arms").iterdir()) == [
            "base",
            "base-repeat",
            "e1-a1",
            "e1-a2",
            "e1-a3",
            "e1-a4",
            "e1-control",
        ]
        assert sorted(p.name for p in (run / "arms" / "e1-a1").iterdir()) == [
            "arm.json",
            "patch.diff",
        ]

    async def test_given_a_climb_when_run_then_every_state_is_an_event_in_order(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path, max_epochs=1), run)
        assert [e["event"] for e in FileLedger(run).events()] == [
            "declare",
            "baseline",
            "noise",
            "propose",
            "check",
            "build",
            "spike",
            "full",
            "select",
            "record",
            "promote",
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
        ledger = FileLedger(run)
        spent = sum(c.cost_usd for c in ledger.case_results())
        lost = sum(r.amount for r in ledger.reservations() if r.event == "lost")
        assert terminal == Terminal(
            kind="stopped", reason="the spend cap was reached during the full run"
        )
        # The cell in flight when the process died is charged its reservation: 0.011.
        assert (round(spent, 6), round(lost, 6)) == (0.099, 0.011)
        assert spent + lost <= climb.budget.cap_usd
        assert len(resumed.ran) == 5

    async def test_given_a_cell_in_flight_when_killed_then_its_reservation_is_counted_once(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=1.0)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=2))
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=1))
        await run_climb(climb, run, target=SpyTarget(climb))
        lost = [(r.key, r.amount) for r in FileLedger(run).reservations() if r.event == "lost"]
        assert lost == [(("base", "c3", 0), 0.011), (("base-repeat", "c1", 0), 0.011)]
