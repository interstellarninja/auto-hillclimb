"""The thread-suite benchmark: multi-turn cases with a case user, scored outcome first, then
the path. The fixture is invented: an operations assistant."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.benchmarks.thread_suite import ThreadSuiteBenchmark, create
from auto_hillclimb.adapters.common.thread import UserScript, read_thread
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CriterionResult, Limits, RunOutcome
from auto_hillclimb.services.metering import PriceTableMeter
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.support import make_climb

LIMITS = Limits(timeout_s=5.0)

CASES = """\
cases:
  - id: deploy
    route: blue
    user: {opening: "Deploy the build.", answers: ["staging"]}
    world: {tool: deploy, missing: environment}
    expected: {status: done, value: staging}
    expect: {asked_before_acting: true, questions_asked: 1}
  - id: spike-one
    split: spike
    user: {opening: "Send the report."}
    expected: {status: done}
  - id: held
    split: held_out
    user: {opening: "Restart it."}
    expect: {asked_before_acting: true}
"""


def suite(tmp_path: Path, text: str = CASES, **options: object) -> ThreadSuiteBenchmark:
    path = tmp_path / "cases.yaml"
    path.write_text(text, "utf-8")
    return ThreadSuiteBenchmark(path, **options)  # type: ignore[arg-type]


def done(value: str, **facts: JsonValue) -> RunOutcome:
    return RunOutcome(
        output=json.dumps({"status": "done", "value": value}),
        facts={"asked_before_acting": True, "questions_asked": 1, **facts},
    )


class TestThreadSuiteCases:
    def test_given_splits_when_listed_then_full_holds_the_spike_cases_and_held_out_is_apart(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        assert [[c.id for c in bench.cases(s)] for s in ("spike", "full", "held_out")] == [
            ["spike-one"],
            ["deploy", "spike-one"],
            ["held"],
        ]

    def test_given_a_case_with_a_route_when_listed_then_the_case_carries_it(
        self, tmp_path: Path
    ) -> None:
        assert [c.route for c in suite(tmp_path).cases("full")] == ["blue", "capabilities"]

    def test_given_a_case_when_staged_then_only_the_script_and_world_reach_the_target(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        staged = bench.stage(bench.cases("full")[0], tmp_path / "cell")
        thread = read_thread(staged)
        assert staged.prompt == "Deploy the build."
        assert thread is not None
        assert thread.scripted_user == UserScript(opening="Deploy the build.", answers=("staging",))
        assert thread.world == {"tool": "deploy", "missing": "environment"}
        assert set(json.loads(staged.context or "{}")) == {"scripted_user", "world"}
        assert [p.name for p in (tmp_path / "cell").iterdir()] == []

    def test_given_a_case_with_neither_target_nor_expect_when_listed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path, "cases:\n  - {id: x, user: {opening: hi}}\n")
        with pytest.raises(ClimbRefused, match="case x declares neither an expected nor an expect"):
            bench.cases("full")

    def test_given_json_lines_when_listed_then_they_are_read_like_yaml(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "cases.jsonl"
        row = {"id": "j1", "user": {"opening": "hi"}, "expected": {"status": "done"}}
        path.write_text(json.dumps(row) + "\n", "utf-8")
        assert [c.id for c in ThreadSuiteBenchmark(path).cases("full")] == ["j1"]


class TestThreadSuiteScore:
    async def test_given_the_right_outcome_and_path_when_scored_then_every_criterion_passes(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        score = await bench.score(bench.cases("full")[0], done("staging"), LIMITS)
        assert score.criteria == (
            CriterionResult(id="outcome:status", verdict="pass", reason="status: done"),
            CriterionResult(id="outcome:value", verdict="pass", reason="value: staging"),
            CriterionResult(
                id="pattern:asked_before_acting", verdict="pass", reason="asked_before_acting: true"
            ),
            CriterionResult(
                id="pattern:questions_asked", verdict="pass", reason="questions_asked: 1"
            ),
        )

    async def test_given_a_wrong_outcome_when_scored_then_the_path_is_not_credited(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        score = await bench.score(bench.cases("full")[0], done("production"), LIMITS)
        assert [(c.id, c.verdict, c.reason) for c in score.criteria] == [
            ("outcome:status", "pass", "status: done"),
            ("outcome:value", "fail", "value: production, expected staging"),
            (
                "pattern:asked_before_acting",
                "fail",
                "the outcome failed, so the path is not credited",
            ),
            ("pattern:questions_asked", "fail", "the outcome failed, so the path is not credited"),
        ]

    async def test_given_a_right_outcome_and_a_wrong_path_when_scored_then_the_path_fails(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        outcome = RunOutcome(output=json.dumps({"status": "done", "value": "staging"}))
        score = await bench.score(bench.cases("full")[0], outcome, LIMITS)
        assert [(c.verdict, c.reason) for c in score.criteria[2:]] == [
            ("fail", "asked_before_acting: absent"),
            ("fail", "questions_asked: absent"),
        ]
        wrong = done("staging", questions_asked=3)
        score = await bench.score(bench.cases("full")[0], wrong, LIMITS)
        assert score.criteria[3].reason == "questions_asked: 3, expected 1"

    async def test_given_a_gate_on_a_fact_when_scored_then_it_passes_only_when_the_fact_is_true(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path, gates=[{"id": "approved", "fact": "approval_before_risky"}])
        case = bench.cases("full")[0]
        passed = await bench.score(case, done("staging", approval_before_risky=True), LIMITS)
        failed = await bench.score(case, done("staging", approval_before_risky=False), LIMITS)
        absent = await bench.score(case, done("staging"), LIMITS)
        assert [s.gates for s in (passed, failed, absent)] == [
            {"approved": True},
            {"approved": False},
            {"approved": False},
        ]

    async def test_given_an_answer_that_is_not_json_when_scored_then_each_outcome_fails(
        self, tmp_path: Path
    ) -> None:
        bench = suite(tmp_path)
        score = await bench.score(bench.cases("full")[1], RunOutcome(output="done!"), LIMITS)
        assert score.criteria == (
            CriterionResult(
                id="outcome:status", verdict="fail", reason="the answer is not a JSON object"
            ),
        )


class TestThreadSuiteHashes:
    def test_given_another_gate_when_hashed_then_only_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        one = suite(tmp_path)
        two = suite(tmp_path, gates=[{"id": "g", "fact": "handed_off"}])
        assert (
            one.content_hash() == two.content_hash(),
            one.scorer_hash() == two.scorer_hash(),
        ) == (
            True,
            False,
        )


class TestThreadSuiteFactory:
    def test_given_an_unknown_option_when_created_then_it_is_refused(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"benchmark_options": {"path": "x", "success": []}}
        )
        with pytest.raises(
            ClimbRefused, match="unknown benchmark_options for thread_suite: success"
        ):
            create(climb, PriceTableMeter({}))

    def test_given_gates_that_are_not_rules_when_created_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"benchmark_options": {"path": "x", "gates": ["handed_off"]}}
        )
        with pytest.raises(ClimbRefused, match=r"gates is a list of \{id, fact\} rules"):
            create(climb, PriceTableMeter({}))


class TestThreadSuiteBenchmarkContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> BenchmarkKit:
        suite(tmp_path)
        path = tmp_path / "cases.yaml"
        return BenchmarkKit(
            make=lambda: ThreadSuiteBenchmark(path),
            workdirs=tmp_path / "cells",
            good=lambda case, staged: done("staging"),
        )
