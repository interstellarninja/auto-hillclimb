"""The factory the composition root calls for ``target: hermes``.

    target: hermes     target_options: {model: ..., max_agent_cost_usd: ..., sandbox: auto}

The hermes environment's interpreter and the export of its source are found under
``~/.cache/auto-hillclimb/`` unless the environment variables AUTO_HILLCLIMB_HERMES_PYTHON and
AUTO_HILLCLIMB_HERMES_EXPORT name them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.adapters.targets.hermes.adapter import HermesTarget
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["HERMES_EXPORT_ENV", "HERMES_PYTHON_ENV", "create", "hermes_paths"]

HERMES_PYTHON_ENV: Final = "AUTO_HILLCLIMB_HERMES_PYTHON"
HERMES_EXPORT_ENV: Final = "AUTO_HILLCLIMB_HERMES_EXPORT"


def hermes_paths(environ: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    """The hermes environment's interpreter and the export of hermes's source. Neither is in
    a declaration: where a program is installed is a fact about the machine, not the climb."""
    source = os.environ if environ is None else environ
    cache = Path.home() / ".cache" / "auto-hillclimb"
    python = source.get(HERMES_PYTHON_ENV) or str(cache / "hermes-env" / "bin" / "python")
    export = source.get(HERMES_EXPORT_ENV) or str(cache / "hermes-src")
    return Path(python).expanduser(), Path(export).expanduser()


def create(climb: Climb, meter: Meter) -> HermesTarget:
    options = climb.target_options
    refuse_unknown(options, ("model", "max_agent_cost_usd", "sandbox"), "target_options for hermes")
    model = options.get("model")
    if not isinstance(model, str) or not model:
        raise ClimbRefused("target_options.model names the model the hermes target runs on")
    sandbox = options.get("sandbox", "auto")
    if sandbox not in ("auto", "seatbelt", "none"):
        raise ClimbRefused("target_options.sandbox is auto, seatbelt or none")
    python, export = hermes_paths()
    if not python.is_file():
        raise ClimbRefused(
            f"no hermes environment at {python}: install it as the hermes target's notes say, "
            f"or set {HERMES_PYTHON_ENV}"
        )
    return HermesTarget(
        climb.surface,
        meter,
        model=model,
        python=python,
        source=export if export.is_dir() else None,
        sandbox=sandbox,  # type: ignore[arg-type]
        max_agent_cost_usd=number_option(
            options.get("max_agent_cost_usd"), "target_options.max_agent_cost_usd"
        ),
    )
