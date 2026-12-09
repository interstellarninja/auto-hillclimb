"""Late outcomes: what became of a run after the climb, beside the reward it was given."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import LedgerConflict
from auto_hillclimb.core.types import LateOutcome
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run
from tests.support import CITES, Killed, SpyTarget, make_climb, run_climb

AT = "2026-12-20T09:30:00+00:00"


async def finished(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    await run_climb(make_climb(tmp_path, max_rounds=1), run, script=[[CITES]])
    return run


def outcome(**update: object) -> LateOutcome:
    body = {
        "arm_id": "r1-a1",
        "case_id": "c2",
        "trial": 0,
        "reward": 0.0,
        "source": "support ticket review",
        "at": AT,
    }
    return LateOutcome.model_validate({**body, **update})


class TestLateOutcomes:
    async def test_given_a_finished_climb_when_an_outcome_is_added_then_the_cells_are_unchanged(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        before = (run / "cases.jsonl").read_bytes(), (run / "ledger.jsonl").read_bytes()
        FileLedger(run).add_outcome(outcome())
        assert ((run / "cases.jsonl").read_bytes(), (run / "ledger.jsonl").read_bytes()) == before
        assert FileLedger(run).outcomes() == [outcome()]
        assert FileLedger(run).events()[-1]["event"] == "outcome"

    async def test_given_an_outcome_when_reported_then_it_sits_beside_the_original_reward(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        FileLedger(run).add_outcome(outcome(note="the deadline list was wrong"))
        lines = report_run(run).splitlines()
        start = lines.index("late outcomes (after the climb; the rows above are unchanged):")
        assert lines[start + 1 : start + 3] == [
            "arm    case  trial  reward  late    source                 at"
            "                         note",
            "r1-a1  c2    0      0.5000  0.0000  support ticket review  2026-12-20T09:30:00+00:00"
            "  the deadline list was wrong",
        ]

    async def test_given_a_cell_the_climb_never_ran_when_an_outcome_is_added_then_refused(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        with pytest.raises(LedgerConflict, match="no cell r1-a1 c9#0"):
            FileLedger(run).add_outcome(outcome(case_id="c9"))

    async def test_given_a_climb_with_no_terminal_when_an_outcome_is_added_then_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=2))
        with pytest.raises(LedgerConflict, match="has not ended"):
            FileLedger(run).add_outcome(outcome(arm_id="base", case_id="c1"))

    async def test_given_the_command_when_run_then_the_outcome_is_recorded(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        code = main(
            [
                "outcome", str(run), "--arm", "r1-a1", "--case", "c2", "--trial", "0",
                "--reward", "0", "--source", "support ticket review", "--at", AT,
            ]
        )  # fmt: skip
        assert code == 0
        assert FileLedger(run).outcomes() == [outcome()]
