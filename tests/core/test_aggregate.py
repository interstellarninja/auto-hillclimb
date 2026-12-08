from __future__ import annotations

import pytest

from auto_hillclimb.core.aggregate import aggregate_reward, group_scores, single_run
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
