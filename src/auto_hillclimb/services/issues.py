"""Public issues of a harness's repository as trace lines, for a person to complete and
`import-traces` to freeze into a case set.

    gh issue list --json ...  or  GET /repos/<o>/<r>/issues  (read by `api/issues.py`)
         │   one record per issue, in either shape; a pull request is dropped
         ▼
    Issue            number, title, body, labels, state, created_at, url
         │   chosen: the numbers a person picked, or the ones a filter selects
         ▼
    one line per issue:
        {id: <repo>-<number>, prompt: <title, then the body>, origin: recorded,
         metadata: {source: github_issue, issue_repo, issue_number, issue_url, issue_state,
                    issue_labels, issue_created_at}}
        with ``fact``: outcome fail, outcome_kind measured, metadata.fact

The situation is the issue's: its title and body, the template comments taken out and the
body cut at `BODY_LIMIT` characters. An issue says what went wrong, not what a right answer
carries, so a line has no ``outcome`` and `import-traces` skips it until a person adds an
``expected`` answer with ``outcome_kind: derived`` (or an ``outcome``). With a fact named, the
issue's report is the line's outcome (``fail``, observed by its reporter) and the case is
scored by a ``{id, fact: <name>}`` rule of the `episodes` benchmark: the target reports
whether the problem happened. No author, comment or reaction is read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from auto_hillclimb.core.errors import ClimbRefused

__all__ = [
    "BODY_LIMIT",
    "Issue",
    "issue_lines",
    "parse_repo",
    "read_issues",
    "select_issues",
]

#: The most characters of an issue's body a line keeps.
BODY_LIMIT: Final = 8000
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_BLANK = re.compile(r"\n{3,}")


class Issue(BaseModel):
    """One issue as both ways of reading it give it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int = Field(ge=1)
    title: str = Field(min_length=1)
    body: str = ""
    labels: tuple[str, ...] = ()
    state: Literal["open", "closed"]
    created_at: datetime
    url: str


def parse_repo(text: str) -> tuple[str, str]:
    """``owner/name`` as its two parts; anything else is refused."""
    if not _REPO.match(text):
        raise ClimbRefused(f"a repository is owner/name, not {text!r}")
    owner, name = text.split("/")
    return owner, name


def _one(record: Mapping[str, Any], shape: Literal["gh", "rest"]) -> Issue | None:
    if shape == "rest":
        if "pull_request" in record:
            return None
        fields = {
            "number": record.get("number"),
            "title": record.get("title"),
            "body": record.get("body") or "",
            "labels": tuple(label["name"] for label in record.get("labels") or ()),
            "state": record.get("state"),
            "created_at": record.get("created_at"),
            "url": record.get("html_url"),
        }
    else:
        if "/pull/" in str(record.get("url", "")):
            return None
        fields = {
            "number": record.get("number"),
            "title": record.get("title"),
            "body": record.get("body") or "",
            "labels": tuple(label["name"] for label in record.get("labels") or ()),
            "state": str(record.get("state", "")).lower(),
            "created_at": record.get("createdAt"),
            "url": record.get("url"),
        }
    return Issue.model_validate(fields)


def read_issues(records: Iterable[JsonValue], shape: Literal["gh", "rest"]) -> list[Issue]:
    """The issues among ``records`` as `gh issue list --json` (``gh``) or the REST API
    (``rest``) gives them; a pull request is left out."""
    issues: list[Issue] = []
    for record in records:
        if not isinstance(record, dict):
            raise ClimbRefused(f"an issue record is an object, not {type(record).__name__}")
        try:
            issue = _one(record, shape)
        except (KeyError, TypeError, ValidationError) as exc:
            raise ClimbRefused(f"issue {record.get('number')!r} is not readable: {exc}") from exc
        if issue is not None:
            issues.append(issue)
    return issues


def select_issues(
    issues: Sequence[Issue],
    *,
    pick: Sequence[int] = (),
    since: date | None = None,
    labels: Sequence[str] = (),
    limit: int | None = None,
) -> list[Issue]:
    """The issues a person picked, in the order picked (each must be there); or, with none
    picked, those created on or after ``since`` carrying every label, newest first, at most
    ``limit``."""
    if pick:
        by_number = {issue.number: issue for issue in issues}
        missing = [n for n in pick if n not in by_number]
        if missing:
            raise ClimbRefused(
                "no issue " + ", ".join(f"#{n}" for n in missing) + " was read (a pull request "
                "is not an issue)"
            )
        return [by_number[n] for n in dict.fromkeys(pick)]
    chosen = sorted(
        (
            issue
            for issue in issues
            if (since is None or issue.created_at.date() >= since)
            and all(label in issue.labels for label in labels)
        ),
        key=lambda issue: issue.number,
        reverse=True,
    )
    return chosen if limit is None else chosen[:limit]


def _situation(issue: Issue) -> str:
    body = _BLANK.sub("\n\n", _COMMENT.sub("", issue.body).replace("\r\n", "\n")).strip()
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT] + "\n[cut]"
    return f"{issue.title}\n\n{body}" if body else issue.title


def issue_lines(
    repo: str, issues: Sequence[Issue], fact: str | None = None
) -> list[dict[str, JsonValue]]:
    """One trace line per issue, in the importer's shape (`services.traces`)."""
    _, name = parse_repo(repo)
    if fact is not None and not fact.strip():
        raise ClimbRefused("a fact's name is not blank")
    lines: list[dict[str, JsonValue]] = []
    for issue in issues:
        metadata: dict[str, JsonValue] = {
            "source": "github_issue",
            "issue_repo": repo,
            "issue_number": issue.number,
            "issue_url": issue.url,
            "issue_state": issue.state,
            "issue_labels": list(issue.labels),
            "issue_created_at": issue.created_at.isoformat(),
        }
        line: dict[str, JsonValue] = {
            "id": f"{name}-{issue.number}",
            "prompt": _situation(issue),
            "origin": "recorded",
        }
        if fact is not None:
            line["outcome"] = "fail"
            line["outcome_kind"] = "measured"
            metadata["fact"] = fact
        line["metadata"] = metadata
        lines.append(line)
    return lines
