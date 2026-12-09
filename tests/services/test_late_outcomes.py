"""Late outcomes: what became of a run after the climb, beside the reward it was given."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import LedgerConflict
from auto_hillclimb.core.types import LateOutcome
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.promotion import promotion_check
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


def arm_outcome(**update: object) -> LateOutcome:
    return outcome(case_id=None, trial=None, **update)


class TestArmOutcomes:
    async def test_given_an_arm_outcome_when_added_then_it_is_kept_and_no_verdict_moves(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        ledger = FileLedger(run)
        before = (ledger.load_state(), ledger.rows(), ledger.case_results())
        ledger.add_outcome(arm_outcome(reverted=True))
        assert (ledger.load_state(), ledger.rows(), ledger.case_results()) == before
        [kept] = ledger.outcomes()
        assert (kept.arm_level, kept.reverted) == (True, True)
        assert "r1-a1  (arm)" in report_run(run)

    async def test_given_an_arm_the_climb_never_ran_when_added_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        with pytest.raises(LedgerConflict, match="has no arm r9-a9"):
            FileLedger(run).add_outcome(arm_outcome(arm_id="r9-a9"))

    def test_given_a_case_without_a_trial_when_made_then_it_is_refused(self) -> None:
        with pytest.raises(ValueError, match="names its case and trial"):
            outcome(trial=None)
        with pytest.raises(ValueError, match="about an arm, not a cell"):
            outcome(reverted=True)


class TestPromotionCheck:
    async def test_given_a_winner_with_no_outcome_when_checked_then_it_is_clear(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        check = promotion_check(run)
        assert (check.winner, check.lineage, check.blocked) == ("r1-a1", ("r1-a1",), "")

    async def test_given_a_reverted_winner_when_checked_then_promotion_is_blocked_until_cleared(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        ledger = FileLedger(run)
        ledger.add_outcome(arm_outcome(reverted=True, source="release review"))
        assert promotion_check(run).blocked == f"r1-a1 was reverted (release review, {AT})"
        assert main(["promotion", str(run)]) == 5
        ledger.add_outcome(arm_outcome(clears=True, at="2026-12-21T09:30:00+00:00"))
        assert promotion_check(run).blocked == ""
        assert main(["promotion", str(run)]) == 0

    async def test_given_a_late_reward_below_the_bar_beyond_the_noise_when_checked_then_blocked(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        FileLedger(run).add_outcome(arm_outcome(reward=0.1, source="in use"))
        check = promotion_check(run)
        assert check.bar is not None and check.bar > 0.1
        assert check.blocked.startswith("r1-a1 did worse in use: 0.1000 against ")

    async def test_given_an_earlier_climbs_reverted_winner_when_checked_then_blocked(
        self, tmp_path: Path
    ) -> None:
        earlier = await finished(tmp_path / "one")
        FileLedger(earlier).add_outcome(arm_outcome(reverted=True, source="ops"))
        now = await finished(tmp_path / "two")
        assert promotion_check(now).blocked == ""
        assert promotion_check(now, [earlier]).blocked == f"r1-a1 was reverted (ops, {AT})"

    async def test_given_the_command_with_an_arm_outcome_when_run_then_it_is_recorded(
        self, tmp_path: Path
    ) -> None:
        run = await finished(tmp_path)
        argv = ["outcome", str(run), "--arm", "r1-a1", "--reward", "0", "--reverted"]
        assert main([*argv, "--source", "ops", "--at", AT]) == 0
        assert (
            main(
                [
                    "outcome",
                    str(run),
                    "--arm",
                    "r1-a1",
                    "--case",
                    "c2",
                    "--reward",
                    "1",
                    "--source",
                    "x",
                    "--reverted",
                ]
            )
            == 2
        )
        assert [o.reverted for o in FileLedger(run).outcomes()] == [True]
