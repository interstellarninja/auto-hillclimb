"""The grader-content tripwire: strings and file globs a benchmark declares as its grader's own
(`LeakMarkers`), which must never appear in the proposer's working copy or in an arm.

A tripwire on the boundary, not the defence itself: when it fires, the read path that put the
grader's text there is the bug, not the marker list.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated

from pydantic import Field

from auto_hillclimb.core.climb import Frozen, matches_glob

__all__ = ["MIN_MARKER_CHARS", "LeakMarkers", "find_leak"]

#: The shortest marker string: a shorter one would fire on ordinary text.
MIN_MARKER_CHARS = 12


class LeakMarkers(Frozen):
    """What a benchmark's grader holds that no proposer may see: ``strings`` (a judge prompt's
    fixed text, a rubric's wording) and ``globs`` of file paths (a task's tests, its reference
    solution), matched against a path and every tail of it."""

    strings: tuple[Annotated[str, Field(min_length=MIN_MARKER_CHARS)], ...] = ()
    globs: tuple[Annotated[str, Field(min_length=1)], ...] = ()

    @property
    def empty(self) -> bool:
        return not self.strings and not self.globs


def _tails(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[i:]) for i in range(len(parts))]


def find_leak(markers: LeakMarkers | None, files: Iterable[tuple[str, str | None]]) -> str | None:
    """The first marker found, as ``marker '<m>' in <path>`` or ``<path> matches the grader
    glob '<g>'``; None when there is none. ``files``: path and text (None: a removed file)."""
    if markers is None or markers.empty:
        return None
    for path, text in files:
        for glob in markers.globs:
            if any(matches_glob((glob,), tail) for tail in _tails(path)):
                return f"{path} matches the grader glob {glob!r}"
        for marker in markers.strings:
            if marker in path or (text is not None and marker in text):
                return f"marker {marker!r} in {path}"
    return None
