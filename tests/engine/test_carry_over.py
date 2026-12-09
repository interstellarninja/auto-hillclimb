"""The carry-over stage: after a winner is kept, base and winner are run again on other models,
so a climb can tell an improvement that carries from one tied to the model it was found on."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget
from auto_hillclimb.core.carry import carry_over_estimate
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CarryModel, CarryOver, CarryResult, Climb
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run
from tests.support import CELL_USD, CITES, make_climb, run_climb

#: On this model the agent drops every line about citing, so the winner's change does nothing.
DEAF = tuple(FakeFault(kind="omit", case=case, keyword="cite") for case in ("c1", "c2", "c3"))


def carried_climb(tmp_path: Path, **models: CarryModel) -> Climb:
    climb = make_climb(tmp_path, max_rounds=1)
    return climb.model_copy(update={"carry_over": CarryOver(models=models)})


class TestCarryOver:
    async def test_given_a_kept_winner_when_carried_over_then_each_model_gets_a_verdict(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = carried_climb(tmp_path, same=CarryModel(), deaf=CarryModel())
        targets = {
            "same": FakeTarget(climb.surface),
            "deaf": FakeTarget(climb.surface, DEAF),
        }
        terminal = await run_climb(climb, run, script=[[CITES]], carry_targets=targets)
        assert (terminal.kind, terminal.winner_id) == ("reported", "r1-a1")
        state = FileLedger(run).load_state()
        assert [
            (r.model, r.verdict, round(r.base_reward or 0, 4), round(r.winner_reward or 0, 4))
            for r in state.carry_over
        ] == [("same", "carries", 0.1111, 0.5), ("deaf", "model_specific", 0.1111, 0.1111)]
        rows = [
            (r.arm_id, r.stage, r.status) for r in FileLedger(run).rows() if r.stage == "carry_over"
        ]
        assert rows == [
            ("base@same", "carry_over", "scored"),
            ("r1-a1@same", "carry_over", "scored"),
            ("base@deaf", "carry_over", "scored"),
            ("r1-a1@deaf", "carry_over", "scored"),
        ]
        text = report_run(run)
        assert "carry-over: model_specific (the winner's lead does not hold on deaf)" in text

    async def test_given_no_winner_when_climbed_then_nothing_is_carried_over(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = carried_climb(tmp_path, same=CarryModel())
        targets = {"same": FakeTarget(climb.surface)}
        await run_climb(climb, run, script=[[]], carry_targets=targets)
        state = FileLedger(run).load_state()
        assert state.carry_over == ()
        assert not any(r.stage == "carry_over" for r in FileLedger(run).rows())

    async def test_given_a_carry_over_and_no_target_for_a_model_when_climbed_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = carried_climb(tmp_path, same=CarryModel())
        with pytest.raises(ClimbRefused, match="no target was given for the carry-over model"):
            await run_climb(climb, tmp_path / "run", script=[[CITES]])

    async def test_given_a_cap_that_cannot_cover_the_carry_over_then_the_climb_still_reports(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = carried_climb(tmp_path, same=CarryModel())
        climb = climb.model_copy(
            update={"budget": climb.budget.model_copy(update={"cap_usd": 0.20})}
        )
        targets = {"same": FakeTarget(climb.surface)}
        terminal = await run_climb(climb, run, script=[[CITES]], carry_targets=targets)
        assert (terminal.kind, terminal.winner_id) == ("reported", "r1-a1")
        (result,) = FileLedger(run).load_state().carry_over
        assert result.verdict == "not_measured"
        assert result.reason.startswith("the spend cap")


class TestCarryOverEstimate:
    def test_given_two_models_when_estimated_then_each_is_two_arms_by_cases_by_trials(
        self, tmp_path: Path
    ) -> None:
        climb = carried_climb(
            tmp_path, same=CarryModel(), dearer=CarryModel(cell_estimate_usd=0.05)
        )
        climb = climb.model_copy(update={"budget": climb.budget.model_copy(update={"trials": 3})})
        assert carry_over_estimate(climb, cases=9) == {
            "same": pytest.approx(2 * 9 * 3 * CELL_USD),
            "dearer": pytest.approx(2 * 9 * 3 * 0.05),
        }


def test_carry_result_is_frozen() -> None:
    result = CarryResult(
        model="m", verdict="carries", base_reward=0.1, winner_reward=0.5, lead=0.4, reason=""
    )
    with pytest.raises(ValueError):
        result.verdict = "model_specific"  # type: ignore[misc]
