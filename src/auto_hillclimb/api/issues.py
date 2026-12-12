"""``import-issues``: a repository's public issues as trace lines, read only.

import-issues <owner/repo> <out.jsonl> [--pick N ...] [--since DATE] [--label L ...] [--limit N]
        [--fact NAME]

The issues are read with ``gh`` when it is on the path, else from GitHub's REST API with no
token; if ``gh`` fails (not signed in, say), the REST API is read instead. Nothing is ever
written to GitHub: ``gh issue list`` and ``gh issue view`` and plain GET requests only, and no
credential is sent or read. What is kept and how a line looks is `services/issues.py`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Final, Literal

from pydantic import JsonValue

from auto_hillclimb.api.command import WRITES, Commands, ExitCode, add_command
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.services.capture import write_capture
from auto_hillclimb.services.issues import (
    Issue,
    issue_lines,
    parse_repo,
    read_issues,
    select_issues,
)

__all__ = ["add_commands", "fetch_issues"]

API: Final = "https://api.github.com"
#: The fields ``gh`` is asked for, the ones `services.issues.Issue` reads.
GH_FIELDS: Final = "number,title,body,labels,state,createdAt,url"
#: The most issues one call reads: the REST API without a token allows 60 requests an hour.
MOST: Final = 500
_PAGE: Final = 100
#: The most pages one REST call reads: pull requests share the pages with issues.
_PAGES: Final = 10

#: Runs ``gh`` with these arguments: its exit code and what it printed. A test replaces it.
GhRunner = Callable[[Sequence[str]], tuple[int, str]]
#: GETs a URL and returns its body. A test replaces it.
HttpGet = Callable[[str], bytes]


def _gh(argv: Sequence[str]) -> tuple[int, str]:
    done = subprocess.run(["gh", *argv], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout


def _gh_runner() -> GhRunner | None:
    """``gh``, when it is on the path."""
    return _gh if shutil.which("gh") else None


def _get(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "auto-hillclimb"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body: bytes = response.read()
            return body
    except urllib.error.HTTPError as exc:
        raise ClimbRefused(f"GET {url} answered {exc.code}: {exc.reason}") from None
    except urllib.error.URLError as exc:
        raise ClimbRefused(f"GET {url} failed: {exc.reason}") from None


def _json(text: str | bytes, where: str) -> JsonValue:
    try:
        value: JsonValue = json.loads(text)
    except ValueError as exc:
        raise ClimbRefused(f"{where} did not answer JSON: {exc}") from None
    return value


def _records(value: JsonValue, where: str) -> list[JsonValue]:
    if isinstance(value, dict):
        return [value]
    if not isinstance(value, list):
        raise ClimbRefused(f"{where} answered neither an issue nor a list of them")
    return value


def _by_gh(
    repo: str,
    run: GhRunner,
    *,
    pick: Sequence[int],
    since: date | None,
    labels: Sequence[str],
    limit: int,
) -> list[Issue] | None:
    """The issues as ``gh`` reads them, or None when it fails."""
    records: list[JsonValue] = []
    calls: list[list[str]] = []
    if pick:
        calls = [["issue", "view", str(n), "--repo", repo, "--json", GH_FIELDS] for n in pick]
    else:
        argv = ["issue", "list", "--repo", repo, "--state", "all", "--limit", str(limit)]
        argv += ["--json", GH_FIELDS]
        for label in labels:
            argv += ["--label", label]
        if since is not None:
            argv += ["--search", f"created:>={since.isoformat()}"]
        calls = [argv]
    for argv in calls:
        code, out = run(argv)
        if code != 0:
            return None
        records += _records(_json(out, "gh"), "gh")
    return read_issues(records, "gh")


def _by_rest(
    repo: str,
    get: HttpGet,
    *,
    pick: Sequence[int],
    since: date | None,
    labels: Sequence[str],
    limit: int,
) -> list[Issue]:
    base = f"{API}/repos/{repo}/issues"
    if pick:
        records = [_json(get(f"{base}/{n}"), f"{base}/{n}") for n in pick]
        return read_issues(records, "rest")
    issues: list[Issue] = []
    page = 1
    while len(issues) < limit and page <= _PAGES:
        query: dict[str, str | int] = {
            "state": "all",
            "sort": "created",
            "direction": "desc",
            "per_page": _PAGE,
            "page": page,
        }
        if labels:
            query["labels"] = ",".join(labels)
        if since is not None:
            query["since"] = f"{since.isoformat()}T00:00:00Z"
        url = f"{base}?{urllib.parse.urlencode(query)}"
        records = _records(_json(get(url), url), url)
        if not records:
            break
        read = read_issues(records, "rest")
        issues += read
        if since is not None and read and read[-1].created_at.date() < since:
            break
        page += 1
    return issues


def fetch_issues(
    repo: str,
    *,
    pick: Sequence[int] = (),
    since: date | None = None,
    labels: Sequence[str] = (),
    limit: int = 30,
    run: GhRunner | None = None,
    get: HttpGet = _get,
) -> tuple[list[Issue], Literal["gh", "rest"]]:
    """The chosen issues of ``repo`` and how they were read. ``run``: ``gh``, when it is on the
    path (None: not there)."""
    parse_repo(repo)
    if pick and (since is not None or labels):
        raise ClimbRefused("--pick names the issues; --since and --label choose them instead")
    if not 1 <= limit <= MOST:
        raise ClimbRefused(f"--limit is from 1 to {MOST}, not {limit}")
    read = None
    if run is not None:
        read = _by_gh(repo, run, pick=pick, since=since, labels=labels, limit=limit)
    way: Literal["gh", "rest"] = "gh"
    if read is None:
        way = "rest"
        read = _by_rest(repo, get, pick=pick, since=since, labels=labels, limit=limit)
    return select_issues(read, pick=pick, since=since, labels=labels, limit=limit), way


def _import_issues(args: argparse.Namespace) -> int:
    if args.out.exists():
        raise ClimbRefused(f"{args.out} exists; issue lines are written once, to a new file")
    run = _gh_runner()
    issues, way = fetch_issues(
        args.repo,
        pick=args.pick,
        since=args.since,
        labels=args.label,
        limit=args.limit,
        run=run,
        get=_get,
    )
    count = write_capture(
        issue_lines(args.repo, issues, args.fact), args.out, what="an issues file"
    )
    for issue in issues:
        sys.stdout.write(f"#{issue.number}  {issue.state:<6}  {issue.title[:72]}\n")
    then = (
        f"each line's outcome is fail; score them with {{id, fact: {args.fact}}}, the fact "
        "the target reports true when the problem did not happen"
        if args.fact
        else "add each line's expected answer and outcome_kind: derived (or an outcome)"
    )
    sys.stdout.write(
        f"{count} issue(s) read via {way}, written to {args.out}; {then}, then import-traces\n"
    )
    return ExitCode.OK


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"a date is YYYY-MM-DD, not {text!r}") from None


def add_commands(commands: Commands) -> None:
    issues = add_command(
        commands,
        "import-issues",
        "write a repository's public issues as trace lines, read only on GitHub",
        tag=WRITES,
        example="auto-hillclimb import-issues owner/repo issues.jsonl --label bug --limit 20",
    )
    issues.add_argument("repo", help="a public GitHub repository, owner/name")
    issues.add_argument("out", type=Path, help="the JSON-lines file the lines are written to")
    issues.add_argument(
        "--pick",
        type=int,
        action="append",
        default=[],
        metavar="N",
        help="an issue a person picked, by number; repeat it; not with --since or --label",
    )
    issues.add_argument(
        "--since", type=_day, default=None, metavar="DATE", help="created on or after this day"
    )
    issues.add_argument(
        "--label",
        action="append",
        default=[],
        metavar="L",
        help="carrying this label; repeat it: each one",
    )
    issues.add_argument(
        "--limit",
        type=int,
        default=30,
        metavar="N",
        help=f"the most issues, newest first (<= {MOST})",
    )
    issues.add_argument(
        "--fact",
        default=None,
        metavar="NAME",
        help="each issue is a failure the target reports as this fact; default: a person fills "
        "each line's expected answer",
    )
    issues.set_defaults(handler=_import_issues)
