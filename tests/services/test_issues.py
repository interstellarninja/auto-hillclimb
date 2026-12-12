"""Public issues become trace lines a person completes. The recorded issues are invented."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.services.issues import (
    BODY_LIMIT,
    Issue,
    issue_lines,
    parse_repo,
    read_issues,
    select_issues,
)
from auto_hillclimb.services.traces import import_traces

GOLDEN = Path(__file__).parents[1] / "api" / "golden" / "issues"


def recorded(name: str) -> list[object]:
    value = json.loads((GOLDEN / name).read_text("utf-8"))
    return value if isinstance(value, list) else [value]


def issue(number: int, *, labels: tuple[str, ...] = (), day: int = 1, body: str = "") -> Issue:
    return Issue(
        number=number,
        title=f"issue {number}",
        body=body,
        labels=labels,
        state="open",
        created_at=datetime(2026, 12, day, tzinfo=UTC),
        url=f"https://github.com/example/agent/issues/{number}",
    )


class TestReadIssues:
    def test_given_gh_and_rest_records_when_read_then_both_give_the_same_issues(self) -> None:
        by_gh = read_issues(recorded("gh-list.json"), "gh")  # type: ignore[arg-type]
        by_rest = read_issues(recorded("rest-page-1.json"), "rest")  # type: ignore[arg-type]
        assert by_gh == by_rest
        assert [(i.number, i.state, i.labels) for i in by_gh] == [
            (42, "open", ("bug", "agent")),
            (41, "closed", ("docs",)),
            (37, "closed", ("bug",)),
        ]
        assert by_gh[2].body == ""

    def test_given_a_pull_request_when_read_then_it_is_left_out(self) -> None:
        numbers = [i.number for i in read_issues(recorded("rest-page-1.json"), "rest")]  # type: ignore[arg-type]
        assert 40 not in numbers

    def test_given_a_record_with_no_title_when_read_then_it_is_refused(self) -> None:
        with pytest.raises(ClimbRefused, match="issue 9 is not readable"):
            read_issues([{"number": 9, "state": "OPEN", "createdAt": "2026-12-01T00:00:00Z"}], "gh")


class TestSelectIssues:
    def test_given_picked_numbers_when_selected_then_exactly_those_in_the_picked_order(
        self,
    ) -> None:
        issues = [issue(1), issue(2), issue(3)]
        assert [i.number for i in select_issues(issues, pick=[3, 1, 3])] == [3, 1]

    def test_given_a_picked_number_not_read_when_selected_then_it_is_refused(self) -> None:
        with pytest.raises(ClimbRefused, match="no issue #7 was read"):
            select_issues([issue(1)], pick=[1, 7])

    def test_given_a_filter_when_selected_then_newest_first_by_day_label_and_limit(self) -> None:
        issues = [
            issue(1, labels=("bug",), day=1),
            issue(2, labels=("bug", "agent"), day=5),
            issue(3, labels=("docs",), day=6),
            issue(4, labels=("bug",), day=7),
        ]
        chosen = select_issues(issues, since=date(2026, 12, 5), labels=["bug"], limit=5)
        assert [i.number for i in chosen] == [4, 2]
        assert [i.number for i in select_issues(issues, limit=2)] == [4, 3]


class TestIssueLines:
    def test_given_an_issue_when_written_then_its_line_is_the_situation_with_no_outcome(
        self,
    ) -> None:
        [first, *_] = read_issues(recorded("gh-list.json"), "gh")  # type: ignore[arg-type]
        [line] = issue_lines("example/agent", [first])
        assert line == {
            "id": "agent-42",
            "prompt": "Agent loops on the same grep call\n\nThe agent called grep 390 times.\n\n"
            "Expected: it says the line is absent.",
            "origin": "recorded",
            "metadata": {
                "source": "github_issue",
                "issue_repo": "example/agent",
                "issue_number": 42,
                "issue_url": "https://github.com/example/agent/issues/42",
                "issue_state": "open",
                "issue_labels": ["bug", "agent"],
                "issue_created_at": "2026-12-08T10:00:00+00:00",
            },
        }

    def test_given_a_fact_when_written_then_the_line_fails_as_measured_and_names_it(
        self,
    ) -> None:
        [line] = issue_lines("example/agent", [issue(5)], fact="stopped_in_time")
        assert (line["outcome"], line["outcome_kind"]) == ("fail", "measured")
        assert isinstance(line["metadata"], dict) and line["metadata"]["fact"] == "stopped_in_time"

    def test_given_a_long_body_when_written_then_it_is_cut_and_says_so(self) -> None:
        [line] = issue_lines("example/agent", [issue(5, body="x" * (BODY_LIMIT + 10))])
        assert line["prompt"] == "issue 5\n\n" + "x" * BODY_LIMIT + "\n[cut]"

    def test_given_a_repo_that_is_not_owner_and_name_when_written_then_it_is_refused(
        self,
    ) -> None:
        with pytest.raises(ClimbRefused, match="a repository is owner/name"):
            parse_repo("agent")


class TestIssuesIntoCases:
    def test_given_lines_a_person_has_not_filled_when_imported_then_each_is_skipped(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "issues.jsonl"
        lines = issue_lines("example/agent", [issue(1), issue(2)])
        source.write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
        made = import_traces(source, tmp_path / "cases")
        assert (made.cases, made.skipped) == (0, 2)

    def test_given_a_line_a_person_filled_when_imported_then_a_match_rule_reads_it(
        self, tmp_path: Path
    ) -> None:
        [line] = issue_lines("example/agent", [issue(1)])
        line |= {"expected": {"answer": "absent"}, "outcome_kind": "derived"}
        source = tmp_path / "issues.jsonl"
        source.write_text(json.dumps(line) + "\n", "utf-8")
        made = import_traces(source, tmp_path / "cases")
        bench = EpisodesBenchmark(
            tmp_path / "cases" / "cases.jsonl", success=[{"id": "right", "match": "answer"}]
        )
        assert made.cases == 1
        assert [c.id for c in bench.cases("full")] == ["agent-1"]

    def test_given_fact_lines_when_imported_then_a_fact_rule_reads_them_with_no_expected(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "issues.jsonl"
        lines = issue_lines("example/agent", [issue(1), issue(2)], fact="stopped_in_time")
        source.write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
        made = import_traces(source, tmp_path / "cases")
        bench = EpisodesBenchmark(
            tmp_path / "cases" / "cases.jsonl",
            success=[{"id": "no_loop", "fact": "stopped_in_time"}],
        )
        assert (made.cases, made.skipped) == (2, 0)
        assert [c.id for c in bench.cases("full")] == ["agent-1", "agent-2"]
        assert [c.metadata["outcome"] for c in bench.cases("full")] == [0.0, 0.0]
