from __future__ import annotations

import pytest

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.reward import CriterionPassRate, TaskPass, get_reward
from auto_hillclimb.core.types import CaseResult, CriterionResult, Verdict


def result(*verdicts: Verdict, gates: dict[str, bool] | None = None) -> CaseResult:
    return CaseResult(
        arm_id="a",
        case_id="c",
        trial=0,
        route="capabilities",
        split="full",
        status="scored",
        criteria=tuple(CriterionResult(id=f"k{i}", verdict=v) for i, v in enumerate(verdicts)),
        gates=gates or {},
    )


class TestCriterionPassRate:
    reward = CriterionPassRate()

    def test_given_three_of_four_passed_when_computed_then_it_is_three_quarters(self) -> None:
        assert self.reward.compute(result("pass", "pass", "pass", "fail")) == 0.75

    def test_given_an_ungraded_criterion_when_computed_then_it_counts_as_not_passed(self) -> None:
        assert self.reward.compute(result("pass", "ungraded")) == 0.5

    def test_given_no_criteria_when_computed_then_it_is_zero(self) -> None:
        assert self.reward.compute(result()) == 0.0

    def test_given_a_failed_hard_gate_when_computed_then_the_reward_is_unchanged(self) -> None:
        open_gate = self.reward.compute(result("pass", "fail", gates={"g": True}))
        shut_gate = self.reward.compute(result("pass", "fail", gates={"g": False}))
        assert (open_gate, shut_gate) == (0.5, 0.5)

    def test_given_the_same_reward_when_hashed_twice_then_the_hash_is_stable(self) -> None:
        assert self.reward.content_hash == CriterionPassRate().content_hash
        assert len(self.reward.content_hash) == 64

    def test_given_a_new_version_when_hashed_then_the_hash_changes(self) -> None:
        assert self.reward.content_hash != CriterionPassRate(version=2).content_hash


class TestTaskPass:
    reward = TaskPass()

    def _result(self, task: Verdict, *tests: Verdict) -> CaseResult:
        criteria = (
            CriterionResult(id="task", verdict=task),
            *(CriterionResult(id=f"test:{i}", verdict=v) for i, v in enumerate(tests)),
        )
        return result().model_copy(update={"criteria": criteria})

    def test_given_the_benchmarks_own_pass_when_computed_then_the_reward_is_one(self) -> None:
        assert self.reward.compute(self._result("pass", "pass", "pass")) == 1.0

    def test_given_the_benchmarks_own_fail_when_computed_then_passed_tests_earn_nothing(
        self,
    ) -> None:
        assert self.reward.compute(self._result("fail", "pass", "pass", "pass")) == 0.0
        assert self.reward.compute(self._result("ungraded", "pass")) == 0.0

    def test_given_no_task_criterion_when_computed_then_the_reward_is_zero(self) -> None:
        assert self.reward.compute(result("pass", "pass")) == 0.0

    def test_given_its_id_when_looked_up_then_it_is_a_declared_reward(self) -> None:
        assert get_reward("task_pass") == TaskPass()


class TestGetReward:
    def test_given_a_declared_id_when_looked_up_then_the_reward_is_returned(self) -> None:
        assert get_reward("criterion_pass_rate") == CriterionPassRate()

    def test_given_an_unknown_id_when_looked_up_then_the_climb_is_refused(self) -> None:
        with pytest.raises(ClimbRefused, match="unknown reward 'best'"):
            get_reward("best")
