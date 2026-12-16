"""The factory the composition root calls for ``target: nib``.

    target: nib    target_options: {model: ..., base_url: http://host:port/v1,
                                    provider: localai, command: nib, max_agent_cost_usd: ...}

``provider`` is ``localai`` (default: any OpenAI-compatible server; its key in
``LOCALAI_API_KEY``, any 8+ character string if the server checks none) or a hosted one.
``base_url`` defaults to ``LOCALAI_BASE_URL``. A model on ``localai`` is priced at $0.

nib runs with ``--yolo``: the climb is refused unless each run can be held in, under the macOS
sandbox or inside a container (`NibTarget.refusal`).
"""

from __future__ import annotations

import os
from typing import Final

from auto_hillclimb.adapters.common.models import LOCALAI_URL_ENV
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, text_option
from auto_hillclimb.adapters.common.providers import PROVIDERS, check_model, provider_option
from auto_hillclimb.adapters.targets.nib.adapter import NibTarget
from auto_hillclimb.adapters.targets.nib.surface import SURFACE_FILES
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["create"]

_OPTIONS: Final = ("model", "base_url", "provider", "command", "max_agent_cost_usd")


def create(climb: Climb, meter: Meter) -> NibTarget:
    options = climb.target_options
    refuse_unknown(options, _OPTIONS, "target_options", "nib")
    stray = sorted(set(climb.surface.include) - set(SURFACE_FILES))
    if stray:
        raise ClimbRefused(
            f"the nib surface is {', '.join(SURFACE_FILES)}; not: {', '.join(stray)}"
        )
    model = text_option(options, "model", "target_options.model names the model nib runs on")
    provider = provider_option(options, allowed=PROVIDERS, default="localai")
    base_url = str(options.get("base_url") or os.environ.get(LOCALAI_URL_ENV, "")).rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ClimbRefused(
            f"nib needs target_options.base_url or {LOCALAI_URL_ENV}: the server's http(s) .../v1"
        )
    check_model(provider, model, meter)
    target = NibTarget(
        climb.surface,
        meter,
        model=model,
        base_url=base_url,
        provider=provider,
        command=str(options.get("command") or "nib"),
        max_agent_cost_usd=number_option(
            options.get("max_agent_cost_usd"), "target_options.max_agent_cost_usd"
        ),
    )
    if (why := target.refusal()) is not None:
        raise ClimbRefused(why)
    return target
