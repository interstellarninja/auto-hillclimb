"""The model owner: a model sits in the person's seat of an interactive climb, from a declared
persona and policy. ``--owner agent:<owner.yaml>``.

    name: careful-owner                      # recorded as by: simulated:<name>
    persona: "Reads every diff; refuses what does not cite."
    goal: {terminal: reported, winner: any}  # the one end state it works toward
    rules:                                   # its policy: the first rule matching an ask is
                                             # the answer it must give
      - {kind: review_arms, subject: "e*-a2", answer: refuse, reason: "too broad"}
      - {kind: review_arms, answer: approve}
    provider: anthropic                      # or openai or localai; anthropic by default
    model: claude-...                        # required; a model the meter can price
    max_tokens: 800                          # the most one turn may write
    estimate_usd: 0.02                       # a turn's reservation until one is measured

At a pause that shows asks, it is shown its persona, its rules and the view (`OwnerView`: the
climb's progress, the asks it may answer with their summaries, the diffs; never a score) and
answers as one JSON object: an answer per ask, naming the rule it follows and a reason for a
refusal, and any messages. Interactive steering audits every answer against the rules (an
answer that breaks one is recorded as invalid, never a decision), meters each turn against the
climb's cap at the choke point, and records it, so a resumed climb shown the same view makes no
call for it. A pause with no asks, the start and the end make no call.

It is never shown an ask only a person may answer (the release, anything public), and no key
of the policy delegates one to it: an answer to one, or to an ask it was not shown, is
recorded as invalid by the audit. Its turns' tokens are usage rows with role ``owner``. What
it is told is in Markdown templates in ``prompts/`` (`adapters.common.prompts`).

The provider key is read from this process's environment: checked when the owner is made (no
key: refused before any call), read again at the first call, and never written anywhere.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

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
from auto_hillclimb.core.decisions import (
    OwnerInstruction,
    OwnerTurn,
    OwnerView,
    SimulatedAnswer,
    SimulatedMessage,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import CellKey, Climb

__all__ = ["PROMPTS", "AgentOwner", "OwnerPolicy", "create", "load_policy"]

_WHO: Final = "the model owner"


class OwnerPolicy(OwnerInstruction):
    """``owner.yaml``: the instruction the audit holds it to, and the model it calls."""

    provider: Provider = "anthropic"
    model: str = Field(min_length=1)
    max_tokens: int = Field(default=800, ge=1)
    #: What one turn is reserved at before one is measured.
    estimate_usd: float = Field(default=0.0, ge=0.0)


#: The model owner's prompts (``prompts/``; what each holds and its blanks:
#: ``prompts/README.md``).
PROMPTS: Final = Prompts(__file__)


def _rules(policy: OwnerPolicy) -> str:
    return "\n".join(
        PROMPTS.render(
            "rule.md",
            index=index,
            kind=rule.kind,
            subject=repr(rule.subject),
            answer=rule.answer,
            reason=f" ({rule.reason})" if rule.reason else "",
        )
        for index, rule in enumerate(policy.rules)
    )


def _system(policy: OwnerPolicy) -> str:
    return PROMPTS.render("system.md", persona=policy.persona, rules=_rules(policy))


def _visible(view: OwnerView) -> OwnerView:
    return view.model_copy(update={"asks": tuple(a for a in view.asks if not a.person_only)})


def _shown(view: OwnerView) -> str:
    return PROMPTS.render("turn.md", view=view.model_dump_json(indent=1))


def _turn(reply: dict[str, Any], ended: bool) -> OwnerTurn:
    answers = tuple(SimulatedAnswer.model_validate(a) for a in reply.get("answers") or ())
    messages = tuple(SimulatedMessage.model_validate(m) for m in reply.get("messages") or ())
    stop = reply.get("stop", False)
    if not isinstance(stop, bool):
        raise ValueError("stop is true or false")
    return OwnerTurn(answers=answers, messages=messages, stop=stop or ended)


class AgentOwner:
    """A `core.ports.OwnerSimulator` that calls a model at each pause that shows asks."""

    def __init__(self, policy: OwnerPolicy, client: ModelClient) -> None:
        self._policy = policy
        self._client = client
        self._system = _system(policy)

    @property
    def instruction(self) -> OwnerInstruction:
        return OwnerInstruction(
            name=self._policy.name,
            persona=self._policy.persona,
            goal=self._policy.goal,
            rules=self._policy.rules,
        )

    @property
    def estimate_usd(self) -> float:
        return self._policy.estimate_usd

    async def turn(self, view: OwnerView) -> OwnerTurn:
        ended = view.phase == "ended"
        visible = _visible(view)
        if view.phase == "start" or not visible.asks:
            return OwnerTurn(stop=ended)
        text, usage = await self._client.complete(
            model=self._policy.model,
            system=self._system,
            messages=[{"role": "user", "content": _shown(visible)}],
            max_tokens=self._policy.max_tokens,
        )
        try:
            turn = _turn(json_object(text), ended)
        except (ValueError, ValidationError) as exc:
            raise ValueError(f"the model's reply is not one turn: {exc}") from exc
        return turn.model_copy(update={"usage": (usage,)})

    def watch(self, key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]:
        return ()


def load_policy(path: Path) -> OwnerPolicy:
    try:
        raw = yaml.safe_load(path.read_text("utf-8"))
        return OwnerPolicy.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ClimbRefused(f"the model owner's policy {path} cannot be read: {exc}") from exc


def create(
    climb: Climb, meter: Meter, argument: str, client: ModelClient | None = None
) -> AgentOwner:
    """``--owner agent:<owner.yaml>``. ``client`` stands in for the provider's (a test's fake
    model); without it, the provider's key must be in the environment."""
    del climb
    path = Path(argument)
    policy = load_policy(path)
    check_model(policy.provider, policy.model, meter, section=path.name, role="owner")
    if client is None:
        try:
            model_key(policy.provider, None, _WHO)
        except RuntimeError as exc:
            raise ClimbRefused(str(exc)) from exc
        client = (
            AnthropicClient(role="owner", who=_WHO)
            if policy.provider == "anthropic"
            else OpenAIClient(role="owner", who=_WHO, provider=policy.provider)
        )
    return AgentOwner(policy, client)
