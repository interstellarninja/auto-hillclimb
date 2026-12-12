"""The factory the composition root calls for ``benchmark: lab``.

benchmark: lab     benchmark_options: {tasks: [<area>/<task>, ...], held_out: [...],
                                       tag: v1.4.0, root: <checkout>, judge_model: ...,
                                       judge_effort: low, readable_copies: false}

A relative ``root`` is read against the declaration's folder, like every path-like option.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.benchmarks.lab.adapter import LabBenchmark
from auto_hillclimb.adapters.benchmarks.lab.anthropic_judge import AnthropicJudgeModel
from auto_hillclimb.adapters.benchmarks.lab.fetch import DEFAULT_TAG, cache_root
from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeConfig, LabJudge
from auto_hillclimb.adapters.common.options import refuse_unknown, resolve_path
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["DEFAULT_JUDGE_MODEL", "create"]

DEFAULT_JUDGE_MODEL: Final = "claude-sonnet-5-5"


def _names(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ClimbRefused(f"benchmark_options.{what} must be a list of task names")
    return tuple(value)


def create(climb: Climb, meter: Meter) -> LabBenchmark:
    options = climb.benchmark_options
    refuse_unknown(
        options,
        ("tasks", "held_out", "tag", "root", "judge_model", "judge_effort", "readable_copies"),
        "benchmark_options",
        "lab",
    )
    tag = str(options.get("tag", DEFAULT_TAG))
    root = Path(resolve_path(options["root"], Path.cwd())) if "root" in options else cache_root(tag)
    effort = options.get("judge_effort", "low")
    copies = options.get("readable_copies", False)
    if not isinstance(copies, bool):
        raise ClimbRefused("benchmark_options.readable_copies must be true or false")
    config = JudgeConfig(
        judge_model=str(options.get("judge_model", DEFAULT_JUDGE_MODEL)),
        effort=None if effort is None else str(effort),
    )
    return LabBenchmark(
        root,
        _names(options.get("tasks"), "tasks"),
        LabJudge(AnthropicJudgeModel(), config, meter),
        held_out=_names(options.get("held_out", []), "held_out"),
        readable_copies=copies,
    )
