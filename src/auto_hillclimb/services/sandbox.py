"""The proposer's working copy: only the surface, the evaluation out of reach.

    <tmp>/arms/<slot>/tree/...       a copy of the surface files; the proposer edits here
                                     (empty when the base has none and an arm may create
                                     them: ``may_be_empty``)
    <tmp>/arms/<slot>/manifest.json  {"changes": "...", "provenance": "..."}, by the proposer
    <tmp>/ledger/ledger.jsonl        read-only: earlier attempts
    <tmp>/ledger/cases.jsonl         read-only: their per-case results
    <tmp>/feedback/<run>.md          read-only: per scored run, the criteria not passed and
                                     the judge's reason for each
    <tmp>/feedback/slices.md         read-only: where the misses an arm can fix fall, by case
                                     key, with their levers (`FailureRouting.slice_by`)
    <tmp>/feedback/priors.md         read-only: what other climbs on the same base kept
                                     (`Climb.priors`)
    <tmp>/traces/<run>.jsonl         read-only: that run's trace, with long text cut
    <tmp>/reference/...              read-only: the files the surface names as reference
    <tmp>/attempts/<arm>.diff        read-only: the diff of each earlier arm of the climb

The pristine snapshot is held outside the folder. Each arm's diff is computed here from the
files found in its slot; nothing the proposer says about its own change is trusted.
"""

from __future__ import annotations

import difflib
import json
import os
import shutil
import stat
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import JsonValue, ValidationError

from auto_hillclimb.core.errors import SandboxError
from auto_hillclimb.core.types import (
    Arm,
    CaseResult,
    FileChange,
    LedgerRow,
    Manifest,
    Surface,
    Workcopy,
    arm_fingerprint,
)

__all__ = ["DirSandbox", "diff_files", "surface_files", "trimmed_trace"]

#: The longest text a trimmed trace keeps of any one value, and the most lines of one trace.
TRACE_TEXT_CHARS = 2_000
TRACE_MAX_LINES = 400


REFERENCE_DIR = "reference"
ATTEMPTS_DIR = "attempts"


def _freeze(top: Path) -> None:
    """Make every file and folder under ``top`` read-only, deepest first."""
    for folder, _, filenames in os.walk(top, topdown=False, followlinks=False):
        for name in filenames:
            (Path(folder) / name).chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        Path(folder).chmod(stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP)


def _trim(value: JsonValue) -> JsonValue:
    if isinstance(value, str) and len(value) > TRACE_TEXT_CHARS:
        return f"{value[:TRACE_TEXT_CHARS]} [cut: {len(value) - TRACE_TEXT_CHARS} more characters]"
    if isinstance(value, dict):
        return {key: _trim(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trim(item) for item in value]
    return value


def trimmed_trace(path: Path) -> str | None:
    """A JSON-lines trace with every long text cut, or None when ``path`` is not one."""
    try:
        lines = path.read_text("utf-8").splitlines()
        kept = [json.dumps(_trim(json.loads(line)), ensure_ascii=False) for line in lines if line]
    except (OSError, ValueError):
        return None
    if len(kept) > TRACE_MAX_LINES:
        kept = [*kept[:TRACE_MAX_LINES], json.dumps({"cut": len(kept) - TRACE_MAX_LINES})]
    return "".join(f"{line}\n" for line in kept)


def _feedback(result: CaseResult) -> str:
    passed = sum(1 for c in result.criteria if c.verdict == "pass")
    lines = [
        f"# {result.arm_id} on {result.case_id}, trial {result.trial}",
        "",
        f"Status {result.status}; {passed} of {len(result.criteria)} criteria passed"
        + (f"; reward {result.reward:.4f}" if result.reward is not None else "")
        + ".",
    ]
    if result.error:
        lines += ["", f"Error: {result.error}"]
    missed = [c for c in result.criteria if c.verdict != "pass"]
    if missed:
        lines += ["", "## Criteria not passed, with the judge's reason", ""]
        lines += [
            f"- {c.id} ({c.verdict})" + (f": {' '.join(c.reason.split())}" if c.reason else "")
            for c in missed
        ]
    return "\n".join(lines) + "\n"


def _stem(result: CaseResult) -> str:
    case = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in result.case_id)
    return f"{result.arm_id}__{case}__t{result.trial}"


def _scan(tree: Path) -> tuple[dict[str, str], list[str], list[str]]:
    """Text files by relative path, then the symlinks and the non-text files found."""
    files: dict[str, str] = {}
    symlinks: list[str] = []
    binary: list[str] = []
    if tree.is_symlink():
        return files, ["."], binary
    for folder, dirnames, filenames in os.walk(tree, followlinks=False):
        here = Path(folder)
        for name in sorted(dirnames):
            if (here / name).is_symlink():
                symlinks.append((here / name).relative_to(tree).as_posix())
        for name in sorted(filenames):
            path = here / name
            rel = path.relative_to(tree).as_posix()
            if path.is_symlink():
                symlinks.append(rel)
                continue
            try:
                files[rel] = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                binary.append(rel)
    return files, sorted(symlinks), sorted(binary)


def surface_files(base: Path, surface: Surface, *, may_be_empty: bool = False) -> dict[str, str]:
    """The surface's files under ``base``, as text by relative path. None at all is an error
    unless ``may_be_empty``: the surface names files an arm may create."""
    files, symlinks, binary = _scan(base)
    inside = {rel: text for rel, text in files.items() if surface.contains(rel)}
    odd = [rel for rel in (*symlinks, *binary) if surface.contains(rel)]
    if odd:
        raise SandboxError(f"the surface holds a symlink or a non-text file: {', '.join(odd)}")
    if not inside and not may_be_empty:
        raise SandboxError(f"no file under {base} matches the surface {list(surface.include)}")
    return inside


def diff_files(before: Mapping[str, str], files: Sequence[FileChange]) -> str:
    """A unified diff of ``files`` against the text in ``before``, by path."""
    chunks: list[str] = []
    for change in files:
        old = before.get(change.path)
        chunks.extend(
            difflib.unified_diff(
                [] if old is None else old.splitlines(keepends=True),
                [] if change.content is None else change.content.splitlines(keepends=True),
                fromfile="/dev/null" if old is None else f"a/{change.path}",
                tofile="/dev/null" if change.content is None else f"b/{change.path}",
            )
        )
    return "".join(line if line.endswith("\n") else line + "\n" for line in chunks)


def _manifest(path: Path) -> Manifest | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return Manifest.model_validate(json.loads(path.read_text("utf-8")))
    except (ValueError, ValidationError):
        return None


class DirSandbox:
    def __init__(self, parent: Path | None = None) -> None:
        self._parent = parent
        self._snapshots: dict[str, dict[str, str]] = {}

    def open(
        self,
        base: Path,
        surface: Surface,
        slots: Sequence[str],
        rows: Sequence[LedgerRow],
        results: Sequence[CaseResult],
        attempts: Sequence[Arm] = (),
        notes: Mapping[str, str] | None = None,
        *,
        may_be_empty: bool = False,
    ) -> Workcopy:
        snapshot = surface_files(base, surface, may_be_empty=may_be_empty)
        every, _, _ = _scan(base)
        reference = {rel: text for rel, text in every.items() if surface.is_reference(rel)}
        if self._parent is not None:
            self._parent.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="auto-hillclimb-", dir=self._parent))
        for slot in slots:
            tree = root / "arms" / slot / "tree"
            # Made even when the base has no surface file, so a slot can create one.
            tree.mkdir(parents=True)
            for rel, text in snapshot.items():
                target = tree / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, "utf-8")
        ledger = root / "ledger"
        ledger.mkdir()
        (ledger / "ledger.jsonl").write_text(
            "".join(row.model_dump_json() + "\n" for row in rows), "utf-8"
        )
        (ledger / "cases.jsonl").write_text(
            "".join(result.model_dump_json() + "\n" for result in results), "utf-8"
        )
        feedback, traces = root / "feedback", root / "traces"
        feedback.mkdir()
        traces.mkdir()
        for result in results:
            (feedback / f"{_stem(result)}.md").write_text(_feedback(result), "utf-8")
            trace = trimmed_trace(Path(result.trace_path)) if result.trace_path else None
            if trace is not None:
                (traces / f"{_stem(result)}.jsonl").write_text(trace, "utf-8")
        for name, text in (notes or {}).items():
            if "/" in name or name.startswith("."):
                raise SandboxError(f"a feedback note is one file name, not {name!r}")
            (feedback / name).write_text(text, "utf-8")
        for rel, text in reference.items():
            target = root / REFERENCE_DIR / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, "utf-8")
        tried = root / ATTEMPTS_DIR
        tried.mkdir()
        for arm in attempts:
            (tried / f"{arm.id}.diff").write_text(arm.diff, "utf-8")
        for top in (ledger, feedback, traces, tried, root / REFERENCE_DIR):
            if top.is_dir():
                _freeze(top)
        self._snapshots[str(root)] = snapshot
        return Workcopy(root=str(root), slots=tuple(slots))

    def collect(self, workcopy: Workcopy, parent: Arm, ids: Mapping[str, str]) -> tuple[Arm, ...]:
        snapshot = self._snapshots[workcopy.root]
        arms: list[Arm] = []
        for slot in workcopy.slots:
            folder = Path(workcopy.root) / "arms" / slot
            files, symlinks, binary = (
                ({}, ["."], []) if folder.is_symlink() else _scan(folder / "tree")
            )
            manifest_path = folder / "manifest.json"
            if manifest_path.is_symlink():
                symlinks = sorted([*symlinks, "manifest.json"])
            manifest = _manifest(manifest_path)
            skipped = {*symlinks, *binary}
            changes = tuple(
                FileChange(path=rel, content=files.get(rel))
                for rel in sorted({*snapshot, *files})
                if rel not in skipped and snapshot.get(rel) != files.get(rel)
            )
            if not (changes or symlinks or binary or manifest):
                continue
            arms.append(
                Arm(
                    id=ids[slot],
                    parent_id=parent.id,
                    kind="candidate",
                    diff=diff_files(snapshot, changes),
                    files=changes,
                    manifest=manifest,
                    symlinks=tuple(symlinks),
                    binary=tuple(binary),
                    fingerprint=arm_fingerprint(parent.fingerprint, changes),
                )
            )
        return tuple(arms)

    def close(self, workcopy: Workcopy) -> None:
        self._snapshots.pop(workcopy.root, None)
        root = Path(workcopy.root)
        for name in ("ledger", "feedback", "traces", ATTEMPTS_DIR, REFERENCE_DIR):
            top = root / name
            if top.is_dir() and not top.is_symlink():
                for folder, _, _ in os.walk(top, followlinks=False):
                    Path(folder).chmod(stat.S_IRWXU)
        shutil.rmtree(root, ignore_errors=True)
