"""The model providers a process target may run its agent on, and the key each one needs.

PROVIDERS         every provider: the values a model-calling agent (owner, driver, simulated
                  user, a ``localai`` target) may take
HOSTED_PROVIDERS  the two hosted ones: what the process targets that run a hosted agent take
DEFAULT_PROVIDER  ``anthropic``: a declaration that names no provider runs as it always did
KEY_ENVS          the environment variable each provider's key is read from; only the chosen
                  provider's key is handed to the agent
MODEL_PREFIXES    what a provider's model ids start with; an empty tuple (``localai``: the model
                  names are whatever the server was set up with) takes any id
provider_option   the ``provider`` option, read and checked
check_model       a model id that is not the provider's, or that the meter cannot price, is
                  refused before the climb starts; a ``localai`` model is priced at $0 in the
                  meter first (a server you run yourself costs nothing per token)
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal, Protocol, cast, runtime_checkable

from auto_hillclimb.adapters.common.keys import KEY_ENV
from auto_hillclimb.adapters.common.options import choice_option
from auto_hillclimb.core.errors import ClimbRefused, UnpricedModel
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.records import UsageRole, UsageRow

__all__ = [
    "DEFAULT_PROVIDER",
    "HOSTED_PROVIDERS",
    "KEY_ENVS",
    "MODEL_PREFIXES",
    "PROVIDERS",
    "FreeModels",
    "Provider",
    "check_model",
    "provider_option",
]

Provider = Literal["anthropic", "openai", "localai"]
PROVIDERS: Final[tuple[Provider, ...]] = ("anthropic", "openai", "localai")
HOSTED_PROVIDERS: Final[tuple[Provider, ...]] = ("anthropic", "openai")
DEFAULT_PROVIDER: Final[Provider] = "anthropic"
KEY_ENVS: Final[Mapping[Provider, str]] = MappingProxyType(
    {"anthropic": KEY_ENV, "openai": "OPENAI_API_KEY", "localai": "LOCALAI_API_KEY"}
)
MODEL_PREFIXES: Final[Mapping[Provider, tuple[str, ...]]] = MappingProxyType(
    {"anthropic": ("claude-",), "openai": ("gpt-",), "localai": ()}
)


def provider_option(
    options: Mapping[str, object],
    allowed: tuple[Provider, ...] = HOSTED_PROVIDERS,
    default: Provider = DEFAULT_PROVIDER,
) -> Provider:
    """``target_options.provider``: one of ``allowed`` (the hosted providers unless a target
    says it also runs on a local server), ``default`` when absent."""
    return cast(
        Provider,
        choice_option(
            options,
            "provider",
            allowed,
            default,
            f"target_options.provider is {' or '.join(allowed)}",
        ),
    )


@runtime_checkable
class FreeModels(Protocol):
    """A meter that can be told a model costs nothing (`PriceTableMeter`)."""

    def declare_free(self, model: str, role: UsageRole = "agent") -> None: ...


def check_model(
    provider: Provider,
    model: str,
    meter: Meter | None = None,
    section: str = "target_options",
    *,
    role: UsageRole = "agent",
) -> None:
    """Refuse a model id that is not ``provider``'s (the agent would be refused by the
    provider on its first call, or run on a model nobody declared), and one ``meter`` has no
    price for: every cell would be charged its reservation and scored inconclusive.
    ``section``: the option mapping the model was declared in, for the message."""
    prefixes = MODEL_PREFIXES[provider]
    if prefixes and not model.startswith(prefixes):
        raise ClimbRefused(
            f"{section}.model {model!r} is not a model of {provider}: {provider} model ids "
            f"start with {', '.join(prefixes)}"
        )
    if meter is None:
        return
    if provider == "localai":
        if not isinstance(meter, FreeModels):
            raise ClimbRefused(
                f"{section}.model {model!r} is on localai: this meter cannot price a model at $0"
            )
        meter.declare_free(model, role)
    try:
        meter.cost([UsageRow(model=model, role=role)])
    except UnpricedModel as exc:
        raise ClimbRefused(
            f"{section}.model {model!r} has no price in the meter's table "
            "(services/metering.py): add its published price with the page and the date, or "
            "declare a priced model"
        ) from exc
