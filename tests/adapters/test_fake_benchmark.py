from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    CriterionResult,
    Limits,
    RunOutcome,
    UsageRow,
)
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.support import make_world

LIMITS = Limits(timeout_s=5.0)


def benchmark(tmp_path: Path) -> FakeBenchmark:
    return FakeBenchmark(make_world(tmp_path)[1])


class TestFakeBenchmarkCases:
    def test_given_the_cases_file_when_each_split_is_listed_then_full_includes_spike(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        assert {
            split: [c.id for c in bench.cases(split)] for split in ("spike", "full", "held_out")
        } == {
            "spike": ["c1"],
            "full": ["c1", "c2", "c3"],
            "held_out": ["h1"],
        }

    def test_given_a_case_when_listed_then_it_carries_its_route_and_split(
        self, tmp_path: Path
    ) -> None:
        assert benchmark(tmp_path).cases("held_out") == (
            Case(
                id="h1", prompt="Explain the cure period.", route="capabilities", split="held_out"
            ),
        )

    def test_given_a_case_when_staged_then_the_prompt_is_in_the_working_folder(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("spike")
        workdir = tmp_path / "work" / "0"
        assert bench.stage(case, workdir) == CaseInput(
            case_id="c1", prompt="Summarise the terms.", workdir=str(workdir)
        )
        assert (workdir / "prompt.txt").read_text() == "Summarise the terms."


class TestFakeBenchmarkScore:
    async def test_given_an_output_when_scored_then_criteria_and_gates_are_kept_apart(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("spike")
        outcome = RunOutcome(output="Answer the question that is asked.\nBE CONCISE.")
        assert await bench.score(case, outcome, LIMITS) == CaseScore(
            criteria=(
                CriterionResult(
                    id="answers", verdict="pass", reason="looked for 'answer the question'"
                ),
                CriterionResult(id="cites", verdict="fail", reason="looked for 'cite sources'"),
                CriterionResult(id="concise", verdict="pass", reason="looked for 'be concise'"),
            ),
            gates={"answers": True},
            usage=(UsageRow(model="fake-model", role="judge", input_tokens=1_000),),
        )

    async def test_given_an_output_without_the_gate_keyword_when_scored_then_the_gate_fails(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("spike")
        score = await bench.score(case, RunOutcome(output="Cite sources."), LIMITS)
        assert score.gates == {"answers": False}


class TestFakeBenchmarkHash:
    def test_given_an_unchanged_file_when_hashed_twice_then_the_hash_is_stable(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        assert bench.content_hash() == bench.content_hash()
        assert len(bench.content_hash()) == 64

    def test_given_an_edited_file_when_hashed_then_the_hash_changes(self, tmp_path: Path) -> None:
        bench = benchmark(tmp_path)
        before = bench.content_hash()
        with (tmp_path / "cases.yaml").open("a") as handle:
            handle.write("# easier\n")
        assert bench.content_hash() != before


class TestFakeBenchmarkScorerHash:
    def test_given_the_same_judge_and_rubric_when_hashed_twice_then_the_hash_is_stable(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        assert bench.scorer_hash() == bench.scorer_hash()
        assert len(bench.scorer_hash()) == 64

    def test_given_another_judge_model_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        root, path = make_world(tmp_path)
        assert root.is_dir()
        first = FakeBenchmark(path)
        second = FakeBenchmark(path, judge_model="another-judge")
        assert first.scorer_hash() != second.scorer_hash()
        assert first.content_hash() == second.content_hash()

    def test_given_an_edited_rubric_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        _, path = make_world(tmp_path)
        bench = FakeBenchmark(path)
        before = bench.scorer_hash()
        path.write_text(path.read_text().replace("cite sources", "name sources"))
        assert bench.scorer_hash() != before

    def test_given_a_comment_added_to_the_file_when_hashed_then_only_the_content_hash_changes(
        self, tmp_path: Path
    ) -> None:
        _, path = make_world(tmp_path)
        bench = FakeBenchmark(path)
        before = (bench.content_hash(), bench.scorer_hash())
        with path.open("a") as handle:
            handle.write("# a note\n")
        assert bench.content_hash() != before[0]
        assert bench.scorer_hash() == before[1]


class TestFakeBenchmarkContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> BenchmarkKit:
        cases = make_world(tmp_path)[1]
        return BenchmarkKit(
            make=lambda: FakeBenchmark(cases),
            workdirs=tmp_path / "cells",
            good=lambda case, staged: RunOutcome(
                output="Answer the question that is asked. Cite sources. Be concise."
            ),
        )
