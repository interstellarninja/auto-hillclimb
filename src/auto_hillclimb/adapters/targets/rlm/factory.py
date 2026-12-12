"""``target: rlm``: the options a declaration gives the RLM target, read and checked.

target_options:
  model: claude-sonnet-5-5      the root model (required)
  sub_model: claude-haiku-5-5   the model ``llm_query`` calls (default: model)
  provider: anthropic           anthropic or openai; both models must be its
  sandbox: auto                 auto, seatbelt or none: the REPL's macOS sandbox
"""

from __future__ import annotations

from auto_hillclimb.adapters.common.options import refuse_unknown, text_option
from auto_hillclimb.adapters.common.process import sandbox_option
from auto_hillclimb.adapters.common.providers import check_model, provider_option
from auto_hillclimb.adapters.targets.rlm.adapter import RlmTarget
from auto_hillclimb.adapters.targets.rlm.surface import SURFACE_FILES
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = ["create"]

_OPTIONS = ("model", "sub_model", "provider", "sandbox")


def create(climb: Climb, meter: Meter) -> RlmTarget:
    options = climb.target_options
    refuse_unknown(options, _OPTIONS, "target_options", "rlm")
    stray = sorted(set(climb.surface.include) - set(SURFACE_FILES))
    if stray:
        raise ClimbRefused(
            f"the rlm surface is {', '.join(SURFACE_FILES)}; not: {', '.join(stray)}"
        )
    model = text_option(options, "model", "target_options.model names the rlm's root model")
    sub_model = options.get("sub_model", model)
    if not isinstance(sub_model, str) or not sub_model:
        raise ClimbRefused("target_options.sub_model names the model llm_query calls")
    provider = provider_option(options)
    for name in dict.fromkeys((model, sub_model)):
        check_model(provider, name, meter)
    return RlmTarget(
        climb.surface,
        meter,
        model=model,
        sub_model=sub_model,
        provider=provider,
        sandbox=sandbox_option(options),
    )
