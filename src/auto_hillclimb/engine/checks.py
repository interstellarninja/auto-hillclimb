"""The checks the engine never delegates: is this arm allowed, and is the evaluation the one
that was declared."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath

import yaml

from auto_hillclimb.core.components import SURFACE_COMPONENT, default_component
from auto_hillclimb.core.errors import EvaluationDrift
from auto_hillclimb.core.leaks import LeakMarkers, find_leak
from auto_hillclimb.core.ports import BenchmarkAdapter, SurfaceSourced
from auto_hillclimb.core.reward import Reward
from auto_hillclimb.core.types import Arm, Climb, Component, Surface, arm_fingerprint

__all__ = [
    "ArmAxes",
    "arm_axes",
    "changed_keys",
    "check_arm",
    "component_refusal",
    "control_arm",
    "creatable",
    "has_surface_file",
    "scorer_identity",
    "surface_hash",
    "surface_sources",
    "verify_frozen",
]

#: Reads a file of the arm's parent by its path under the surface root; None when it has none.
type ParentText = Callable[[str], str | None]


def surface_hash(surface: Surface, sources: Mapping[str, Path] | None = None) -> str:
    """The base's content: a hash over every file the surface's globs take in, by path and
    bytes. It is the base arm's fingerprint, so two bases with different surface files are
    never one base. ``sources`` (`surface_sources`) names where each folder of the surface is
    read from; None reads ``surface.root`` alone, as a run directory without
    ``base_sources`` began. Read from the root alone, both give the same hash."""
    if sources is None:
        root = Path(surface.root)
        files: list[list[str]] = []
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            relative = path.relative_to(root).as_posix()
            if surface.contains(relative):
                files.append([relative, hashlib.sha256(path.read_bytes()).hexdigest()])
    else:
        found = _sourced_files(surface, sources)
        files = [
            [relative, hashlib.sha256(found[relative].read_bytes()).hexdigest()]
            for relative in sorted(found, key=PurePosixPath)
        ]
    body = json.dumps(["surface", files])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def creatable(surface: Surface, declared: Sequence[Component]) -> bool:
    """Whether an arm may create a surface file the base does not have: every glob of the
    surface is one a component the target itself names holds (the glob, or the path it
    spells). A target names its optional files this way (pi's ``SYSTEM.md``, a ``skills/``
    folder); one that names no component says nothing about which files it reads, so a
    surface of files it does not have is a mistake in the declaration."""
    named = [c for c in declared if c.name != SURFACE_COMPONENT]
    return all(
        any(glob in c.include or c.contains(glob) for c in named) for glob in surface.include
    )


def has_surface_file(surface: Surface, sources: Mapping[str, Path]) -> bool:
    """Whether any file under ``sources`` is on the surface."""
    return bool(_sourced_files(surface, sources))


def surface_sources(target: object, surface: Surface) -> dict[str, Path]:
    """Where the surface's files are read from: what the target names (`SurfaceSourced`),
    else the surface root alone."""
    if isinstance(target, SurfaceSourced):
        return {_folder(k): Path(v) for k, v in target.surface_sources().items()}
    return {"": Path(surface.root)}


def _folder(name: str) -> str:
    return name.strip("/")


def _sourced_files(surface: Surface, sources: Mapping[str, Path]) -> dict[str, Path]:
    """Each surface path the globs take in, and the file it is read from: under the longest
    folder of ``sources`` that holds it."""
    folders = {_folder(name): Path(where) for name, where in sources.items()}

    def owner(relative: str) -> str:
        holding = [f for f in folders if not f or relative.startswith(f"{f}/")]
        return max(holding, key=len) if holding else ""

    found: dict[str, Path] = {}
    for folder, where in folders.items():
        prefix = f"{folder}/" if folder else ""
        for path in _walk(where, surface, prefix):
            relative = prefix + path.relative_to(where).as_posix()
            if surface.contains(relative) and owner(relative) == folder:
                found[relative] = path
    return found


def _walk(where: Path, surface: Surface, prefix: str) -> list[Path]:
    """The files under ``where`` a glob of the surface may take in. The surface root is read
    whole; another source only below the plain folders its globs name (a whole export is
    large), and whole when a glob starts with a wildcard."""
    if not where.is_dir():
        return []
    if not prefix:
        return [p for p in where.rglob("*") if p.is_file()]
    starts: set[Path] = set()
    for pattern in surface.include:
        if not pattern.startswith(prefix):
            if any(ch in pattern.split("/", 1)[0] for ch in "*?["):
                return [p for p in where.rglob("*") if p.is_file()]
            continue
        parts = pattern[len(prefix) :].split("/")
        plain = list(itertools.takewhile(lambda part: not any(c in part for c in "*?["), parts))
        starts.add(where.joinpath(*plain))
    walked: set[Path] = set()
    for start in starts:
        if start.is_file():
            walked.add(start)
        elif start.is_dir():
            walked.update(p for p in start.rglob("*") if p.is_file())
    return sorted(walked)


def check_arm(
    surface: Surface,
    arm: Arm,
    components: Sequence[Component] = (),
    parent: ParentText | None = None,
    markers: LeakMarkers | None = None,
    *,
    declared: Sequence[Component] = (),
    max_axes: int | None = 1,
    max_files: int | None = None,
) -> str | None:
    """Why ``arm`` is refused, or None when it may be built. ``components``: the ones the
    surface opens (`core.components.open_components`); none, and the surface is one piece.
    ``parent`` reads the parent's files, to tell which keys of a split config file moved.
    ``markers``: the benchmark's grader text, which no arm may hold. ``declared``: the target's
    own components, whose axes are counted when the surface opens none. ``max_axes``: the most
    axes the arm may span (None: no limit, a composed arm). ``max_files``: the most files it
    may change, when not the surface's."""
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
    allowed = surface.max_files_changed if max_files is None else max_files
    if len(arm.files) > allowed:
        return f"{len(arm.files)} files changed; the surface allows {allowed}"
    manifest = (("manifest.json", f"{arm.manifest.changes}\n{arm.manifest.provenance}"),)
    leak = find_leak(markers, (*((f.path, f.content) for f in arm.files), *manifest))
    if leak:
        return f"grader text in the arm: {leak}"
    read = parent or (lambda _path: None)
    if components:
        return component_refusal(components, arm, read, max_axes)
    if declared and max_axes is not None:
        return _axes_refusal(arm_axes(declared, arm, read, default_component(surface)), max_axes)
    return None


def _leaves(value: object, prefix: str = "") -> dict[str, object]:
    if isinstance(value, Mapping) and value:
        found: dict[str, object] = {}
        for key, item in value.items():
            found.update(_leaves(item, f"{prefix}.{key}" if prefix else str(key)))
        return found
    return {prefix: value} if prefix else {}


def _parsed(path: str, text: str | None) -> object:
    if text is None:
        return {}
    if path.endswith(".json"):
        return json.loads(text)
    if path.endswith((".yaml", ".yml")):
        return yaml.safe_load(text)
    raise ValueError(f"{path} is neither JSON nor YAML")


def changed_keys(path: str, before: str | None, after: str | None) -> tuple[str, ...] | None:
    """The dotted keys of a JSON or YAML file whose values differ between ``before`` and
    ``after`` (None: no file); a list is one value. None when either side cannot be read:
    the target's own check refuses such a file at build."""
    try:
        old, new = _leaves(_parsed(path, before)), _leaves(_parsed(path, after))
    except (ValueError, yaml.YAMLError):
        return None
    missing = object()
    return tuple(
        sorted(k for k in old.keys() | new.keys() if old.get(k, missing) != new.get(k, missing))
    )


def _owns(component: Component, key: str) -> bool:
    return any(key == k or key.startswith(f"{k}.") for k in component.arm_keys)


def _owner_of(owners: Sequence[Component], key: str) -> str | None:
    for component in owners:
        for name, owner in component.keys.items():
            if key == name or key.startswith(f"{name}."):
                return owner
    return None


#: Each axis an arm's changes are on, with what it changes there (``<component>: <where>``).
type ArmAxes = dict[str, list[str]]


def _touched(
    components: Sequence[Component], arm: Arm, parent: ParentText, fallback: Component | None
) -> tuple[dict[str, list[str]], list[str]]:
    """Where each component is changed by ``arm``, by component name, and the changes no
    component holds. ``fallback``: the component a file none of them holds is put on (then
    nothing is outside; a key no component holds is left to the target's check)."""
    touched: dict[str, list[str]] = {}
    outside: list[str] = []
    for change in arm.files:
        owners = [c for c in components if c.contains(change.path)]
        whole = [c for c in owners if not c.arm_keys]
        if not owners:
            if fallback is None:
                outside.append(change.path)
            else:
                touched.setdefault(fallback.name, []).append(change.path)
        elif whole:
            for component in whole:
                touched.setdefault(component.name, []).append(change.path)
        else:
            keys = changed_keys(change.path, parent(change.path), change.content)
            for key in keys or ():
                holder = next((c for c in owners if _owns(c, key)), None)
                if holder is not None:
                    touched.setdefault(holder.name, []).append(f"{change.path} {key}")
                    continue
                if fallback is None:
                    owner = _owner_of(owners, key)
                    outside.append(f"{change.path} {key}" + (f" (owner: {owner})" if owner else ""))
    return touched, outside


def _by_axis(components: Sequence[Component], touched: Mapping[str, list[str]]) -> ArmAxes:
    axes: ArmAxes = {}
    for component in components:
        where = touched.get(component.name)
        if where:
            axes.setdefault(component.axis, []).append(f"{component.name}: {', '.join(where)}")
    return axes


def arm_axes(
    components: Sequence[Component],
    arm: Arm,
    parent: ParentText,
    fallback: Component | None = None,
) -> ArmAxes:
    """The axes ``arm`` changes, each with what it changes there, in ``components``' order. A
    file none of them holds is on ``fallback``'s axis (the whole surface, on ``code``)."""
    names = {c.name for c in components}
    known = tuple(components)
    if fallback is not None and fallback.name not in names:
        known = (*known, fallback)
    touched, _ = _touched(components, arm, parent, fallback)
    return _by_axis(known, touched)


def _axes_refusal(axes: ArmAxes, max_axes: int) -> str | None:
    if len(axes) <= max_axes:
        return None
    rule = "one axis per arm" if max_axes == 1 else f"at most {max_axes} axes per arm"
    return f"the arm changes {len(axes)} axes, {rule}: " + "; ".join(
        f"{axis} ({'; '.join(parts)})" for axis, parts in axes.items()
    )


def component_refusal(
    components: Sequence[Component], arm: Arm, parent: ParentText, max_axes: int | None = 1
) -> str | None:
    """Why ``arm`` is refused by the components the surface opens: a change no opened
    component holds (a file, or a key of a file split by key), or changes on more axes than
    ``max_axes`` (None: no limit). One axis per arm by default, so a win names its cause."""
    touched, outside = _touched(components, arm, parent, None)
    if outside:
        return f"outside the opened components: {', '.join(outside)}"
    if max_axes is None:
        return None
    return _axes_refusal(_by_axis(components, touched), max_axes)


def control_arm(parent: Arm, head: str) -> Arm:
    """The arm with no change that runs beside the others (``e3-control``, ``head`` being the
    epoch's `Climb.arm_head`). Only the engine makes one."""
    return Arm(
        id=f"{head}-control",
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
