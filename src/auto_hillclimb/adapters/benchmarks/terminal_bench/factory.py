"""The factory the composition root calls for ``benchmark: terminal_bench``.

benchmark: terminal_bench
benchmark_options: {tasks: [<task>, ...], held_out: [...], commit: <40 hex>, root: <checkout>,
                    volumes: [{name: <volume>, target: /opt/...}], max_memory_mb: 4096,
                    spike_stage: false}

A relative ``root`` is read against the declaration's folder, like every path-like option.
With no ``tasks`` the declared subset is used (`DEFAULT_SEARCH` and `DEFAULT_HELD_OUT`).
``volumes`` are named Docker volumes mounted read-only in every task container: where a
target keeps what its agent needs inside one. With ``spike_stage: true`` the search tasks are
the engine's spike run too: an arm's first trial of each is run, and gated, before the rest.
"""

from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import (
    DEFAULT_COMMIT,
    DEFAULT_HELD_OUT,
    DEFAULT_SEARCH,
    cache_root,
)
from auto_hillclimb.adapters.common.docker import Volume
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, resolve_path
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["create"]


def _names(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ClimbRefused(f"benchmark_options.{what} must be a list of task names")
    return tuple(value)


def _volumes(value: object) -> tuple[Volume, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ClimbRefused("benchmark_options.volumes must be a list of {name, target}")
    volumes: list[Volume] = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "target"}:
            raise ClimbRefused("benchmark_options.volumes must be a list of {name, target}")
        try:
            volumes.append(Volume(str(item["name"]), str(item["target"])))
        except ValueError as exc:
            raise ClimbRefused(f"benchmark_options.volumes: {exc}") from exc
    return tuple(volumes)


def create(climb: Climb, meter: Meter) -> TerminalBenchBenchmark:
    options = climb.benchmark_options
    refuse_unknown(
        options,
        ("tasks", "held_out", "commit", "root", "volumes", "max_memory_mb", "spike_stage"),
        "benchmark_options",
        "terminal_bench",
    )
    commit = str(options.get("commit", DEFAULT_COMMIT))
    root = (
        Path(resolve_path(options["root"], Path.cwd())) if "root" in options else cache_root(commit)
    )
    if "tasks" in options:
        tasks = _names(options["tasks"], "tasks")
        held_out = _names(options.get("held_out", []), "held_out")
    else:
        tasks = (*DEFAULT_SEARCH, *DEFAULT_HELD_OUT)
        held_out = (
            _names(options["held_out"], "held_out") if "held_out" in options else DEFAULT_HELD_OUT
        )
    memory = number_option(options.get("max_memory_mb"), "benchmark_options.max_memory_mb")
    spike_stage = options.get("spike_stage", False)
    if not isinstance(spike_stage, bool):
        raise ClimbRefused("benchmark_options.spike_stage must be true or false")
    return TerminalBenchBenchmark(
        root,
        tasks,
        held_out=held_out,
        volumes=_volumes(options.get("volumes")),
        max_memory_mb=4096 if memory is None else int(memory),
        spike_stage=spike_stage,
    )
