"""``import-issues`` reads issues with gh, or the REST API without a token, and writes lines.

No network: gh and the HTTP GET are replaced by recorded answers (invented issues).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from auto_hillclimb.api import issues as command
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.issues import GH_FIELDS, fetch_issues
from auto_hillclimb.core.errors import ClimbRefused

GOLDEN = Path(__file__).parent / "golden" / "issues"


def answer(name: str) -> str:
    return (GOLDEN / name).read_text("utf-8")


class Gh:
    """``gh`` as recorded: each call's arguments kept, a fixed answer given."""

    def __init__(self, code: int = 0, out: str = "") -> None:
        self.code, self.out = code, out
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str]) -> tuple[int, str]:
        self.calls.append(list(argv))
        return self.code, self.out


class Rest:
    """The REST API as recorded: the first page from a file, every later page empty."""

    def __init__(self, first: str = "rest-page-1.json", **by_url: str) -> None:
        self.first, self.by_url = first, by_url
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if url in self.by_url:
            return answer(self.by_url[url]).encode()
        page = parse_qs(urlsplit(url).query).get("page")
        return (answer(self.first) if page == ["1"] else "[]").encode()


class TestFetchIssues:
    def test_given_gh_when_listed_then_it_is_asked_read_only_with_the_filters(self) -> None:
        gh, rest = Gh(out=answer("gh-list.json")), Rest()
        issues, way = fetch_issues(
            "example/agent", since=date(2026, 12, 1), labels=["bug"], limit=5, run=gh, get=rest
        )
        assert way == "gh" and rest.urls == []
        assert gh.calls == [
            [
                *("issue", "list", "--repo", "example/agent", "--state", "all", "--limit", "5"),
                *("--json", GH_FIELDS, "--label", "bug", "--search", "created:>=2026-12-01"),
            ]
        ]
        assert [i.number for i in issues] == [42]

    def test_given_no_gh_when_listed_then_the_rest_api_is_read_without_a_token(self) -> None:
        rest = Rest()
        issues, way = fetch_issues("example/agent", limit=30, run=None, get=rest)
        assert way == "rest"
        assert rest.urls == [
            "https://api.github.com/repos/example/agent/issues?state=all&sort=created"
            "&direction=desc&per_page=100&page=1",
            "https://api.github.com/repos/example/agent/issues?state=all&sort=created"
            "&direction=desc&per_page=100&page=2",
        ]
        assert [i.number for i in issues] == [42, 41, 37]

    def test_given_gh_fails_when_listed_then_the_rest_api_is_read_instead(self) -> None:
        issues, way = fetch_issues("example/agent", run=Gh(code=4), get=Rest())
        assert (way, [i.number for i in issues]) == ("rest", [42, 41, 37])

    def test_given_picked_numbers_when_read_then_each_is_viewed_alone(self) -> None:
        gh = Gh(out=answer("gh-view-37.json"))
        issues, _ = fetch_issues("example/agent", pick=[37], run=gh, get=Rest())
        assert gh.calls == [["issue", "view", "37", "--repo", "example/agent", "--json", GH_FIELDS]]
        rest = Rest(**{"https://api.github.com/repos/example/agent/issues/37": "rest-37.json"})
        by_rest, _ = fetch_issues("example/agent", pick=[37], run=None, get=rest)
        assert issues == by_rest and [i.number for i in issues] == [37]

    def test_given_a_picked_pull_request_when_read_then_it_is_refused(self) -> None:
        rest = Rest(**{"https://api.github.com/repos/example/agent/issues/40": "rest-40.json"})
        with pytest.raises(ClimbRefused, match="no issue #40 was read"):
            fetch_issues("example/agent", pick=[40], run=None, get=rest)

    @pytest.mark.parametrize(
        ("kwargs", "refusal"),
        [
            ({"pick": [1], "labels": ["bug"]}, "--pick names the issues"),
            ({"limit": 0}, "--limit is from 1 to 500, not 0"),
        ],
    )
    def test_given_a_bad_choice_when_fetched_then_it_is_refused_before_any_read(
        self, kwargs: dict[str, object], refusal: str
    ) -> None:
        gh, rest = Gh(), Rest()
        with pytest.raises(ClimbRefused, match=refusal):
            fetch_issues("example/agent", run=gh, get=rest, **kwargs)  # type: ignore[arg-type]
        assert (gh.calls, rest.urls) == ([], [])


class TestImportIssuesCommand:
    def test_given_a_label_when_run_then_the_lines_are_written_and_listed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(command, "_gh_runner", lambda: None)
        monkeypatch.setattr(command, "_get", Rest())
        out = tmp_path / "issues.jsonl"
        assert main(["import-issues", "example/agent", str(out), "--label", "bug"]) == 0
        lines = [json.loads(x) for x in out.read_text("utf-8").splitlines()]
        assert [x["id"] for x in lines] == ["agent-42", "agent-37"]
        assert capsys.readouterr().out == (
            "#42  open    Agent loops on the same grep call\n"
            "#37  closed  Empty reply after a thinking-only turn\n"
            f"2 issue(s) read via rest, written to {out}; add each line's expected answer and "
            "outcome_kind: derived (or an outcome), then import-traces\n"
        )

    def test_given_an_existing_file_when_run_then_it_is_refused_before_any_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rest = Rest()
        monkeypatch.setattr(command, "_gh_runner", lambda: None)
        monkeypatch.setattr(command, "_get", rest)
        out = tmp_path / "issues.jsonl"
        out.write_text("a person's edits\n", "utf-8")
        assert main(["import-issues", "example/agent", str(out)]) == 2
        assert out.read_text("utf-8") == "a person's edits\n" and rest.urls == []
