"""The model providers a process target may run its agent on, and the key each one needs.

PROVIDERS         the values a target's ``provider`` option may take
DEFAULT_PROVIDER  ``anthropic``: a declaration that names no provider runs as it always did
KEY_ENVS          the environment variable each provider's key is read from; only the chosen
                  provider's key is handed to the agent
MODEL_PREFIXES    what a provider's model ids start with
provider_option   the ``provider`` option, read and checked
check_model       a model id that is not the provider's, or that the meter cannot price, is
                  refused before the climb starts
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal, cast

from auto_hillclimb.adapters.common.keys import KEY_ENV
from auto_hillclimb.adapters.common.options import choice_option
from auto_hillclimb.core.errors import ClimbRefused, UnpricedModel
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "DEFAULT_PROVIDER",
    "KEY_ENVS",
    "MODEL_PREFIXES",
    "PROVIDERS",
    "Provider",
    "check_model",
    "provider_option",
]

Provider = Literal["anthropic", "openai"]
PROVIDERS: Final[tuple[Provider, ...]] = ("anthropic", "openai")
DEFAULT_PROVIDER: Final[Provider] = "anthropic"
KEY_ENVS: Final[Mapping[Provider, str]] = MappingProxyType(
    {"anthropic": KEY_ENV, "openai": "OPENAI_API_KEY"}
)
MODEL_PREFIXES: Final[Mapping[Provider, tuple[str, ...]]] = MappingProxyType(
    {"anthropic": ("claude-",), "openai": ("gpt-",)}
)


def provider_option(options: Mapping[str, object]) -> Provider:
    """``target_options.provider``: one of `PROVIDERS`, `DEFAULT_PROVIDER` when absent."""
    return cast(
        Provider,
        choice_option(
            options,
            "provider",
            PROVIDERS,
            DEFAULT_PROVIDER,
            f"target_options.provider is {' or '.join(PROVIDERS)}",
        ),
    )


def check_model(
    provider: Provider, model: str, meter: Meter | None = None, section: str = "target_options"
) -> None:
    """Refuse a model id that is not ``provider``'s (the agent would be refused by the
    provider on its first call, or run on a model nobody declared), and one ``meter`` has no
    price for: every cell would be charged its reservation and scored inconclusive.
    ``section``: the option mapping the model was declared in, for the message."""
    prefixes = MODEL_PREFIXES[provider]
    if not model.startswith(prefixes):
        raise ClimbRefused(
            f"{section}.model {model!r} is not a model of {provider}: {provider} model ids "
            f"start with {', '.join(prefixes)}"
        )
    if meter is None:
        return
    try:
        meter.cost([UsageRow(model=model)])
    except UnpricedModel as exc:
        raise ClimbRefused(
            f"{section}.model {model!r} has no price in the meter's table "
            "(services/metering.py): add its published price with the page and the date, or "
            "declare a priced model"
        ) from exc
