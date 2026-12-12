"""The factory the composition root calls for ``benchmark: env_spec``.

benchmark: env_spec
benchmark_options: {environment: <installed name>, config: {...}, limit: 100,
                    held_out_share: 0.25, seed: 0, solved_at: 1.0}

``config`` is the taskset's own config, as its config class reads it. ``limit`` keeps the
first tasks only, and is required for a taskset without end. The spec's library is the
optional extra of the same name as its distribution; it is imported here, not before.
"""

from __future__ import annotations

from typing import Any

from auto_hillclimb.adapters.benchmarks.env_spec.adapter import EnvSpecBenchmark
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["OPTIONS", "create"]

OPTIONS = ("environment", "config", "limit", "held_out_share", "seed", "solved_at")


def _whole(value: object, what: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ClimbRefused(f"benchmark_options.{what} must be a whole number")
    return value


def create(climb: Climb, meter: Meter) -> EnvSpecBenchmark:
    options = climb.benchmark_options
    refuse_unknown(options, OPTIONS, "benchmark_options", "env_spec")
    environment = options.get("environment")
    if not isinstance(environment, str) or not environment:
        raise ClimbRefused("benchmark_options.environment names the installed environment")
    config: Any = options.get("config", {})
    if not isinstance(config, dict):
        raise ClimbRefused("benchmark_options.config is a mapping")
    share = number_option(options.get("held_out_share"), "benchmark_options.held_out_share")
    solved_at = number_option(options.get("solved_at"), "benchmark_options.solved_at")
    return EnvSpecBenchmark(
        environment,
        config=config,
        limit=_whole(options.get("limit"), "limit"),
        held_out_share=0.25 if share is None else share,
        seed=_whole(options.get("seed"), "seed") or 0,
        solved_at=1.0 if solved_at is None else solved_at,
    )
