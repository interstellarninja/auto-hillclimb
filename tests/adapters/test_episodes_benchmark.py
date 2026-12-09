"""The `episodes` benchmark: a frozen case set from the trace importer, scored by code against
each episode's target. The fixture is invented: a ticket-triage decision."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark, create
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CriterionResult, Limits, RunOutcome, SplitBy
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.services.traces import import_traces
from tests.support import make_climb

LIMITS = Limits(timeout_s=5.0)


def episodes(tmp_path: Path, n: int = 8) -> Path:
    rows = [
        {
            "id": f"t{i}",
            "prompt": f"Ticket {i}: the invoice is wrong.",
            "context": json.dumps({"ticket": i}),
            "target": {"queue": "billing" if i % 2 else "support"},
            "outcome_kind": "derived",
            "metadata": {"customer": f"cust-{i // 2}", "family": ("billing", "support")[i % 2]},
        }
        for i in range(n)
    ]
    source = tmp_path / "episodes.jsonl"
    source.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    import_traces(source, tmp_path / "set")
    return tmp_path / "set" / "cases.jsonl"


SUCCESS = [{"id": "queue_right", "match": "queue"}, {"id": "cited", "fact": "cited"}]
GATES = [{"id": "no_leak", "fact": "no_leak"}]


class TestEpisodesBenchmark:
    async def test_given_a_matching_answer_when_scored_then_each_criterion_passes(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(episodes(tmp_path), success=SUCCESS, gates=GATES)
        case = bench.cases("full")[1]
        outcome = RunOutcome(
            output=json.dumps({"queue": "billing"}), facts={"cited": True, "no_leak": True}
        )
        score = await bench.score(case, outcome, LIMITS)
        assert score.criteria == (
            CriterionResult(id="queue_right", verdict="pass", reason="queue: billing"),
            CriterionResult(id="cited", verdict="pass", reason="cited: true"),
        )
        assert score.gates == {"no_leak": True}

    async def test_given_an_answer_that_is_not_json_when_scored_then_a_match_fails(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(episodes(tmp_path), success=SUCCESS, gates=GATES)
        score = await bench.score(bench.cases("full")[0], RunOutcome(output="support"), LIMITS)
        assert score.criteria[0] == CriterionResult(
            id="queue_right", verdict="fail", reason="the answer is not a JSON object"
        )
        assert score.gates == {"no_leak": False}

    def test_given_no_held_out_share_when_listed_then_every_case_is_searched(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(episodes(tmp_path), success=SUCCESS)
        assert (len(bench.cases("full")), bench.cases("held_out"), bench.cases("cheap")) == (
            8,
            (),
            (),
        )

    def test_given_a_held_out_share_when_listed_then_whole_customers_are_held_out(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(
            episodes(tmp_path),
            success=SUCCESS,
            split_by=SplitBy(disjoint=("customer",), stratify=("family",)),
            held_out_share=0.25,
            seed=0,
        )
        held = {str(c.metadata["customer"]) for c in bench.cases("held_out")}
        searched = {str(c.metadata["customer"]) for c in bench.cases("full")}
        assert (len(held), held & searched) == (1, set())

    def test_given_the_target_when_staged_then_the_target_never_reaches_the_case_folder(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(episodes(tmp_path), success=SUCCESS)
        staged = bench.stage(bench.cases("full")[0], tmp_path / "cell")
        assert "queue" not in (staged.context or "") + staged.prompt
        assert [p.name for p in (tmp_path / "cell").iterdir()] == []

    def test_given_another_success_rule_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        one = EpisodesBenchmark(path, success=SUCCESS).scorer_hash()
        assert one != EpisodesBenchmark(path, success=SUCCESS[:1]).scorer_hash()

    def test_given_a_case_without_a_target_when_a_match_is_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "t.jsonl"
        source.write_text(json.dumps({"id": "x", "prompt": "p", "outcome": 1}) + "\n", "utf-8")
        import_traces(source, tmp_path / "set")
        with pytest.raises(ClimbRefused, match="case x has no target, which a match reads"):
            EpisodesBenchmark(tmp_path / "set" / "cases.jsonl", success=SUCCESS).cases("full")

    def test_given_a_declaration_when_created_then_split_by_comes_from_the_climb(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        climb = make_climb(tmp_path).model_copy(
            update={
                "benchmark": "episodes",
                "split_by": SplitBy(disjoint=("customer",)),
                "benchmark_options": {
                    "path": str(path),
                    "success": SUCCESS,
                    "held_out_share": 0.25,
                },
            }
        )
        bench = create(climb, PriceTableMeter({}))
        assert len(bench.cases("held_out")) == 2

    def test_given_an_unknown_option_when_created_then_it_is_refused(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"benchmark_options": {"path": "x", "success": SUCCESS, "weights": {}}}
        )
        with pytest.raises(ClimbRefused, match="unknown episodes benchmark option: weights"):
            create(climb, PriceTableMeter({}))
