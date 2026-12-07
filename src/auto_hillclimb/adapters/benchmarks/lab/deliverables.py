"""Match the filenames a task asked for against the files the agent wrote.

LAB's own scorer is forgiving about names: it resolves an expected filename by exact match,
then by "the only file with that extension", then by keyword overlap on the stem, and last by
asking a model. A scorer that demanded the exact name would mark a harness lower than the
benchmark marks it. The first three steps are here; the model call is not, because it is an
unmetered extra call on the scoring path. `DeliverableResolution.unresolved` names what that
costs.

A file whose stem is ``output`` is the agent's thread export, never a deliverable, and is
left out of matching, as upstream leaves it out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["DeliverableResolution", "resolve_deliverables"]


def _keywords(filename: str) -> set[str]:
    stem = Path(filename).stem.lower().replace("-", " ").replace("_", " ")
    return set(stem.split())


def _is_thread_export(filename: str) -> bool:
    return Path(filename).stem.lower() == "output"


@dataclass(frozen=True)
class DeliverableResolution:
    """How each expected filename was matched to a file on disk."""

    #: ``{expected filename: actual filename}`` for every deliverable that found a file.
    resolved: dict[str, str] = field(default_factory=dict)
    #: Expected filenames with no candidate. Every criterion scoped only to these fails.
    unresolved: tuple[str, ...] = ()
    #: ``{expected: (actual, why)}``: matched, but not by its exact name.
    inexact: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Files the agent wrote that no deliverable claimed.
    extra: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return not self.unresolved


def resolve_deliverables(
    expected: Mapping[str, str] | Sequence[str], output_dir: Path
) -> DeliverableResolution:
    """Resolve expected filenames against ``output_dir``, searched recursively. Never raises:
    a missing folder is a run in which the agent wrote nothing."""
    wanted = tuple(expected.values()) if isinstance(expected, Mapping) else tuple(expected)
    actual = (
        sorted(f.name for f in output_dir.rglob("*") if f.is_file()) if output_dir.is_dir() else []
    )
    resolved: dict[str, str] = {}
    inexact: dict[str, tuple[str, str]] = {}
    unresolved: list[str] = []
    used: set[str] = set()
    for name in wanted:
        if name in actual:
            resolved[name] = name
            used.add(name)
            continue
        suffix = Path(name).suffix.lower()
        candidates = [
            f
            for f in actual
            if f not in used and not _is_thread_export(f) and Path(f).suffix.lower() == suffix
        ]
        match: str | None
        if len(candidates) == 1:
            match, reason = candidates[0], f"only file with a {suffix} extension"
        else:
            match, overlap = _best_keyword_match(name, candidates)
            reason = f"keyword overlap on {overlap} word(s)"
        if match is None:
            unresolved.append(name)
            continue
        resolved[name] = match
        inexact[name] = (match, reason)
        used.add(match)
    return DeliverableResolution(
        resolved=resolved,
        unresolved=tuple(unresolved),
        inexact=inexact,
        extra=tuple(f for f in actual if f not in used and not _is_thread_export(f)),
    )


def _best_keyword_match(expected: str, candidates: Sequence[str]) -> tuple[str | None, int]:
    """The candidate sharing the most stem words with ``expected``; ties go to sort order,
    so the result never depends on how the filesystem lists a folder."""
    target = _keywords(expected)
    best: str | None = None
    best_overlap = 0
    for candidate in sorted(candidates):
        overlap = len(target & _keywords(candidate))
        if overlap > best_overlap:
            best, best_overlap = candidate, overlap
    return best, best_overlap
