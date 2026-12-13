"""Reading a run directory's arms as a lineage, and a surface's files as they stand.

Read only, except ``write_incumbent`` and ``write_arm``, which write an ended climb's surface
(as its incumbent or one arm leaves it) into a folder of the caller's choosing. Every kind of
steering that needs a winner's files (release, redirect, widen, an auto step's parent, the arms
race's freeze and harness versions) reads them here.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from auto_hillclimb.core.types import BASE_ARM_ID, Arm, ClimbState, LedgerRow, Surface
from auto_hillclimb.services.decisions import DecisionRefused
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.sandbox import surface_files

#: Hashes a surface's files (`engine.checks.surface_hash`): read from the folders given, or
#: from its root alone when None.
type SurfaceHash = Callable[[Surface, Mapping[str, Path] | None], str]

__all__ = [
    "READ_THE_EVALUATION",
    "ancestor_ids",
    "harness_versions",
    "incumbent_tree",
    "lineage",
    "lineage_files",
    "operator_arms",
    "surface_paths",
    "versioned",
    "write_arm",
    "write_incumbent",
]


def lineage(ledger: FileLedger, arm_id: str) -> list[Arm]:
    """The arm and its ancestors in the climb, base first, the base left out. An arm seen
    twice ends the walk."""
    chain: list[Arm] = []
    seen: set[str] = set()
    current: str | None = arm_id
    while current is not None and current != BASE_ARM_ID and current not in seen:
        seen.add(current)
        arm = ledger.load_arm(current)
        chain.append(arm)
        current = arm.parent_id
    return list(reversed(chain))


def ancestor_ids(ledger: FileLedger, arm_id: str) -> list[str]:
    """The arm's id and its ancestors', newest first, the base left out."""
    return [arm.id for arm in reversed(lineage(ledger, arm_id))]


def harness_versions(state: ClimbState) -> dict[str, str]:
    """Each arm that became the incumbent, by arm id, with its harness version: the base is
    ``v0``, then each epoch's kept arm ``v1``, ``v2``, ... in the order it was kept. Derived
    from the recorded selections, never stored, so any run directory reads the same way. An
    arm kept again keeps its first version."""
    versions = {BASE_ARM_ID: "v0"}
    incumbent = BASE_ARM_ID
    for selection in sorted(state.selections, key=lambda s: s.epoch):
        incumbent = selection.incumbent_id or selection.winner_id or incumbent
        versions.setdefault(incumbent, f"v{len(versions)}")
    return versions


def versioned(arm_id: str, versions: dict[str, str]) -> str:
    """``v1 (e1-a1)`` for an arm with a harness version, else the arm id."""
    return f"{versions[arm_id]} ({arm_id})" if arm_id in versions else arm_id


def operator_arms(rows: Sequence[LedgerRow]) -> list[str]:
    """The arms the operator wrote (``origin: operator``), in the order first recorded."""
    found: list[str] = []
    for row in rows:
        if row.origin == "operator" and row.kind != "proposer" and row.arm_id not in found:
            found.append(row.arm_id)
    return found


#: What an operator arm's mark says, wherever it is shown.
READ_THE_EVALUATION = "the proposer could read the evaluation"


def lineage_files(ledger: FileLedger, arm_id: str) -> dict[str, str | None]:
    """Every file the arm's lineage changed from the base, as it stands in the arm (None:
    removed). Read from the recorded arms, not from a variant a target may have removed."""
    files: dict[str, str | None] = {}
    for step in lineage(ledger, arm_id):
        files.update({f.path: f.content for f in step.files})
    return files


def surface_paths(root: Path, surface: Surface) -> dict[str, Path]:
    """Every file under ``root`` the surface takes in, by relative path, in path order."""
    return {
        rel: path
        for path in sorted(p for p in root.rglob("*") if p.is_file())
        if surface.contains(rel := path.relative_to(root).as_posix())
    }


def incumbent_tree(
    run_dir: Path, arm_id: str | None, *, surface_hash: SurfaceHash
) -> tuple[dict[str, str], dict[str, str]]:
    """The base's surface files (as the climb built them, `_built_base`) and the arm's,
    applying its lineage's changes in order. Refused when the base no longer hashes (by
    ``surface_hash``, over the folders the climb recorded reading it from, ``base_sources``)
    as the climb began."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    sources = (
        None
        if state.base_sources is None
        else {folder: Path(where) for folder, where in state.base_sources.items()}
    )
    if state.base_hash is not None and surface_hash(climb.surface, sources) != state.base_hash:
        raise DecisionRefused(
            "the base's surface changed since the climb began; its change would not apply"
        )
    base = _built_base(ledger, climb.surface)
    files = dict(base)
    for arm in lineage(ledger, arm_id) if arm_id else []:
        for change in arm.files:
            if change.content is None:
                files.pop(change.path, None)
            else:
                files[change.path] = change.content
    return base, files


def _built_base(ledger: FileLedger, surface: Surface) -> dict[str, str]:
    """The base's surface files as the climb built and scored them: the base variant in the
    run directory when it holds the surface (a target may lay the surface there from elsewhere,
    as hermes lays ``hermes-src/`` from its export), else the declaration's surface root (a run
    directory without the variant). None at all, when the climb built a base that had none
    (the engine let it begin because an arm may create them, `engine.checks.creatable`)."""
    built = ledger.variant_dir(BASE_ARM_ID)
    if built.is_dir() and any(
        surface.contains(p.relative_to(built).as_posix()) for p in built.rglob("*") if p.is_file()
    ):
        return surface_files(built, surface)
    # A base the climb built with no surface file had none: its arms created them.
    return surface_files(Path(surface.root), surface, may_be_empty=built.is_dir())


def write_incumbent(run_dir: Path, dest: Path, *, surface_hash: SurfaceHash) -> str | None:
    """Write an ended climb's surface as its incumbent leaves it into ``dest``: the winner's
    files for a reported climb, else the base's. Returns the winner's id, or None for the
    base. Refused when the base's surface changed since the climb began."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    if state.terminal is None:
        raise DecisionRefused(f"climb {climb.id} has not ended")
    source = state.terminal.winner_id if state.terminal.kind == "reported" else None
    write_arm(run_dir, dest, source, surface_hash=surface_hash)
    return source


def write_arm(run_dir: Path, dest: Path, arm_id: str | None, *, surface_hash: SurfaceHash) -> None:
    """Write the climb's surface root into ``dest`` with ``arm_id``'s lineage applied (None:
    the base's files). Refused when the base's surface changed since the climb began."""
    climb = FileLedger(run_dir).load_climb()
    base, files = incumbent_tree(run_dir, arm_id, surface_hash=surface_hash)
    shutil.copytree(Path(climb.surface.root), dest, symlinks=True)
    for path in base.keys() - files.keys():
        (dest / path).unlink()
    for path, text in files.items():
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        (dest / path).write_text(text, "utf-8")
