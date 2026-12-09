from __future__ import annotations

from collections.abc import Sequence

from auto_hillclimb.core.routing import rollout_records, route_failures
from auto_hillclimb.core.types import (
    CaseResult,
    CaseStatus,
    CriterionResult,
    FailureRouting,
    RoutedCase,
)


def cell(
    arm: str,
    case: str,
    trial: int = 0,
    *,
    failed: Sequence[str] = (),
    status: CaseStatus = "scored",
    split: str = "full",
) -> CaseResult:
    criteria = tuple(
        CriterionResult(id=name, verdict="fail" if name in failed else "pass")
        for name in ("judge", "tool", "task")
    )
    return CaseResult.model_validate(
        {
            "arm_id": arm,
            "case_id": case,
            "trial": trial,
            "route": "capabilities",
            "split": split,
            "status": status,
            "criteria": criteria if status == "scored" else (),
            "reward": (0.0 if failed else 1.0) if status == "scored" else None,
        }
    )


ROUTING = FailureRouting()


class TestRouteFailures:
    def test_given_a_case_one_arm_fails_and_another_passes_when_routed_then_an_arm_can_fix_it(
        self,
    ) -> None:
        cells = [cell("base", "c1", failed=("judge", "task")), cell("r1-a1", "c1")]
        assert route_failures(cells, ROUTING) == (
            RoutedCase(
                case_id="c1",
                route="harness",
                signal="passed_elsewhere",
                reason="failed 1 of 2 cells; passed on another cell",
                arms=("base", "r1-a1"),
                failed_cells=1,
                cells=2,
            ),
        )

    def test_given_the_same_failure_on_every_cell_of_two_arms_when_routed_then_a_case_defect(
        self,
    ) -> None:
        cells = [
            cell(arm, "c3", trial, failed=("tool", "task"), split="held_out")
            for arm in ("base", "r1-a2")
            for trial in (0, 1, 2)
        ]
        assert route_failures(cells, ROUTING) == (
            RoutedCase(
                case_id="c3",
                route="case_defect",
                signal="same_failure_on_every_arm",
                reason="every cell of 2 arms, the base among them, failed the same "
                "criteria: task, tool",
                arms=("base", "r1-a2"),
                failed_cells=6,
                cells=6,
            ),
        )

    def test_given_a_failure_on_the_base_and_its_repeat_only_when_routed_then_still_harness(
        self,
    ) -> None:
        cells = [cell(arm, "c3", failed=("tool",)) for arm in ("base", "base-repeat")]
        routed = route_failures(cells, ROUTING)
        assert [(r.route, r.signal, r.arms) for r in routed] == [
            ("harness", "too_few_runs", ("base",))
        ]

    def test_given_different_failures_on_every_cell_of_three_arms_when_routed_then_train(
        self,
    ) -> None:
        cells = [
            cell("base", "c2", failed=("judge",)),
            cell("base-repeat", "c2", failed=("judge",)),
            cell("r1-a1", "c2", failed=("tool",)),
            cell("r2-a1", "c2", failed=("judge", "tool")),
        ]
        routed = route_failures(cells, ROUTING)
        assert [(r.route, r.signal, r.failed_cells) for r in routed] == [
            ("train", "fails_on_every_arm", 4)
        ]
        assert routed[0].reason == (
            "every cell of 3 arms, the base among them, failed, on different criteria, and no "
            "arm scored above the base on it"
        )

    def test_given_an_arm_that_scored_above_the_base_when_routed_then_not_train(self) -> None:
        cells = [
            cell("base", "c2", failed=("judge", "tool")),
            cell("base-repeat", "c2", failed=("judge", "tool")),
            cell("r1-a1", "c2", failed=("tool",)).model_copy(update={"reward": 0.5}),
            cell("r2-a1", "c2", failed=("judge",)),
        ]
        routed = route_failures(cells, ROUTING)
        assert [(r.route, r.signal) for r in routed] == [("harness", "arm_progressed")]

    def test_given_one_identical_failure_on_each_of_two_arms_when_routed_then_too_few_runs(
        self,
    ) -> None:
        cells = [cell(arm, "t1", failed=("task", "tests")) for arm in ("base", "r1-a1")]
        routed = route_failures(cells, ROUTING)
        assert [(r.route, r.signal, r.reason) for r in routed] == [
            (
                "harness",
                "too_few_runs",
                "failed every cell, 2 on 2 arm(s): too few to tell a defect or a training "
                "candidate from a gap an arm can close",
            )
        ]

    def test_given_rubric_rewards_above_the_declared_floor_when_routed_then_none_failed(
        self,
    ) -> None:
        cells = [
            cell(arm, "lab", trial, failed=("judge",)).model_copy(update={"reward": 0.8})
            for arm in ("base", "r1-a1", "r1-a2")
            for trial in (0, 1)
        ]
        assert [r.route for r in route_failures(cells, ROUTING)] == ["case_defect"]
        assert route_failures(cells, FailureRouting(fail_below=0.5)) == ()

    def test_given_failed_criteria_declared_as_context_when_routed_then_context(self) -> None:
        routing = FailureRouting(criteria={"tool": "context", "task": "harness"})
        cells = [cell("base", "c1", failed=("tool", "task")), cell("r1-a1", "c1")]
        routed = route_failures(cells, routing)
        assert [(r.route, r.signal, r.reason) for r in routed] == [
            ("context", "declared_criteria", "the failed criteria are declared as context: tool")
        ]

    def test_given_unscored_cells_only_when_routed_then_nothing_is_routed(self) -> None:
        cells = [
            cell("base", "c1", status="inconclusive"),
            cell("base", "c2", status="crashed"),
            cell("base", "c3"),
        ]
        assert route_failures(cells, ROUTING) == ()

    def test_given_a_classifier_route_when_routed_then_it_decides_only_the_undecided_cases(
        self,
    ) -> None:
        cells = [
            cell("base", "c1", failed=("judge",)),
            cell("r1-a1", "c1"),
            *(cell(arm, "c3", t, failed=("tool",)) for arm in ("base", "r1-a1") for t in (0, 1)),
        ]
        routed = route_failures(cells, ROUTING, classified={"c1": "train", "c3": "context"})
        assert [(r.case_id, r.route, r.signal) for r in routed] == [
            ("c1", "train", "classifier"),
            ("c3", "case_defect", "same_failure_on_every_arm"),
        ]


class TestRolloutRecords:
    def test_given_a_train_case_when_exported_then_each_scored_cell_is_one_record(self) -> None:
        cells = [cell("base", "c2", 1, failed=("judge",)), cell("base", "c9")]
        records = rollout_records(
            cells,
            prompts={"c2": "Summarise the terms."},
            outputs={("base", "c2", 1): "The terms are long."},
            climb_id="climb",
            routed={"c2": "fails_on_every_arm"},
        )
        assert records == [
            {
                "prompt": [{"role": "user", "content": "Summarise the terms."}],
                "completion": [{"role": "assistant", "content": "The terms are long."}],
                "reward": 0.0,
                "info": {
                    "climb_id": "climb",
                    "case_id": "c2",
                    "arm_id": "base",
                    "trial": 1,
                    "split": "full",
                    "failed_criteria": ["judge"],
                    "signal": "fails_on_every_arm",
                },
            }
        ]
