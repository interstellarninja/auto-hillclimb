"""The checks the engine never delegates: is this arm allowed, and is the evaluation the one
that was declared."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from auto_hillclimb.core.errors import EvaluationDrift
from auto_hillclimb.core.ports import BenchmarkAdapter
from auto_hillclimb.core.reward import Reward
from auto_hillclimb.core.types import Arm, Climb, Surface, arm_fingerprint

__all__ = ["check_arm", "control_arm", "scorer_identity", "surface_hash", "verify_frozen"]


def surface_hash(surface: Surface) -> str:
    """The base's content: a hash over every file under ``surface.root`` the surface's globs
    take in, by path and bytes. It is the base arm's fingerprint, so two bases with different
    surface files are never one base."""
    root = Path(surface.root)
    files: list[list[str]] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        relative = path.relative_to(root).as_posix()
        if surface.contains(relative):
            files.append([relative, hashlib.sha256(path.read_bytes()).hexdigest()])
    body = json.dumps(["surface", files])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def check_arm(surface: Surface, arm: Arm) -> str | None:
    """Why ``arm`` is refused, or None when it may be built."""
    if arm.symlinks:
        return f"symlink in the arm: {', '.join(arm.symlinks)}"
    if arm.binary:
        return f"non-text file in the arm: {', '.join(arm.binary)}"
    if arm.manifest is None:
        return "no manifest"
    if not arm.manifest.changes.strip():
        return "the manifest does not say what changed"
    if not arm.manifest.provenance.strip():
        return "the manifest states no provenance"
    if not arm.files:
        return "the arm changes nothing"
    outside = [path for path in arm.changed_paths if not surface.contains(path)]
    if outside:
        return f"outside the surface: {', '.join(outside)}"
    if len(arm.files) > surface.max_files_changed:
        return f"{len(arm.files)} files changed; the surface allows {surface.max_files_changed}"
    return None


def control_arm(parent: Arm, round: int) -> Arm:
    """The arm with no change that runs beside the others. Only the engine makes one."""
    return Arm(
        id=f"r{round}-control",
        parent_id=parent.id,
        kind="control",
        fingerprint=arm_fingerprint(parent.fingerprint, ()),
    )


def scorer_identity(benchmark: BenchmarkAdapter, reward: Reward) -> str:
    """The climb's scorer hash: the benchmark's judge and rubric, and the reward over them."""
    body = json.dumps([benchmark.scorer_hash(), reward.content_hash])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def verify_frozen(climb: Climb, benchmark: BenchmarkAdapter, reward: Reward) -> None:
    """Raise `EvaluationDrift` when the benchmark or the scorer is not the declared one."""
    moved: list[str] = []
    if benchmark.content_hash() != climb.benchmark_hash:
        moved.append("the benchmark changed since the climb was declared")
    if scorer_identity(benchmark, reward) != climb.scorer_hash:
        moved.append("the scorer changed since the climb was declared")
    if moved:
        raise EvaluationDrift("; ".join(moved))
