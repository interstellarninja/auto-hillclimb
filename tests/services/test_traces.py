"""Deployed-agent traces with outcomes become a frozen case set. The fixture is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.task import Case
from auto_hillclimb.services.traces import import_traces

TRACES: list[dict[str, object]] = [
    {
        "id": "t-001",
        "prompt": "When is the next repayment due?",
        "completion": "On the first of the month.",
        "outcome": "pass",
        "metadata": {"channel": "chat"},
    },
    {"prompt": "Close my account.", "completion": "Done.", "outcome": False},
    {"prompt": "What is my balance?", "completion": "I cannot see it."},
    {"id": "t-004", "prompt": "Explain the fee.", "outcome": 0.25, "context": "fee table v2"},
]


#: The hash of TRACES as imported before the episode roles existed.
HASH_BEFORE_ROLES = "29fa9ce01af29717c7f57c028127054c2e734e7173bdd1529cd5f8ee3b5f14b6"


def write(tmp_path: Path, rows: list[dict[str, object]]) -> Path:
    path = tmp_path / "traces.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    return path


class TestImportTraces:
    def test_given_traces_with_outcomes_when_imported_then_each_becomes_a_case(
        self, tmp_path: Path
    ) -> None:
        manifest = import_traces(write(tmp_path, TRACES), tmp_path / "set")
        lines = (tmp_path / "set" / "cases.jsonl").read_text("utf-8").splitlines()
        cases = [Case.model_validate_json(line) for line in lines]
        assert [c.id for c in cases] == ["t-001", "t-bf253003", "t-004"]
        assert cases[0].metadata == {
            "channel": "chat",
            "outcome": 1.0,
            "reference_completion": "On the first of the month.",
            "source_line": 1,
        }
        assert (cases[2].context, cases[2].metadata["outcome"]) == ("fee table v2", 0.25)
        assert (manifest.cases, manifest.skipped) == (3, 1)
        assert json.loads((tmp_path / "set" / "manifest.json").read_text("utf-8")) == (
            manifest.model_dump(mode="json")
        )

    def test_given_the_same_traces_twice_when_imported_then_the_hash_is_the_same(
        self, tmp_path: Path
    ) -> None:
        first = import_traces(write(tmp_path, TRACES), tmp_path / "a")
        second = import_traces(write(tmp_path, TRACES), tmp_path / "b")
        assert first.case_set_hash == second.case_set_hash
        assert len(first.case_set_hash) == 64

    def test_given_a_set_already_written_when_imported_differently_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        import_traces(write(tmp_path, TRACES), tmp_path / "set")
        with pytest.raises(ClimbRefused, match="is frozen"):
            import_traces(write(tmp_path, TRACES[:1]), tmp_path / "set")
        assert import_traces(write(tmp_path, TRACES), tmp_path / "set").cases == 3

    def test_given_two_traces_with_one_id_when_imported_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="line 2: the case id t-001 is used twice"):
            import_traces(write(tmp_path, [TRACES[0], TRACES[0]]), tmp_path / "set")

    def test_given_an_outcome_out_of_range_when_imported_then_the_line_is_named(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="line 1: "):
            import_traces(write(tmp_path, [{"prompt": "x", "outcome": 3}]), tmp_path / "set")

    def test_given_the_command_when_run_then_the_hash_is_printed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["import-traces", str(write(tmp_path, TRACES)), str(tmp_path / "s")]) == 0
        out = capsys.readouterr().out
        assert out.startswith("3 cases (1 trace without an outcome skipped), case set ")


class TestEpisodeRoles:
    """The same lines may carry the roles an episode needs: an expected answer, an outcome kind,
    where the line came from and a split."""

    def test_given_a_derived_episode_without_an_outcome_when_imported_then_it_is_a_case(
        self, tmp_path: Path
    ) -> None:
        rows: list[dict[str, object]] = [
            {
                "id": "e1",
                "prompt": "Check the ratio.",
                "expected": {"verdict": "breach"},
                "outcome_kind": "derived",
                "metadata": {"entity": "acme"},
            }
        ]
        manifest = import_traces(write(tmp_path, rows), tmp_path / "set")
        line = (tmp_path / "set" / "cases.jsonl").read_text("utf-8").splitlines()[0]
        assert (manifest.cases, manifest.skipped) == (1, 0)
        assert Case.model_validate_json(line).metadata == {
            "entity": "acme",
            "outcome_kind": "derived",
            "source_line": 1,
            "expected": {"verdict": "breach"},
        }

    def test_given_a_measured_line_without_an_outcome_when_imported_then_it_is_skipped(
        self, tmp_path: Path
    ) -> None:
        rows: list[dict[str, object]] = [
            {"prompt": "p", "expected": {"verdict": "within"}, "outcome_kind": "measured"}
        ]
        assert import_traces(write(tmp_path, rows), tmp_path / "set").skipped == 1

    def test_given_a_held_out_synthetic_line_when_imported_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        rows: list[dict[str, object]] = [
            {"prompt": "p", "outcome": 1, "origin": "synthetic", "split": "held_out"}
        ]
        with pytest.raises(
            ClimbRefused, match=r"line 1: (.|\n)*a synthetic case is never held out"
        ):
            import_traces(write(tmp_path, rows), tmp_path / "set")

    def test_given_a_split_when_imported_then_the_case_keeps_it(self, tmp_path: Path) -> None:
        rows: list[dict[str, object]] = [
            {"id": "h", "prompt": "p", "outcome": 1, "origin": "override", "split": "held_out"}
        ]
        import_traces(write(tmp_path, rows), tmp_path / "set")
        line = (tmp_path / "set" / "cases.jsonl").read_text("utf-8").splitlines()[0]
        case = Case.model_validate_json(line)
        assert (case.split, case.metadata["origin"]) == ("held_out", "override")

    def test_given_lines_without_roles_when_imported_then_the_hash_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        manifest = import_traces(write(tmp_path, TRACES), tmp_path / "set")
        assert manifest.case_set_hash == HASH_BEFORE_ROLES
