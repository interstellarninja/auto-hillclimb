from __future__ import annotations

import pytest

from auto_hillclimb.core.aggregate import (
    aggregate_reward,
    case_disagreement,
    case_scores,
    group_scores,
    single_run,
)
from auto_hillclimb.core.types import CaseResult


def cell(case: str, trial: int, reward: float | None) -> CaseResult:
    return CaseResult(
        arm_id="a",
        case_id=case,
        trial=trial,
        route="capabilities",
        split="full",
        status="scored",
        reward=reward,
    )


#: c1 passes all three trials, c2 two of three, c3 none.
CELLS = [
    *(cell("c1", t, 1.0) for t in range(3)),
    cell("c2", 0, 1.0),
    cell("c2", 1, 0.0),
    cell("c2", 2, 1.0),
    *(cell("c3", t, 0.0) for t in range(3)),
]


class TestAggregate:
    @pytest.mark.parametrize(
        ("how", "expected"), [("mean", (1.0 + 2 / 3 + 0.0) / 3), ("pass_hat_k", 1 / 3)]
    )
    def test_given_three_cases_of_three_trials_when_aggregated_then_per_case_then_mean(
        self, how: str, expected: float
    ) -> None:
        assert aggregate_reward(CELLS, how) == pytest.approx(expected)  # type: ignore[arg-type]

    def test_given_the_cells_when_single_run_then_the_mean_over_every_cell(self) -> None:
        assert single_run(CELLS) == pytest.approx(5 / 9)

    def test_given_no_scored_cell_when_aggregated_then_none(self) -> None:
        assert aggregate_reward([cell("c1", 0, None)], "pass_hat_k") is None
        assert single_run([]) is None

    def test_given_groups_when_scored_then_per_group_and_unplaced_cases_left_out(self) -> None:
        groups = {"c1": "rule_a", "c2": "rule_a", "c3": "rule_b"}
        assert group_scores(CELLS, groups, "pass_hat_k") == {"rule_a": 0.5, "rule_b": 0.0}
        assert group_scores(CELLS, {"c3": "rule_b"}, "mean") == {"rule_b": 0.0}


def run(arm: str, failing: str, cases: int = 9, trials: int = 3) -> list[CaseResult]:
    """One arm's cells on ``cases`` cases: every trial passes except trial 0 of ``failing``."""
    return [
        cell(f"c{i}", t, 0.0 if (f"c{i}", t) == (failing, 0) else 1.0).model_copy(
            update={"arm_id": arm}
        )
        for i in range(1, cases + 1)
        for t in range(trials)
    ]


class TestCaseDisagreement:
    """The noise reading: how far two identical runs disagree case by case."""

    def test_given_two_runs_failing_different_cases_when_read_then_the_means_agree_and_cases_do_not(
        self,
    ) -> None:
        # The A/A pair of the rules epoch: one run fails c1 once, the other c7 once.
        first, second = run("base", "c1"), run("base-repeat", "c7")
        assert aggregate_reward(first, "pass_hat_k") == aggregate_reward(second, "pass_hat_k")
        assert case_disagreement(first, second, "pass_hat_k") == pytest.approx(2 / 9)

    def test_given_identical_runs_when_read_then_nothing_disagrees(self) -> None:
        assert case_disagreement(run("a", "c1"), run("b", "c1"), "pass_hat_k") == 0.0

    def test_given_graded_rewards_when_read_then_the_mean_absolute_case_difference(self) -> None:
        first = [cell("c1", 0, 0.5), cell("c2", 0, 1.0)]
        second = [cell("c1", 0, 0.75), cell("c2", 0, 0.5)]
        assert case_disagreement(first, second, "mean") == pytest.approx((0.25 + 0.5) / 2)

    def test_given_a_case_only_one_run_scored_when_read_then_it_is_left_out(self) -> None:
        first = [cell("c1", 0, 1.0), cell("c2", 0, 0.0)]
        second = [cell("c1", 0, 0.0), cell("c2", 0, None)]
        assert case_disagreement(first, second, "mean") == 1.0

    def test_given_no_shared_case_when_read_then_none(self) -> None:
        assert case_disagreement([cell("c1", 0, 1.0)], [cell("c2", 0, 1.0)], "mean") is None

    def test_given_trials_when_scored_per_case_then_the_aggregate_of_each(self) -> None:
        assert case_scores(CELLS, "pass_hat_k") == {"c1": 1.0, "c2": 0.0, "c3": 0.0}
