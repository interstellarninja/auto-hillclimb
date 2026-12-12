"""The factory the composition root calls for ``target: pi``.

    target: pi     target_options: {model: ..., provider: anthropic,
                                        max_agent_cost_usd: ..., sandbox: auto}

pi runs on this machine only in this build: a case a benchmark staged in a container is
refused. Where pi and the Node interpreter it runs on are installed is a fact about the
machine, never written in a declaration: under ``~/.cache/auto-hillclimb/`` unless
AUTO_HILLCLIMB_PI_EXPORT (an export of pi's source with its dependencies installed) and
AUTO_HILLCLIMB_PI_NODE (a Node 22.19 or later) name other places.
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
from auto_hillclimb.adapters.targets.pi.adapter import PiTarget
from auto_hillclimb.adapters.targets.pi.surface import SURFACE_FILES
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["PI_EXPORT_ENV", "PI_NODE_ENV", "create", "pi_command", "pi_paths"]

PI_NODE_ENV: Final = "AUTO_HILLCLIMB_PI_NODE"
PI_EXPORT_ENV: Final = "AUTO_HILLCLIMB_PI_EXPORT"
#: pi's command-line script in a built export, and the same script run from its TypeScript
#: source (Node strips the types; pi's own resolver maps its workspace packages to source).
BUNDLE: Final = "packages/coding-agent/dist/bundle/cli.js"
SOURCE_CLI: Final = "packages/coding-agent/src/cli.ts"
SOURCE_RESOLVER: Final = "packages/coding-agent/src/experimental/source-resolver.ts"


def pi_paths(environ: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    """The Node interpreter and the export of pi's source."""
    return (
        tool_path(environ, PI_NODE_ENV, ("pi-node", "bin", "node")),
        tool_path(environ, PI_EXPORT_ENV, ("pi-src",)),
    )


def pi_command(node: Path, export: Path) -> list[str]:
    """What starts pi from ``export``: its built bundle when there is one, else its source."""
    if (export / BUNDLE).is_file():
        return [str(node), str(export / BUNDLE)]
    return [
        str(node),
        "--disable-warning=ExperimentalWarning",
        "--import",
        str(export / SOURCE_RESOLVER),
        str(export / SOURCE_CLI),
    ]


def create(climb: Climb, meter: Meter) -> PiTarget:
    options = climb.target_options
    refuse_unknown(
        options,
        ("model", "provider", "max_agent_cost_usd", "sandbox"),
        "target_options",
        "pi",
    )
    stray = sorted(set(climb.surface.include) - set(SURFACE_FILES))
    if stray:
        raise ClimbRefused(f"the pi surface is {', '.join(SURFACE_FILES)}; not: {', '.join(stray)}")
    model = text_option(
        options, "model", "target_options.model names the model the pi target runs on"
    )
    provider = provider_option(options)
    check_model(provider, model, meter)
    sandbox = sandbox_option(options)
    node, export = pi_paths()
    if not node.is_file():
        raise ClimbRefused(
            f"no Node interpreter at {node}: install one as the pi target's notes say, "
            f"or set {PI_NODE_ENV}"
        )
    if not (export / BUNDLE).is_file() and not (export / SOURCE_CLI).is_file():
        raise ClimbRefused(
            f"no export of pi's source at {export}: make one as the pi target's notes say, "
            f"or set {PI_EXPORT_ENV}"
        )
    return PiTarget(
        climb.surface,
        meter,
        model=model,
        provider=provider,
        command=pi_command(node, export),
        readable=(export,),
        sandbox=sandbox,
        max_agent_cost_usd=number_option(
            options.get("max_agent_cost_usd"), "target_options.max_agent_cost_usd"
        ),
        run_mode=climb.mode,
    )
