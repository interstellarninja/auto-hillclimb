"""Fetch Terminal-Bench 2 at a pinned commit.

Terminal-Bench 2 (``harbor-framework/terminal-bench-2``, Apache-2.0) is about 45 MB of packed
objects for 89 tasks, so the whole tree of one commit is fetched, with no history.

    ~/.cache/auto-hillclimb/terminal-bench-2/<commit>/            the checkout
    ~/.cache/auto-hillclimb/terminal-bench-2/<commit>/FETCH.json  where it came from

The commands are built by pure functions so the tests never touch the network.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.adapters.common.options import CACHE_DIR
from auto_hillclimb.core.errors import BenchmarkError

__all__ = [
    "DEFAULT_COMMIT",
    "DEFAULT_HELD_OUT",
    "DEFAULT_SEARCH",
    "FETCH_RECORD",
    "REPO_URL",
    "FetchRecord",
    "cache_root",
    "fetch",
    "fetch_commands",
    "load_record",
]

REPO_URL: Final = "https://github.com/harbor-framework/terminal-bench-2"
#: The head of the default branch on 7 December 2026 ("Add task metadata to task manifests").
DEFAULT_COMMIT: Final = "2fd12b88aafdd04a52c298e3940bcb189f9766d6"
FETCH_RECORD: Final = "FETCH.json"

#: The declared subset. Every task here is built from a Debian-based, multi-architecture base
#: image and from files that are still there to fetch, so it builds for this machine's own
#: architecture in a minute or two; gives the agent 900 seconds; asks for one processor and
#: 2 GB; and downloads nothing large. By the benchmark's own labels the search tasks are one
#: easy, two medium and one hard, and the held-out tasks three medium and one hard (of the
#: benchmark's four easy tasks, one is in the search set, one can no longer be built, and two
#: install large packages from a slow mirror on arm64).
DEFAULT_SEARCH: Final[tuple[str, ...]] = (
    "cobol-modernization",
    "sqlite-db-truncate",
    "log-summary-date-ranges",
    "cancel-async-tasks",
)
DEFAULT_HELD_OUT: Final[tuple[str, ...]] = (
    "nginx-request-logging",
    "kv-store-grpc",
    "multi-source-data-merger",
    "fix-code-vulnerability",
)

_COMMIT: Final = re.compile(r"^[0-9a-f]{40}$")

Run = Callable[[Sequence[str]], str]


class FetchRecord(BaseModel):
    """Where a checkout came from. Written beside it; the content hash reads it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    commit: str


def cache_root(commit: str = DEFAULT_COMMIT) -> Path:
    return CACHE_DIR / "terminal-bench-2" / commit


def fetch_commands(commit: str, dest: Path, url: str = REPO_URL) -> list[list[str]]:
    """One commit's tree and nothing else: no history, no branch."""
    if not _COMMIT.fullmatch(commit):
        raise BenchmarkError(f"{commit!r} is not a full commit id")
    git = ["git", "-C", str(dest)]
    return [
        ["git", "init", "--quiet", str(dest)],
        [*git, "remote", "add", "origin", url],
        [*git, "fetch", "--quiet", "--depth", "1", "origin", commit],
        [*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"],
    ]


def _run(command: Sequence[str]) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BenchmarkError(f"`{' '.join(command)}` failed: {done.stderr.strip()[-400:]}")
    return done.stdout


def load_record(dest: Path) -> FetchRecord:
    try:
        return FetchRecord.model_validate_json((dest / FETCH_RECORD).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchmarkError(
            f"{dest.name} is not a Terminal-Bench checkout made by "
            f"`auto-hillclimb bench fetch terminal-bench`: {exc}"
        ) from exc


def fetch(
    commit: str = DEFAULT_COMMIT,
    *,
    dest: Path | None = None,
    url: str = REPO_URL,
    run: Run = _run,
) -> FetchRecord:
    """Fetch ``commit`` into ``dest``; a checkout already there at that commit is kept.

    Raises:
        BenchmarkError: The commit id is malformed, a git command fails, or ``dest`` holds
            another commit.
    """
    dest = dest or cache_root(commit)
    if (dest / FETCH_RECORD).exists():
        before = load_record(dest)
        if (before.url, before.commit) != (url, commit):
            raise BenchmarkError(f"{dest.name} holds {before.url} at {before.commit}")
        return before
    commands = fetch_commands(commit, dest, url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for command in commands:
        run(command)
    head = run(["git", "-C", str(dest), "rev-parse", "HEAD"]).strip()
    if head != commit:
        raise BenchmarkError(f"the checkout is at {head!r}, not at {commit}")
    record = FetchRecord(url=url, commit=commit)
    (dest / FETCH_RECORD).write_text(
        json.dumps(record.model_dump(mode="json"), indent=1) + "\n", "utf-8"
    )
    return record
