"""The composition root: load a climb declaration and build the adapters it names.

Relative paths in a declaration are read against the folder the declaration is in, by one
resolver (`resolve_declaration`) for a climb, a goal and an arms race: a surface's ``root``,
and in every option mapping (``CLIMB_OPTIONS``) a key named ``path`` or ``root`` or ending in
``_path``, or a list under a key ending in ``_paths``.

A red climb's target is built on the climb's ``harness``, the surface it attacks; the steering runs
it through the red route's wrapper. A climb's ``floor`` names a second benchmark, built here.

No adapter is named here. Each is found by the name the declaration gives it, in one of seven
entry-point groups, and what the entry point names is a factory called with the climb and
the meter:

    auto_hillclimb.targets       target: <name>       target_options: {...}
    auto_hillclimb.benchmarks    benchmark: <name>    benchmark_options: {...}
    auto_hillclimb.proposers     proposer: <name>     proposer_options: {...}
    auto_hillclimb.failure_classifiers   failure_routing: {classifier: <name>,
                                                       classifier_options: {...}}
    auto_hillclimb.owners        --owner <name>:<argument>   (interactive steering's owner)
    auto_hillclimb.drivers       --driver <name>:<argument>  (auto steering's driver)
    auto_hillclimb.users         user: <name>         user_options: {...}
                                 (mode interactive only: the simulated user)

This package registers its own adapters the same way, in its ``pyproject.toml``; another
distribution installed beside it registers its own under the same groups. Each factory's
module says which options it reads.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any, Final, TypedDict

import yaml

from auto_hillclimb.adapters.common.options import resolve_path
from auto_hillclimb.core.auto import AutoGoal
from auto_hillclimb.core.climb import stored_climb
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    Driver,
    FailureClassifier,
    Meter,
    OwnerSimulator,
    Proposer,
    TargetAdapter,
    UserSource,
)
from auto_hillclimb.core.types import Climb
from auto_hillclimb.services.floor import FloorBenchmark
from auto_hillclimb.services.metering import PriceTableMeter, Pricing

__all__ = [
    "BENCHMARK_GROUP",
    "CLASSIFIER_GROUP",
    "CLIMB_OPTIONS",
    "CLIMB_ROOTS",
    "DRIVER_GROUP",
    "FAKE_MODEL",
    "OWNER_GROUP",
    "PROPOSER_GROUP",
    "TARGET_GROUP",
    "USER_GROUP",
    "Adapters",
    "Composition",
    "compose",
    "compose_benchmark",
    "compose_driver",
    "compose_owner",
    "load_climb",
    "load_goal",
    "load_to_run",
    "read_declaration",
    "registered",
    "resolve_declaration",
    "resolve_options",
]

TARGET_GROUP: Final = "auto_hillclimb.targets"
BENCHMARK_GROUP: Final = "auto_hillclimb.benchmarks"
PROPOSER_GROUP: Final = "auto_hillclimb.proposers"
CLASSIFIER_GROUP: Final = "auto_hillclimb.failure_classifiers"
OWNER_GROUP: Final = "auto_hillclimb.owners"
DRIVER_GROUP: Final = "auto_hillclimb.drivers"
USER_GROUP: Final = "auto_hillclimb.users"

#: The model the fake adapters report their tokens under.
FAKE_MODEL: Final = "fake-model"
#: Play money: the fake adapters report tokens, and this is what a token costs.
_FAKE_PRICING = {FAKE_MODEL: Pricing(1.0, 2.0, 0.0, 0.0)}


@dataclass(frozen=True)
class Composition:
    target: TargetAdapter
    benchmark: BenchmarkAdapter
    proposer: Proposer
    meter: Meter
    classifier: FailureClassifier | None = None
    #: The benchmark `Climb.floor` names, when the climb declares one.
    floor: BenchmarkAdapter | None = None
    #: Carry-over model label to the target built with that model's options.
    carry_targets: dict[str, TargetAdapter] = field(default_factory=dict)
    #: The simulated user `Climb.user` names, for a climb in mode interactive.
    users: UserSource | None = None

    def adapters(self) -> Adapters:
        """Every built adapter, as the keyword arguments the steering's run function takes."""
        return Adapters(
            target=self.target,
            benchmark=self.benchmark,
            proposer=self.proposer,
            meter=self.meter,
            classifier=self.classifier,
            carry_targets=self.carry_targets,
            floor=self.floor,
            users=self.users,
        )


class Adapters(TypedDict):
    """`Composition.adapters`: the keyword arguments `run_workflow`, `drive` and `simulate`
    take for the built adapters."""

    target: TargetAdapter
    benchmark: BenchmarkAdapter
    proposer: Proposer
    meter: Meter
    classifier: FailureClassifier | None
    carry_targets: dict[str, TargetAdapter]
    floor: BenchmarkAdapter | None
    users: UserSource | None


#: Where a climb declaration holds a surface whose ``root`` is a path, and where it holds
#: option mappings whose path-like keys are paths (``*``: every key of a mapping).
CLIMB_ROOTS: Final = ("surface", "harness")
CLIMB_OPTIONS: Final = (
    "target_options",
    "benchmark_options",
    "proposer_options",
    "floor.benchmark_options",
    "failure_routing.classifier_options",
    "carry_over.models.*.target_options",
)


def read_declaration(path: Path, what: str) -> tuple[dict[str, Any], Path]:
    """A YAML declaration as a mapping, and the folder its relative paths are read against.
    ``what`` names it in the refusal (``a climb``, ``an arms race``)."""
    raw: Any = yaml.safe_load(path.read_text("utf-8"))
    if not isinstance(raw, dict):
        raise ClimbRefused(f"{path} is not {what} declaration")
    return raw, path.resolve().parent


def _found(raw: Any, dotted: str) -> list[tuple[dict[str, Any], str]]:
    """Each (mapping, key) the dotted key names in ``raw``; ``*`` stands for every key."""
    head, _, rest = dotted.partition(".")
    if not isinstance(raw, dict):
        return []
    keys = [k for k in raw if isinstance(k, str)] if head == "*" else [head]
    if not rest:
        return [(raw, k) for k in keys if k in raw]
    return [hit for k in keys for hit in _found(raw.get(k), rest)]


def resolve_declaration(
    raw: dict[str, Any],
    folder: Path,
    *,
    roots: Sequence[str] = (),
    paths: Sequence[str] = (),
    options: Sequence[str] = (),
) -> None:
    """Read a declaration's relative paths against ``folder``, in place: each surface's
    ``root`` under ``roots``, each value under ``paths``, and the path-like keys of each
    option mapping under ``options`` (`resolve_options`)."""
    for mapping, key in [hit for dotted in roots for hit in _found(raw, dotted)]:
        surface = mapping[key]
        if isinstance(surface, dict) and "root" in surface:
            surface["root"] = resolve_path(surface["root"], folder)
    for mapping, key in [hit for dotted in paths for hit in _found(raw, dotted)]:
        mapping[key] = resolve_path(mapping[key], folder)
    resolve_options(
        [mapping[key] for dotted in options for mapping, key in _found(raw, dotted)], folder
    )


def load_climb(path: Path) -> Climb:
    raw, folder = read_declaration(path, "a climb")
    resolve_declaration(raw, folder, roots=CLIMB_ROOTS, options=CLIMB_OPTIONS)
    return Climb.model_validate(raw)


def load_to_run(given: Path, runs_dir: Path | None) -> tuple[Climb, Path]:
    """The climb to run and its runs folder: from a declaration (YAML), under ``runs_dir``
    (default ``runs``); or from a run directory's own ``climb.json`` to resume, under the run
    directory's parent. A run directory is refused when it has no ``climb.json``, when its
    folder is not named for its climb, and when ``runs_dir`` names another folder."""
    if not given.is_dir():
        return load_climb(given), runs_dir or Path("runs")
    if not (given / "climb.json").exists():
        raise ClimbRefused(f"{given} is not a run directory: it has no climb.json")
    climb = stored_climb((given / "climb.json").read_text("utf-8"))
    if given.resolve().name != climb.id:
        raise ClimbRefused(
            f"{given} holds climb {climb.id}; a run directory is <runs-dir>/<climb id>"
        )
    if runs_dir is not None and runs_dir.resolve() != given.resolve().parent:
        raise ClimbRefused(f"{given} is not under --runs-dir {runs_dir}; leave --runs-dir out")
    return climb, given.parent


def resolve_options(mappings: list[Any], folder: Path) -> None:
    """Read the paths in option mappings against ``folder``, in place: a key named ``path``
    or ``root`` or ending in ``_path``, and each item of a list under a key ending in
    ``_paths``."""
    for options in mappings:
        if not isinstance(options, dict):
            continue
        for key, value in options.items():
            if not isinstance(key, str):
                continue
            if key in ("path", "root") or key.endswith("_path"):
                options[key] = resolve_path(value, folder)
            elif key.endswith("_paths") and isinstance(value, list):
                options[key] = [resolve_path(v, folder) for v in value]


def load_goal(path: Path) -> tuple[AutoGoal, dict[str, Climb]]:
    """An auto steering goal and the climb templates it names, each read against the goal
    file's folder."""
    raw, folder = read_declaration(path, "a goal")
    goal = AutoGoal.model_validate(raw)
    resolve_declaration(raw, folder, paths=("templates.*",))
    templates = {name: load_climb(Path(given)) for name, given in sorted(raw["templates"].items())}
    return goal, templates


def registered(group: str) -> dict[str, EntryPoint]:
    """The adapters registered under ``group``, by name. Two distributions that register one
    name are refused: which of them would run is not something to leave to install order."""
    found: dict[str, EntryPoint] = {}
    for entry in entry_points(group=group):
        other = found.get(entry.name)
        if other is not None and other.value != entry.value:
            raise ClimbRefused(
                f"{group} has two adapters named {entry.name!r}: {other.value} and {entry.value}"
            )
        found[entry.name] = entry
    return found


def _factory(group: str, what: str, name: str) -> Any:
    entries = registered(group)
    if name not in entries:
        known = ", ".join(sorted(entries)) or "none"
        raise ClimbRefused(f"unknown {what} {name!r}; registered: {known}")
    try:
        factory = entries[name].load()
    except Exception as exc:
        raise ClimbRefused(
            f"the {what} {name!r} ({entries[name].value}) could not be loaded: {exc}"
        ) from exc
    if not callable(factory):
        raise ClimbRefused(f"the {what} {name!r} ({entries[name].value}) is not a factory")
    return factory


def compose_benchmark(climb: Climb) -> BenchmarkAdapter:
    """The climb's benchmark alone, with its floor's cases beside its own, for reading its
    cases (``capture``): no target, proposer or classifier is built."""
    make_benchmark = _factory(BENCHMARK_GROUP, "benchmark", climb.benchmark)
    meter = PriceTableMeter(_FAKE_PRICING)
    benchmark: BenchmarkAdapter = make_benchmark(climb, meter)
    floor = _floor(climb, meter)
    return benchmark if floor is None else FloorBenchmark(benchmark, floor, climb)


def _floor(climb: Climb, meter: Meter) -> BenchmarkAdapter | None:
    if climb.floor is None:
        return None
    make_floor = _factory(BENCHMARK_GROUP, "floor benchmark", climb.floor.benchmark)
    floor: BenchmarkAdapter = make_floor(
        climb.model_copy(
            update={
                "benchmark": climb.floor.benchmark,
                "benchmark_options": climb.floor.benchmark_options,
            }
        ),
        meter,
    )
    return floor


def compose_owner(spec: str, climb: Climb, meter: Meter) -> OwnerSimulator:
    """The simulated owner ``--owner <name>:<argument>`` names, from the
    ``auto_hillclimb.owners`` group."""
    name, _, argument = spec.partition(":")
    make_owner = _factory(OWNER_GROUP, "owner simulator", name)
    owner: OwnerSimulator = make_owner(climb, meter, argument)
    return owner


def compose_driver(spec: str, goal: AutoGoal, meter: Meter) -> Driver:
    """The driver ``--driver <name>:<argument>`` names, from the ``auto_hillclimb.drivers``
    group."""
    name, _, argument = spec.partition(":")
    make_driver = _factory(DRIVER_GROUP, "driver", name)
    driver: Driver = make_driver(goal, meter, argument)
    return driver


def compose(climb: Climb, *, proposer: Proposer | None = None) -> Composition:
    """``proposer``: use this one instead of the declared name (a ``try`` climb, whose only
    arm is the owner's)."""
    # Every name is looked up before anything is built, so a wrong one costs nothing.
    make_target = _factory(TARGET_GROUP, "target", climb.target)
    make_benchmark = _factory(BENCHMARK_GROUP, "benchmark", climb.benchmark)
    make_proposer = (
        None if proposer is not None else _factory(PROPOSER_GROUP, "proposer", climb.proposer)
    )
    routing = climb.failure_routing
    make_classifier = (
        _factory(CLASSIFIER_GROUP, "failure classifier", routing.classifier)
        if routing is not None and routing.classifier
        else None
    )
    make_users = (
        _factory(USER_GROUP, "simulated user", climb.user) if climb.mode == "interactive" else None
    )
    meter = PriceTableMeter(_FAKE_PRICING)
    benchmark: BenchmarkAdapter = make_benchmark(climb, meter)
    floor = _floor(climb, meter)
    users: UserSource | None = None if make_users is None else make_users(climb, meter)
    # A red climb's target runs the harness it attacks, not its surface (the attack set).
    harness = climb.model_copy(update={"surface": climb.harness}) if climb.harness else climb
    target: TargetAdapter = make_target(harness, meter)
    if make_proposer is not None:
        proposer = make_proposer(climb, meter)
    assert proposer is not None
    classifier: FailureClassifier | None = (
        None if make_classifier is None else make_classifier(climb, meter)
    )
    carry_targets: dict[str, TargetAdapter] = {}
    if climb.carry_over is not None:
        for label, model in climb.carry_over.models.items():
            options = {**climb.target_options, **model.target_options}
            carry_targets[label] = make_target(
                climb.model_copy(update={"target_options": options}), meter
            )
    return Composition(
        target=target,
        benchmark=benchmark,
        proposer=proposer,
        meter=meter,
        classifier=classifier,
        floor=floor,
        carry_targets=carry_targets,
        users=users,
    )
