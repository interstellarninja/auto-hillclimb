from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from pydantic import JsonValue

from auto_hillclimb.core.routing import (
    render_slices,
    rollout_records,
    route_failures,
    slice_failures,
)
from auto_hillclimb.core.types import (
    CaseResult,
    CaseStatus,
    CriterionResult,
    FailureRouting,
    FailureSlice,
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

    def test_given_different_failures_on_three_arms_below_min_cells_when_routed_then_not_train(
        self,
    ) -> None:
        cells = [
            cell("base", "c2", failed=("judge",)),
            cell("r1-a1", "c2", failed=("tool",)),
            cell("r2-a1", "c2", failed=("judge", "tool")),
        ]
        routed = route_failures(cells, ROUTING)
        assert [(r.route, r.signal, r.failed_cells, r.cells) for r in routed] == [
            ("harness", "too_few_runs", 3, 3)
        ]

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


class TestSlices:
    """The cases an arm can fix, grouped by declared case keys, each with its levers."""

    ROUTING = FailureRouting(
        slice_by=("family", "sector"),
        levers={"judge": "wording", "tool": "tool_description"},
    )
    META: ClassVar[dict[str, dict[str, JsonValue]]] = {
        "c1": {"family": "ltv", "sector": "farm"},
        "c2": {"family": "ltv", "sector": "retail"},
        "c3": {"family": "obligor", "sector": "farm"},
        "c4": {"family": "obligor", "sector": "retail"},
    }

    def cells(self) -> list[CaseResult]:
        return [
            cell("base", "c1", failed=("judge", "task")),
            cell("r1-a1", "c1"),
            cell("base", "c2", failed=("tool", "task")),
            cell("r1-a1", "c2"),
            cell("base", "c3", failed=("judge", "task")),
            cell("r1-a1", "c3"),
            cell("base", "c4"),
            cell("r1-a1", "c4"),
        ]

    def test_given_failed_cases_when_routed_then_each_harness_case_names_its_levers(
        self,
    ) -> None:
        routed = {r.case_id: r.levers for r in route_failures(self.cells(), self.ROUTING)}
        assert routed == {"c1": ("wording",), "c2": ("tool_description",), "c3": ("wording",)}

    def test_given_harness_cases_when_sliced_then_the_largest_share_of_misses_comes_first(
        self,
    ) -> None:
        routed = route_failures(self.cells(), self.ROUTING)
        slices = slice_failures(routed, self.cells(), self.META, self.ROUTING.slice_by)
        assert slices[:3] == (
            FailureSlice(
                key="family",
                value="ltv",
                failed=("c1", "c2"),
                cases=2,
                share=2 / 3,
                levers=("tool_description", "wording"),
            ),
            FailureSlice(
                key="sector",
                value="farm",
                failed=("c1", "c3"),
                cases=2,
                share=2 / 3,
                levers=("wording",),
            ),
            FailureSlice(
                key="family",
                value="obligor",
                failed=("c3",),
                cases=2,
                share=1 / 3,
                levers=("wording",),
            ),
        )

    def test_given_slices_when_rendered_then_each_is_one_line_with_its_levers(self) -> None:
        routed = route_failures(self.cells(), self.ROUTING)
        text = render_slices(slice_failures(routed, self.cells(), self.META, ("family",)))
        assert text == (
            "# Where the misses an arm can fix fall\n\n"
            "3 failed cases. Each line: a case key and value, the failed cases with it, and "
            "the levers their failed criteria are declared to move.\n\n"
            "- family = ltv: 2 of 2 cases failed (67% of the misses): c1, c2. "
            "Levers: tool_description, wording\n"
            "- family = obligor: 1 of 2 cases failed (33% of the misses): c3. Levers: wording\n"
        )


class TestFactLevers:
    """A failure mode a fact names picks its own lever: one criterion that fails two ways
    must not send every case to the same lever."""

    ROUTING = FailureRouting(
        levers={
            "judge": "wording",
            "fact:first_rule=observed_figure_uncited": "schema",
            "fact:first_rule=verdict_contradicted": "wording",
        }
    )

    def cells(self) -> list[CaseResult]:
        def with_fact(c: CaseResult, value: str) -> CaseResult:
            return c.model_copy(update={"facts": {"first_rule": value}})

        return [
            with_fact(cell("base", "c1", failed=("judge", "task")), "observed_figure_uncited"),
            cell("r1-a1", "c1"),
            with_fact(cell("base", "c2", failed=("judge", "task")), "verdict_contradicted"),
            cell("r1-a1", "c2"),
        ]

    def test_given_two_failure_modes_of_one_criterion_when_routed_then_each_has_its_lever(
        self,
    ) -> None:
        routed = {r.case_id: r.levers for r in route_failures(self.cells(), self.ROUTING)}
        assert routed == {"c1": ("schema",), "c2": ("wording",)}
