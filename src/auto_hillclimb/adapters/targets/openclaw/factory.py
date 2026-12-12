"""The factory the composition root calls for ``target: openclaw``.

    target: openclaw     target_options: {model: ..., provider: anthropic,
                                        max_agent_cost_usd: ..., sandbox: auto}

The Node program openclaw runs under and openclaw's launcher (``openclaw.mjs`` in its installed
package) are found under ``~/.cache/auto-hillclimb/`` unless the environment variables
AUTO_HILLCLIMB_OPENCLAW_NODE and AUTO_HILLCLIMB_OPENCLAW_ENTRY name them. Where a program is
installed is a fact about the machine, never written in a declaration.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.options import (
    number_option,
    refuse_unknown,
    text_option,
    tool_path,
)
from auto_hillclimb.adapters.common.process import sandbox_option
from auto_hillclimb.adapters.common.providers import check_model, provider_option
from auto_hillclimb.adapters.targets.openclaw.adapter import OpenclawTarget
from auto_hillclimb.adapters.targets.openclaw.surface import SURFACE_FILES
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["OPENCLAW_ENTRY_ENV", "OPENCLAW_NODE_ENV", "create", "openclaw_paths"]

OPENCLAW_NODE_ENV: Final = "AUTO_HILLCLIMB_OPENCLAW_NODE"
OPENCLAW_ENTRY_ENV: Final = "AUTO_HILLCLIMB_OPENCLAW_ENTRY"


def openclaw_paths(environ: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    """The Node program and openclaw's launcher."""
    return (
        tool_path(environ, OPENCLAW_NODE_ENV, ("openclaw-node", "bin", "node")),
        tool_path(
            environ, OPENCLAW_ENTRY_ENV, ("openclaw", "node_modules", "openclaw", "openclaw.mjs")
        ),
    )


def create(climb: Climb, meter: Meter) -> OpenclawTarget:
    options = climb.target_options
    refuse_unknown(
        options,
        ("model", "provider", "max_agent_cost_usd", "sandbox"),
        "target_options",
        "openclaw",
    )
    stray = sorted(pattern for pattern in climb.surface.include if pattern not in SURFACE_FILES)
    if stray:
        raise ClimbRefused(
            f"the openclaw surface is {', '.join(SURFACE_FILES)}; not: {', '.join(stray)}"
        )
    model = text_option(
        options, "model", "target_options.model names the model the openclaw target runs on"
    )
    provider = provider_option(options)
    check_model(provider, model, meter)
    sandbox = sandbox_option(options)
    node, entry = openclaw_paths()
    if not node.is_file():
        raise ClimbRefused(
            f"no Node program at {node}: install it as the openclaw target's notes say, "
            f"or set {OPENCLAW_NODE_ENV}"
        )
    if not entry.is_file():
        raise ClimbRefused(
            f"no openclaw launcher at {entry}: install openclaw as the openclaw target's notes "
            f"say, or set {OPENCLAW_ENTRY_ENV}"
        )
    return OpenclawTarget(
        climb.surface,
        meter,
        model=model,
        provider=provider,
        node=node,
        entry=entry,
        sandbox=sandbox,
        max_agent_cost_usd=number_option(
            options.get("max_agent_cost_usd"), "target_options.max_agent_cost_usd"
        ),
        run_mode=climb.mode,
    )
