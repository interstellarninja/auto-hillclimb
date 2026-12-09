"""Capture: a recorded climb's failed cells as trace lines, imported into the next case set."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.routing import rollout_records
from auto_hillclimb.core.task import Case
from auto_hillclimb.services.capture import capture_lines, write_capture
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.traces import import_traces
from tests.core.test_routing import cell
from tests.support import cases_path, make_climb, run_climb


@pytest.fixture
async def climbed(tmp_path: Path) -> tuple[Path, dict[str, Case]]:
    climb = make_climb(tmp_path, max_rounds=1)
    run = tmp_path / "run"
    await run_climb(climb, run)
    benchmark = FakeBenchmark(cases_path(climb))
    cases = {c.id: c for split in ("cheap", "full", "held_out") for c in benchmark.cases(split)}
    return run, cases


class TestCapture:
    async def test_given_a_cell_when_captured_then_it_is_the_importers_line_with_its_source(
        self, climbed: tuple[Path, dict[str, Case]]
    ) -> None:
        run, cases = climbed
        [line] = capture_lines(run, cases, [("base", "c2", 0)])
        assert line == {
            "id": "test-climb.c2.base.0",
            "prompt": "List the deadlines.",
            "completion": "Answer the question that is asked.\nCase: List the deadlines.",
            "outcome": 0.0,
            "provenance": "recorded",
            "metadata": {
                "source_run": "test-climb",
                "source_case": "c2",
                "source_arm": "base",
                "source_trial": 0,
                "failed_criteria": ["cites", "steps"],
            },
        }

    async def test_given_no_cell_named_when_captured_then_every_failed_cell_is(
        self, climbed: tuple[Path, dict[str, Case]]
    ) -> None:
        run, cases = climbed
        lines = capture_lines(run, cases)
        failed = [c for c in FileLedger(run).case_results() if (c.reward or 0) < 1.0]
        assert len(lines) == len([c for c in failed if c.status == "scored"]) > 0
        assert all(isinstance(line["outcome"], float) and line["outcome"] < 1 for line in lines)

    async def test_given_captured_lines_when_imported_then_they_freeze_as_recorded_cases(
        self, climbed: tuple[Path, dict[str, Case]], tmp_path: Path
    ) -> None:
        run, cases = climbed
        out = tmp_path / "captured.jsonl"
        write_capture(capture_lines(run, cases, [("base", "c2", 0)]), out)
        made = import_traces(out, tmp_path / "next")
        [case] = [
            Case.model_validate_json(line)
            for line in (tmp_path / "next" / "cases.jsonl").read_text("utf-8").splitlines()
        ]
        assert made.cases == 1
        assert (case.id, case.prompt, case.split) == (
            "test-climb.c2.base.0",
            "List the deadlines.",
            "full",
        )
        assert case.metadata["provenance"] == "recorded"
        assert case.metadata["source_run"] == "test-climb"

    async def test_given_an_existing_file_when_written_then_it_is_refused(
        self, climbed: tuple[Path, dict[str, Case]], tmp_path: Path
    ) -> None:
        run, cases = climbed
        out = tmp_path / "captured.jsonl"
        out.write_text("", "utf-8")
        with pytest.raises(ClimbRefused, match="written once"):
            write_capture(capture_lines(run, cases), out)

    async def test_given_a_cell_the_climb_never_ran_when_captured_then_it_is_refused(
        self, climbed: tuple[Path, dict[str, Case]]
    ) -> None:
        run, cases = climbed
        with pytest.raises(ClimbRefused, match="no cell base:nope:0"):
            capture_lines(run, cases, [("base", "nope", 0)])

    async def test_given_the_command_when_run_then_the_file_is_written(
        self, climbed: tuple[Path, dict[str, Case]], tmp_path: Path
    ) -> None:
        run, _ = climbed
        out = tmp_path / "cli.jsonl"
        assert main(["capture", str(run), str(out), "--cell", "base:c2:0"]) == 0
        assert [json.loads(x)["id"] for x in out.read_text("utf-8").splitlines()] == [
            "test-climb.c2.base.0"
        ]
        assert main(["capture", str(run), str(tmp_path / "x.jsonl"), "--cell", "base:c2"]) == 2


class TestRolloutsImport:
    """The rollout export writes chat messages and a reward; the importer reads them as is."""

    def test_given_rollout_records_when_imported_then_each_cell_is_a_case(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        records = rollout_records(
            [cell("base", "c2", failed=("judge",)), cell("r1-a1", "c2", failed=("tool",))],
            prompts={"c2": "List the deadlines."},
            outputs={},
            climb_id=climb.id,
            routed={"c2": "fails_on_every_arm"},
        )
        source = tmp_path / "rollouts.jsonl"
        source.write_text("".join(json.dumps(r) + "\n" for r in records), "utf-8")
        made = import_traces(source, tmp_path / "set")
        lines = (tmp_path / "set" / "cases.jsonl").read_text("utf-8").splitlines()
        imported = [Case.model_validate_json(line) for line in lines]
        assert made.cases == 2
        assert [(c.id, c.prompt, c.metadata["outcome"]) for c in imported] == [
            ("test-climb.c2.base.0", "List the deadlines.", 0.0),
            ("test-climb.c2.r1-a1.0", "List the deadlines.", 0.0),
        ]
        assert imported[0].metadata["signal"] == "fails_on_every_arm"
