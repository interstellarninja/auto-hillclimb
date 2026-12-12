"""Fetch only the LAB tasks that are asked for, at a pinned tag.

LAB (``harveyai/harvey-labs``, MIT) is about 2 GB in full, nearly all of it task documents.
A climb needs a handful of tasks, so this makes a blob-less, depth-one clone of the pinned tag
with no checkout, then a sparse checkout of ``LICENSE``, ``CHANGELOG.md`` and the requested
task directories. Only those files' blobs are downloaded.

    ~/.cache/auto-hillclimb/lab/<tag>/           the checkout, outside this repository
    ~/.cache/auto-hillclimb/lab/<tag>/FETCH.json  the tag, the resolved commit, what was fetched

The commands are built by pure functions so the tests never touch the network.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.adapters.common.options import CACHE_DIR
from auto_hillclimb.core.errors import BenchmarkError

__all__ = [
    "ALWAYS_FETCHED",
    "DEFAULT_SUBSET",
    "DEFAULT_TAG",
    "FETCH_RECORD",
    "LAB_REPO_URL",
    "FetchRecord",
    "cache_root",
    "clone_command",
    "fetch",
    "load_record",
    "sparse_commands",
]

LAB_REPO_URL = "https://github.com/harveyai/harvey-labs"
DEFAULT_TAG = "v1.4.0"
FETCH_RECORD = "FETCH.json"

#: Fetched with every task: the licence the copy is held under and upstream's own list of
#: score-affecting changes.
ALWAYS_FETCHED: tuple[str, ...] = ("LICENSE", "CHANGELOG.md")

#: The declared default subset: eight banking and finance tasks with figure-bearing rubrics.
#: All eight exist at ``v1.4.0``.
DEFAULT_SUBSET: tuple[str, ...] = (
    "banking-finance/compare-credit-agreement-to-commitment-letter",
    "banking-finance/compare-credit-agreement-against-term-sheet",
    "banking-finance/identify-issues-in-borrower-financial-statements",
    "banking-finance/identify-issues-in-commitment-letter",
    "banking-finance/identify-issues-in-compliance-certificate",
    "banking-finance/compare-compliance-certificate-against-financial-covenants",
    "banking-finance/compare-borrower-covenant-compliance-analysis",
    "banking-finance/extract-key-terms-from-borrower-financial-statements",
)

_TAG = re.compile(r"^v\d+(\.\d+){1,2}$")
_TASK = re.compile(r"^[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*$")
_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")

Run = Callable[[Sequence[str]], str]


class FetchRecord(BaseModel):
    """What a checkout holds. Written beside it; the adapter's content hash reads it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    tag: str
    commit: str
    tasks: tuple[str, ...]
    also: tuple[str, ...] = ()
    #: The size of the downloaded pack, in kibibytes (``git count-objects -v``).
    pack_kib: int = 0


def cache_root(tag: str = DEFAULT_TAG) -> Path:
    return CACHE_DIR / "lab" / tag


def _check(tag: str, tasks: Sequence[str], also: Sequence[str]) -> None:
    if not _TAG.fullmatch(tag):
        raise BenchmarkError(f"{tag!r} is not a LAB release tag such as {DEFAULT_TAG}")
    bad = [task for task in tasks if not _TASK.fullmatch(task)]
    if bad:
        raise BenchmarkError(
            f"not a LAB task name (<practice-area>/<task>): {', '.join(sorted(bad))}"
        )
    odd = [path for path in also if not _PATH.fullmatch(path) or ".." in path.split("/")]
    if odd:
        raise BenchmarkError(f"not a path inside the LAB repository: {', '.join(sorted(odd))}")


def clone_command(tag: str, dest: Path, url: str = LAB_REPO_URL) -> list[str]:
    """A clone with no blobs, no history and no files: trees and the one commit only."""
    _check(tag, (), ())
    return [
        "git",
        "clone",
        "--quiet",
        "--filter=blob:none",
        "--no-checkout",
        "--depth",
        "1",
        "--branch",
        tag,
        url,
        str(dest),
    ]


def sparse_commands(
    tag: str, tasks: Sequence[str], dest: Path, also: Sequence[str] = ()
) -> list[list[str]]:
    """Narrow the checkout to the always-fetched files, ``also`` and the tasks, then check
    the tag out. The patterns are anchored, so a task never pulls in a namesake elsewhere."""
    _check(tag, tasks, also)
    git = ["git", "-C", str(dest)]
    files = [f"/{path}" for path in ALWAYS_FETCHED]
    extra = [f"/{path}/" if "." not in path.rsplit("/", 1)[-1] else f"/{path}" for path in also]
    folders = [f"/tasks/{task}/" for task in tasks]
    patterns = list(dict.fromkeys([*files, *extra, *folders]))
    return [
        [*git, "sparse-checkout", "set", "--no-cone", *patterns],
        [*git, "checkout", "--quiet", "--detach", f"refs/tags/{tag}"],
    ]


def _run(command: Sequence[str]) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BenchmarkError(f"`{' '.join(command)}` failed: {done.stderr.strip()[-400:]}")
    return done.stdout


def load_record(dest: Path) -> FetchRecord:
    path = dest / FETCH_RECORD
    try:
        return FetchRecord.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchmarkError(
            f"{dest} is not a LAB checkout made by `auto-hillclimb bench fetch lab`: {exc}"
        ) from exc


def fetch(
    tasks: Sequence[str],
    *,
    tag: str = DEFAULT_TAG,
    dest: Path | None = None,
    also: Sequence[str] = (),
    url: str = LAB_REPO_URL,
    run: Run = _run,
) -> FetchRecord:
    """Fetch ``tasks`` at ``tag`` into ``dest``, keeping whatever was fetched there before.

    Raises:
        BenchmarkError: A name is malformed, a git command fails, or a task is not in the
            tag (the message lists the tasks of that practice area that are).
    """
    _check(tag, tasks, also)
    dest = dest or cache_root(tag)
    git = ["git", "-C", str(dest)]
    kept_tasks: tuple[str, ...] = ()
    kept_also: tuple[str, ...] = ()
    if (dest / ".git").exists():
        if (dest / FETCH_RECORD).exists():
            before = load_record(dest)
            if (before.tag, before.url) != (tag, url):
                raise BenchmarkError(f"{dest} holds {before.url} at {before.tag}, not {tag}")
            kept_tasks, kept_also = before.tasks, before.also
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        run(clone_command(tag, dest, url))

    for area in sorted({task.split("/")[0] for task in tasks}):
        listed = run([*git, "ls-tree", "-d", "--name-only", f"refs/tags/{tag}", f"tasks/{area}/"])
        present = {line.removeprefix("tasks/") for line in listed.splitlines() if line}
        missing = sorted(
            task for task in tasks if task.startswith(f"{area}/") and task not in present
        )
        if missing:
            raise BenchmarkError(
                f"not in LAB {tag}: {', '.join(missing)}. "
                f"{area} has: {', '.join(sorted(present)) or 'no tasks'}"
            )

    all_tasks = tuple(dict.fromkeys([*kept_tasks, *tasks]))
    all_also = tuple(dict.fromkeys([*kept_also, *also]))
    for command in sparse_commands(tag, all_tasks, dest, all_also):
        run(command)
    commit = run([*git, "rev-parse", "HEAD"]).strip()
    if not _COMMIT.fullmatch(commit):
        raise BenchmarkError(f"{dest} has no resolved commit for {tag}: {commit!r}")
    counted = dict(
        line.split(": ", 1)
        for line in run([*git, "count-objects", "-v"]).splitlines()
        if ": " in line
    )
    record = FetchRecord(
        url=url,
        tag=tag,
        commit=commit,
        tasks=all_tasks,
        also=all_also,
        pack_kib=int(counted.get("size-pack", "0")),
    )
    (dest / FETCH_RECORD).write_text(
        json.dumps(record.model_dump(mode="json"), indent=1) + "\n", "utf-8"
    )
    return record
