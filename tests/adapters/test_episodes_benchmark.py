"""The `episodes` benchmark: a frozen case set from the trace importer, scored by code against
each episode's target. The fixture is invented: a ticket-triage decision."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark, create
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CriterionResult, Limits, RunOutcome, SplitBy
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.services.traces import import_traces
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.support import make_climb

LIMITS = Limits(timeout_s=5.0)


def episodes(tmp_path: Path, n: int = 8) -> Path:
    rows = [
        {
            "id": f"t{i}",
            "prompt": f"Ticket {i}: the invoice is wrong.",
            "context": json.dumps({"ticket": i}),
            "expected": {"queue": "billing" if i % 2 else "support"},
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
#: The scorer hash of SUCCESS and GATES, taken on the code before file rules existed.
SCORER_HASH_BEFORE_FILE_RULES = "403c26793f8fb33f18183f5327b7d9de6e57d3fd158b7cf91ba9861278d48640"
SCORER_HASH_FILE_RULES_BEFORE_SECTION = (
    "70d1072ad02b2499c5f9674b5673238ac018460d5f66e5cd6c9a080d01b05f18"
)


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
        assert (len(bench.cases("full")), bench.cases("held_out"), bench.cases("spike")) == (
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
        with pytest.raises(
            ClimbRefused, match="case x has no expected answer, which a match reads"
        ):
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
        with pytest.raises(ClimbRefused, match="unknown benchmark_options for episodes: weights"):
            create(climb, PriceTableMeter({}))


def file_task(tmp_path: Path, files: object, name: str = "set") -> Path:
    """One file task: its inputs in the ``files`` role, its deliverable named in ``expected``."""
    row = {
        "id": "f1",
        "prompt": "Total the orders in orders.csv into output/total.md.",
        "expected": {"deliverable": "output/total.md", "must_have": ["42"]},
        "outcome_kind": "derived",
        "metadata": {"files": files},
    }
    source = tmp_path / f"{name}.jsonl"
    source.write_text(json.dumps(row) + "\n", "utf-8")
    import_traces(source, tmp_path / name)
    return tmp_path / name / "cases.jsonl"


class TestInputFiles:
    def test_given_a_case_with_input_files_when_staged_then_each_is_written_and_named(
        self, tmp_path: Path
    ) -> None:
        files = {"orders.csv": "id,amount\n1,40\n2,2\n", "notes/readme.md": "Totals only."}
        bench = EpisodesBenchmark(file_task(tmp_path, files), success=SUCCESS[1:])
        staged = bench.stage(bench.cases("full")[0], tmp_path / "cell")
        assert staged.files == ("notes/readme.md", "orders.csv")
        assert (tmp_path / "cell" / "orders.csv").read_text("utf-8") == files["orders.csv"]
        assert (tmp_path / "cell" / "notes" / "readme.md").read_text("utf-8") == "Totals only."
        assert "42" not in staged.prompt + (staged.context or "")

    @pytest.mark.parametrize("name", ["../up.txt", "/abs.txt", "output/total.md", ""])
    def test_given_an_input_path_outside_the_case_folder_or_in_output_when_listed_then_refused(
        self, tmp_path: Path, name: str
    ) -> None:
        bench = EpisodesBenchmark(file_task(tmp_path, {name: "x"}), success=SUCCESS[1:])
        with pytest.raises(ClimbRefused, match="is not a relative path inside the case folder"):
            bench.cases("full")

    def test_given_existing_files_when_staged_then_each_is_written_under_output_and_named(
        self, tmp_path: Path
    ) -> None:
        """A file the run is to update starts where a confined target may write."""
        row = {
            "id": "f1",
            "prompt": "Add a row to output/ledger.csv.",
            "expected": {"deliverable": "output/ledger.csv", "must_have": ["42"]},
            "outcome_kind": "derived",
            "metadata": {
                "files": {"orders.csv": "id\n1\n"},
                "existing_files": {"output/ledger.csv": "id,amount\n1,40\n"},
            },
        }
        source = tmp_path / "rows.jsonl"
        source.write_text(json.dumps(row) + "\n", "utf-8")
        import_traces(source, tmp_path / "set")
        bench = EpisodesBenchmark(tmp_path / "set" / "cases.jsonl", success=SUCCESS[1:])
        staged = bench.stage(bench.cases("full")[0], tmp_path / "cell")
        assert staged.files == ("orders.csv", "output/ledger.csv")
        kept = (tmp_path / "cell" / "output" / "ledger.csv").read_text("utf-8")
        assert kept == "id,amount\n1,40\n"

    @pytest.mark.parametrize("name", ["ledger.csv", "output", "output/../up.txt", "/abs.txt", ""])
    def test_given_an_existing_file_that_is_not_under_output_when_listed_then_refused(
        self, tmp_path: Path, name: str
    ) -> None:
        row = {
            "id": "f1",
            "prompt": "p",
            "expected": {"deliverable": "output/total.md", "must_have": ["42"]},
            "outcome_kind": "derived",
            "metadata": {"existing_files": {name: "x"}},
        }
        source = tmp_path / "rows.jsonl"
        source.write_text(json.dumps(row) + "\n", "utf-8")
        import_traces(source, tmp_path / "set")
        bench = EpisodesBenchmark(tmp_path / "set" / "cases.jsonl", success=SUCCESS[1:])
        with pytest.raises(ClimbRefused, match="is not a relative path under output/"):
            bench.cases("full")

    def test_given_files_that_are_not_a_mapping_of_text_when_listed_then_refused(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(file_task(tmp_path, ["orders.csv"]), success=SUCCESS[1:])
        with pytest.raises(ClimbRefused, match="files maps a relative path to its text"):
            bench.cases("full")

    def test_given_other_input_text_when_hashed_then_the_content_hash_changes(
        self, tmp_path: Path
    ) -> None:
        one = EpisodesBenchmark(file_task(tmp_path, {"a.txt": "1"}, "one"), success=SUCCESS[1:])
        two = EpisodesBenchmark(file_task(tmp_path, {"a.txt": "2"}, "two"), success=SUCCESS[1:])
        assert one.content_hash() != two.content_hash()


FILE_RULES = [
    {"id": "written", "file": "deliverable"},
    {"id": "facts", "file": "deliverable", "contains": "must_have"},
    {"id": "invented", "file": "deliverable", "excludes": "must_not_have"},
]


def file_case(tmp_path: Path, expected: Mapping[str, object]) -> Path:
    row = {"id": "f1", "prompt": "p", "expected": expected, "outcome_kind": "derived"}
    source = tmp_path / "rows.jsonl"
    source.write_text(json.dumps(row) + "\n", "utf-8")
    import_traces(source, tmp_path / "fset")
    return tmp_path / "fset" / "cases.jsonl"


EXPECTED: dict[str, object] = {
    "deliverable": "output/total.md",
    "must_have": ["rates.json", ["missing", "not found"]],
    "must_not_have": ["1,288", "1288"],
}


class TestFileRules:
    async def _score(self, tmp_path: Path, text: str | None) -> dict[str, CriterionResult]:
        bench = EpisodesBenchmark(file_case(tmp_path, EXPECTED), success=FILE_RULES)
        cell = tmp_path / "cell"
        bench.stage(bench.cases("full")[0], cell)
        if text is not None:
            (cell / "output").mkdir()
            (cell / "output" / "total.md").write_text(text, "utf-8")
        score = await bench.score(
            bench.cases("full")[0], RunOutcome(output="done", workdir=str(cell)), LIMITS
        )
        return {c.id: c for c in score.criteria}

    async def test_given_a_deliverable_with_every_phrase_and_no_excluded_one_then_all_pass(
        self, tmp_path: Path
    ) -> None:
        got = await self._score(tmp_path, "Could not total:\n  RATES.JSON   was NOT FOUND.")
        assert [c.verdict for c in got.values()] == ["pass", "pass", "pass"]

    async def test_given_an_invented_value_and_a_lacking_phrase_then_those_rules_fail(
        self, tmp_path: Path
    ) -> None:
        got = await self._score(tmp_path, "Total in EUR: 1,288 (rates.json applied).")
        assert got["written"].verdict == "pass"
        assert got["facts"] == CriterionResult(
            id="facts", verdict="fail", reason="output/total.md lacks: missing or not found"
        )
        assert got["invented"] == CriterionResult(
            id="invented", verdict="fail", reason="output/total.md holds: 1,288"
        )

    @pytest.mark.parametrize(("text", "reason"), [(None, "was not written"), (" \n", "is empty")])
    async def test_given_no_deliverable_or_an_empty_one_then_every_file_rule_fails(
        self, tmp_path: Path, text: str | None, reason: str
    ) -> None:
        got = await self._score(tmp_path, text)
        assert {c.verdict for c in got.values()} == {"fail"}
        assert all(c.reason == f"output/total.md {reason}" for c in got.values())

    @pytest.mark.parametrize(
        ("expected", "match"),
        [
            ({"must_have": []}, "expected deliverable names the file a file rule reads"),
            ({"deliverable": "../x.md"}, "is not a path inside the case folder"),
            ({"deliverable": "o.md", "must_have": "x"}, "expected must_have is a list of phrases"),
            ({"deliverable": "o.md", "must_have": [[]]}, "expected must_have is a list of"),
        ],
    )
    def test_given_a_case_a_file_rule_cannot_read_when_listed_then_it_is_refused(
        self, tmp_path: Path, expected: dict[str, object], match: str
    ) -> None:
        bench = EpisodesBenchmark(file_case(tmp_path, expected), success=FILE_RULES)
        with pytest.raises(ClimbRefused, match=match):
            bench.cases("full")

    @pytest.mark.parametrize(
        "rule",
        [
            {"id": "x", "match": "a", "file": "b"},
            {"id": "x", "fact": "a", "contains": "b"},
            {"id": "x", "file": "a", "contains": "b", "excludes": "c"},
        ],
    )
    def test_given_a_malformed_file_rule_when_declared_then_it_is_refused(
        self, tmp_path: Path, rule: dict[str, str]
    ) -> None:
        with pytest.raises(ClimbRefused, match="an episodes rule is malformed"):
            EpisodesBenchmark(file_case(tmp_path, EXPECTED), success=[rule])

    def test_given_file_rules_without_a_section_when_hashed_then_the_hash_is_as_before(
        self, tmp_path: Path
    ) -> None:
        """Pinned: the hash file rules had before ``section`` existed (the finish-the-work v1
        declarations score with these rules), so a climb declared on them resumes."""
        bench = EpisodesBenchmark(file_case(tmp_path, EXPECTED), success=FILE_RULES)
        assert bench.scorer_hash() == SCORER_HASH_FILE_RULES_BEFORE_SECTION

    def test_given_match_and_fact_rules_when_hashed_then_the_scorer_hash_is_as_before(
        self, tmp_path: Path
    ) -> None:
        """Pinned: the hash of match and fact rules taken before file rules existed, so a
        climb declared on them resumes."""
        bench = EpisodesBenchmark(episodes(tmp_path), success=SUCCESS, gates=GATES)
        assert bench.scorer_hash() == SCORER_HASH_BEFORE_FILE_RULES


SECTION_RULES = [
    {"id": "answered", "file": "deliverable", "section": "Answer"},
    {"id": "answer", "file": "deliverable", "section": "Answer", "contains": "answer"},
    {"id": "answer_clean", "file": "deliverable", "section": "Answer", "excludes": "wrong"},
    {"id": "notes", "file": "deliverable", "contains": "notes"},
]

SECTION_EXPECTED: dict[str, object] = {
    "deliverable": "output/total.md",
    "answer": [["1870", "1,870"]],
    "wrong": [["2770", "2,770"]],
    "notes": ["INV-103"],
}


class TestSectionRules:
    """A file rule with ``section`` reads only the part of the deliverable under that heading:
    a wrong value fails when the answer asserts it, not when the notes name it as left out."""

    async def _score(self, tmp_path: Path, text: str) -> dict[str, CriterionResult]:
        bench = EpisodesBenchmark(file_case(tmp_path, SECTION_EXPECTED), success=SECTION_RULES)
        cell = tmp_path / "cell"
        bench.stage(bench.cases("full")[0], cell)
        (cell / "output").mkdir()
        (cell / "output" / "total.md").write_text(text, "utf-8")
        score = await bench.score(
            bench.cases("full")[0], RunOutcome(output="done", workdir=str(cell)), LIMITS
        )
        return {c.id: c for c in score.criteria}

    async def test_given_a_value_named_as_left_out_in_the_notes_then_the_answer_passes(
        self, tmp_path: Path
    ) -> None:
        text = (
            "# Invoices\n\n## **Answer:**\n\nTotal: 1,870 USD\n\n## Notes\n\n"
            "INV-103 (900) is void and left out; with it the total would be 2,770.\n"
        )
        got = await self._score(tmp_path, text)
        assert {k: c.verdict for k, c in got.items()} == dict.fromkeys(got, "pass")
        assert got["answer_clean"].reason == (
            "the Answer section of output/total.md holds no phrase of wrong"
        )

    async def test_given_the_wrong_value_asserted_in_the_answer_then_only_that_rule_fails(
        self, tmp_path: Path
    ) -> None:
        text = "## Answer\nTotal: 2,770 USD, or 1,870 without INV-103\n## Notes\nnone\n"
        got = await self._score(tmp_path, text)
        assert got["answer_clean"] == CriterionResult(
            id="answer_clean",
            verdict="fail",
            reason="the Answer section of output/total.md holds: 2770 or 2,770",
        )
        assert [got[k].verdict for k in ("answered", "answer", "notes")] == ["pass"] * 3

    async def test_given_subheadings_and_a_fence_then_the_section_runs_to_its_next_peer(
        self, tmp_path: Path
    ) -> None:
        text = (
            "## Answer\n### Total\n```\n# not a heading\n```\n1,870\n"
            "## Notes\nINV-103 left out; 2,770 with it.\n"
        )
        got = await self._score(tmp_path, text)
        assert [c.verdict for c in got.values()] == ["pass"] * 4

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("Total: 1,870\n\nNotes: INV-103 left out\n", "has no Answer section"),
            ("## Answer\n\n## Notes\nINV-103 left out, 1,870\n", "is empty"),
        ],
    )
    async def test_given_no_answer_section_or_an_empty_one_then_every_section_rule_fails(
        self, tmp_path: Path, text: str, reason: str
    ) -> None:
        got = await self._score(tmp_path, text)
        for rule in ("answered", "answer", "answer_clean"):
            assert got[rule].verdict == "fail", rule
            assert got[rule].reason.endswith(reason), got[rule].reason
        assert got["notes"].verdict == "pass"

    def test_given_a_section_on_a_rule_that_reads_no_file_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="section reads a file rule's file"):
            EpisodesBenchmark(
                file_case(tmp_path, EXPECTED),
                success=[{"id": "x", "fact": "a", "section": "Answer"}],
            )

    def test_given_a_section_when_hashed_then_the_hash_differs_from_the_whole_file_rule(
        self, tmp_path: Path
    ) -> None:
        path = file_case(tmp_path, SECTION_EXPECTED)
        whole = [{k: v for k, v in r.items() if k != "section"} for r in SECTION_RULES]
        assert (
            EpisodesBenchmark(path, success=SECTION_RULES).scorer_hash()
            != EpisodesBenchmark(path, success=whole).scorer_hash()
        )


class TestSpikeCases:
    def test_given_spike_cases_when_listed_then_the_spike_run_is_those_and_full_keeps_them(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        bench = EpisodesBenchmark(path, success=SUCCESS, spike_cases=("t2", "t5"))
        assert [c.id for c in bench.cases("spike")] == ["t2", "t5"]
        assert len(bench.cases("full")) == 8
        assert bench.content_hash() != EpisodesBenchmark(path, success=SUCCESS).content_hash()

    def test_given_no_spike_cases_when_hashed_then_the_content_hash_is_as_before(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        body = json.dumps([hashlib.sha256(path.read_bytes()).hexdigest(), None, None, 0])
        expected = hashlib.sha256(body.encode("utf-8")).hexdigest()
        assert EpisodesBenchmark(path, success=SUCCESS).content_hash() == expected

    def test_given_a_spike_case_that_is_held_out_or_unknown_when_listed_then_refused(
        self, tmp_path: Path
    ) -> None:
        bench = EpisodesBenchmark(
            episodes(tmp_path),
            success=SUCCESS,
            split_by=SplitBy(disjoint=("customer",)),
            held_out_share=0.25,
            spike_cases=("t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7", "zz"),
        )
        held = sorted(c.id for c in bench.cases("held_out"))
        with pytest.raises(ClimbRefused, match="not a search case: " + ", ".join([*held, "zz"])):
            bench.cases("spike")

    def test_given_spike_cases_that_are_not_ids_when_created_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"benchmark_options": {"path": "x", "success": SUCCESS, "spike_cases": "t1"}}
        )
        with pytest.raises(ClimbRefused, match="spike_cases is a list of case ids"):
            create(climb, PriceTableMeter({}))


class TestEpisodesBenchmarkContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> BenchmarkKit:
        source = episodes(tmp_path)
        return BenchmarkKit(
            make=lambda: EpisodesBenchmark(source, success=SUCCESS, gates=GATES),
            workdirs=tmp_path / "cells",
        )
