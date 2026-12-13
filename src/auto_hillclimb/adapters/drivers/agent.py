"""The model driver: a model takes auto steering's seat, from a declared persona and policy.
``--driver agent:<driver.yaml>``.

    name: careful-driver                     # a name, for the record
    persona: "A maintainer who spends little and asks before anything public."
    policy: |                                # the rules it steers by, in plain words
      Start one climb from the prompt template. Ask the release hold for its winner.
      Stop when the goal is met or nothing is left to try.
    provider: anthropic                      # or openai or localai; anthropic by default
    model: claude-...                        # required; a model the meter can price
    max_tokens: 800                          # the most one answer may write

At each step it is shown the persona, the policy and the view (`DriverView`: the goal, the
budget left, the templates, the steps, climbs and holds so far, never a held-out score) and
answers one step as one JSON object (`DriverStep`). Auto steering judges every step: a step it
refuses is recorded as refused and the next one is asked. A hold is a question to a person:
the driver can ask one, never answer one, and no declaration can give it a hold to answer.

Each call's tokens come back as a usage row with role ``driver``; `engine.runner.drive_call`
reserves the call against the goal's budget before it starts, prices it and settles it. A
reply that is not one step raises, so the call is charged what was reserved and the goal ends
``failed``. A recorded step is never asked for again, so a resumed goal makes no call for it.

What it is told is in Markdown templates in ``prompts/`` (`adapters.common.prompts`).

The provider key is read from this process's environment: checked when the driver is made (no
key: refused before any call), read again at the first call, and never written anywhere.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import yaml
from pydantic import Field, ValidationError

from auto_hillclimb.adapters.common.models import (
    AnthropicClient,
    ModelClient,
    OpenAIClient,
    json_object,
    model_key,
)
from auto_hillclimb.adapters.common.prompts import Prompts
from auto_hillclimb.adapters.common.providers import Provider, check_model
from auto_hillclimb.core.auto import OVERRIDES, AutoGoal, DriverStep, DriverTurn, DriverView
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Frozen

__all__ = ["PROMPTS", "AgentDriver", "DriverPolicy", "create", "load_policy"]

_WHO: Final = "the model driver"


class DriverPolicy(Frozen):
    """``driver.yaml``."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    persona: str = Field(min_length=1)
    policy: str = Field(min_length=1)
    provider: Provider = "anthropic"
    model: str = Field(min_length=1)
    max_tokens: int = Field(default=800, ge=1)


#: The model driver's prompts (``prompts/``; what each holds and its blanks:
#: ``prompts/README.md``).
PROMPTS: Final = Prompts(__file__)


def _system(policy: DriverPolicy) -> str:
    return PROMPTS.render(
        "system.md",
        persona=policy.persona,
        policy=policy.policy,
        overrides=", ".join(sorted(OVERRIDES)),
    )


def _shown(view: DriverView) -> str:
    return PROMPTS.render("turn.md", view=view.model_dump_json(indent=1))


class AgentDriver:
    """A `core.ports.Driver` that calls a model for each step."""

    def __init__(self, policy: DriverPolicy, client: ModelClient) -> None:
        self._policy = policy
        self._client = client
        self._system = _system(policy)

    @property
    def policy(self) -> DriverPolicy:
        return self._policy

    async def step(self, view: DriverView) -> DriverTurn:
        text, usage = await self._client.complete(
            model=self._policy.model,
            system=self._system,
            messages=[{"role": "user", "content": _shown(view)}],
            max_tokens=self._policy.max_tokens,
        )
        try:
            step = DriverStep.model_validate(json_object(text))
        except (ValueError, ValidationError) as exc:
            raise ValueError(f"the model's reply is not one step: {exc}") from exc
        return DriverTurn(step=step, usage=(usage,))


def load_policy(path: Path) -> DriverPolicy:
    try:
        raw = yaml.safe_load(path.read_text("utf-8"))
        return DriverPolicy.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ClimbRefused(f"the model driver's policy {path} cannot be read: {exc}") from exc


def create(
    goal: AutoGoal, meter: Meter, argument: str, client: ModelClient | None = None
) -> AgentDriver:
    """``--driver agent:<driver.yaml>``. ``client`` stands in for the provider's (a test's
    fake model); without it, the provider's key must be in the environment."""
    del goal
    policy = load_policy(Path(argument))
    check_model(policy.provider, policy.model, meter, section=Path(argument).name, role="driver")
    if client is None:
        try:
            model_key(policy.provider, None, _WHO)
        except RuntimeError as exc:
            raise ClimbRefused(str(exc)) from exc
        client = (
            AnthropicClient(role="driver", who=_WHO)
            if policy.provider == "anthropic"
            else OpenAIClient(role="driver", who=_WHO, provider=policy.provider)
        )
    return AgentDriver(policy, client)
