"""The composition root: load a climb declaration and build the adapters it names.

Relative paths in a declaration (``surface.root``, and in any of the three option mappings a
key named ``path`` or ending in ``_path``) are read against the folder the declaration is in.

No adapter is named here. Each is found by the name the declaration gives it, in one of three
entry-point groups, and what the entry point names is a factory called with the climb and
the meter:

    auto_hillclimb.targets       target: <name>       target_options: {...}
    auto_hillclimb.benchmarks    benchmark: <name>    benchmark_options: {...}
    auto_hillclimb.proposers     proposer: <name>     proposer_options: {...}
    auto_hillclimb.failure_classifiers   failure_routing: {classifier: <name>,
                                                       classifier_options: {...}}

This package registers its own adapters the same way, in its ``pyproject.toml``; another
distribution installed beside it registers its own under the same groups. Each factory's
module says which options it reads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any, Final

import yaml

from auto_hillclimb.adapters.common.options import resolve_path
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Meter,
    Proposer,
    TargetAdapter,
)
from auto_hillclimb.core.types import Climb
from auto_hillclimb.services.metering import PriceTableMeter, Pricing

__all__ = [
    "BENCHMARK_GROUP",
    "CLASSIFIER_GROUP",
    "FAKE_MODEL",
    "PROPOSER_GROUP",
    "TARGET_GROUP",
    "Composition",
    "compose",
    "compose_benchmark",
    "load_climb",
    "registered",
]

TARGET_GROUP: Final = "auto_hillclimb.targets"
BENCHMARK_GROUP: Final = "auto_hillclimb.benchmarks"
PROPOSER_GROUP: Final = "auto_hillclimb.proposers"
CLASSIFIER_GROUP: Final = "auto_hillclimb.failure_classifiers"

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
    #: Carry-over model label to the target built with that model's options.
    carry_targets: dict[str, TargetAdapter] = field(default_factory=dict)


def load_climb(path: Path) -> Climb:
    raw: Any = yaml.safe_load(path.read_text("utf-8"))
    if not isinstance(raw, dict):
        raise ClimbRefused(f"{path} is not a climb declaration")
    folder = path.resolve().parent
    surface = raw.get("surface")
    if isinstance(surface, dict) and "root" in surface:
        surface["root"] = resolve_path(surface["root"], folder)
    for section in ("target_options", "benchmark_options", "proposer_options"):
        options = raw.get(section)
        if isinstance(options, dict):
            for key in options:
                if key == "path" or (isinstance(key, str) and key.endswith("_path")):
                    options[key] = resolve_path(options[key], folder)
    return Climb.model_validate(raw)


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
    """The climb's benchmark alone, for reading its cases (``capture``): no target, proposer
    or classifier is built."""
    make_benchmark = _factory(BENCHMARK_GROUP, "benchmark", climb.benchmark)
    benchmark: BenchmarkAdapter = make_benchmark(climb, PriceTableMeter(_FAKE_PRICING))
    return benchmark


def compose(climb: Climb) -> Composition:
    # Every name is looked up before anything is built, so a wrong one costs nothing.
    make_target = _factory(TARGET_GROUP, "target", climb.target)
    make_benchmark = _factory(BENCHMARK_GROUP, "benchmark", climb.benchmark)
    make_proposer = _factory(PROPOSER_GROUP, "proposer", climb.proposer)
    routing = climb.failure_routing
    make_classifier = (
        _factory(CLASSIFIER_GROUP, "failure classifier", routing.classifier)
        if routing is not None and routing.classifier
        else None
    )
    meter = PriceTableMeter(_FAKE_PRICING)
    benchmark: BenchmarkAdapter = make_benchmark(climb, meter)
    target: TargetAdapter = make_target(climb, meter)
    proposer: Proposer = make_proposer(climb, meter)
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
        carry_targets=carry_targets,
    )
