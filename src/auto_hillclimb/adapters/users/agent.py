"""The AI user: a model plays the person the target talks to, from a persona and a goal the
case declares (`adapters.common.thread.UserPersona`). ``user: agent``, with

    user_options:
      provider: anthropic      # or openai, localai (`adapters.common.providers`); default anthropic
      model: claude-...        # required; a model of the provider that the meter can price
      max_tokens: 400          # the most one reply may write

It writes the opening (or says the case's own), answers the agent's questions, approves or
refuses each action (its reply starts with APPROVE or REFUSE), and after each of the agent's
turns follows up or ends the conversation: when it says the goal is met (``[[goal met]]``),
says the case's stop token, or has sent the case's ``max_turns`` messages. Every reply's
tokens are reported as usage rows with role ``user``; the engine prices, charges and records
them (`engine.runner.MeteredUser`). A case with no persona is refused at declare. What it is
told is in Markdown templates in ``prompts/`` (`adapters.common.prompts`).

The provider key is read from this process's environment when the first call is made, by the
provider's own variable (`KEY_ENVS`), and never written anywhere.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Literal, cast

from auto_hillclimb.adapters.common.models import (
    AnthropicClient,
    ModelClient,
    OpenAIClient,
    Post,
    http_post,
    model_key,
)
from auto_hillclimb.adapters.common.options import choice_option, refuse_unknown, text_option
from auto_hillclimb.adapters.common.prompts import Prompts
from auto_hillclimb.adapters.common.providers import (
    DEFAULT_PROVIDER,
    PROVIDERS,
    Provider,
    check_model,
)
from auto_hillclimb.adapters.common.thread import UserPersona, read_thread
from auto_hillclimb.core.errors import ClimbRefused, TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, Climb, UsageRow
from auto_hillclimb.core.users import UserReply, UserRequest

__all__ = [
    "GOAL_MET",
    "PROMPTS",
    "AgentUser",
    "AgentUsers",
    "AnthropicUserModel",
    "OpenAIUserModel",
    "UserModel",
    "create",
]

#: What the AI user says when its goal is met; the conversation then ends.
GOAL_MET: Final = "[[goal met]]"
_OPTIONS: Final = ("provider", "model", "max_tokens")
_DEFAULT_MAX_TOKENS: Final = 400
_WHO: Final = "the AI user"

Role = Literal["user", "assistant"]

#: One model call (`adapters.common.models.ModelClient`).
UserModel = ModelClient


def _key(provider: Provider, environ: Mapping[str, str] | None) -> str:
    return model_key(provider, environ, _WHO)


class AnthropicUserModel(AnthropicClient):
    """`UserModel` over Anthropic's Messages API; its usage rows have role ``user``."""

    def __init__(self, client: object | None = None, environ: Mapping[str, str] | None = None):
        super().__init__(client, environ, role="user", who=_WHO)


class OpenAIUserModel(OpenAIClient):
    """`UserModel` over OpenAI's or LocalAI's Chat Completions endpoint; its usage rows have
    role ``user``."""

    def __init__(
        self,
        post: Post = http_post,
        environ: Mapping[str, str] | None = None,
        provider: Literal["openai", "localai"] = "openai",
    ):
        super().__init__(post, environ, role="user", who=_WHO, provider=provider)


#: The AI user's prompts (``prompts/``; what each holds and its blanks: ``prompts/README.md``).
PROMPTS: Final = Prompts(__file__)


def _system(persona: UserPersona) -> str:
    return PROMPTS.render(
        "system.md",
        persona=persona.persona,
        goal=persona.goal,
        goal_met=GOAL_MET,
        stop=persona.stop,
    )


def _cue(request: UserRequest) -> str:
    """The turn that asks for one reply: what is asked (``<kind>.md``), then the agent's words."""
    cue = PROMPTS.text(f"{request.kind}.md") + (f"\n\n{request.text}" if request.text else "")
    return PROMPTS.render("turn.md", cue=cue)


class AgentUser:
    """One conversation's AI user (`core.ports.UserSimulator`)."""

    def __init__(
        self, persona: UserPersona, client: UserModel, *, model: str, max_tokens: int
    ) -> None:
        self._persona = persona
        self._client = client
        self._model = model
        self._max_tokens = max_tokens
        self._system = _system(persona)
        #: The conversation so far, from the AI user's side: the assistant's words are the
        #: ``user`` role of its model, its own are ``assistant``.
        self._said: list[tuple[Role, str]] = []
        self._sent = 0

    def _messages(self, request: UserRequest) -> list[dict[str, str]]:
        turns = [*self._said, ("user", _cue(request))]
        merged: list[dict[str, str]] = []
        for role, text in turns:
            if merged and merged[-1]["role"] == role:
                merged[-1]["content"] += "\n\n" + text
            else:
                merged.append({"role": role, "content": text})
        return merged

    async def _ask(self, request: UserRequest) -> tuple[str, UsageRow]:
        text, usage = await self._client.complete(
            model=self._model,
            system=self._system,
            messages=self._messages(request),
            max_tokens=self._max_tokens,
        )
        if request.text:
            self._said.append(("user", request.text))
        return text.strip(), usage

    def _sent_one(self, text: str) -> None:
        self._said.append(("assistant", text))
        self._sent += 1

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        if request.text:
            self._said.append(("user", request.text))
        if reply.text is not None:
            self._sent_one(reply.text)

    async def reply(self, request: UserRequest) -> UserReply:
        if request.kind == "opening" and self._persona.opening is not None:
            self._sent_one(self._persona.opening)
            return UserReply(text=self._persona.opening)
        if request.kind == "end" and self._sent >= self._persona.max_turns:
            return UserReply(ended="turn_cap")
        text, usage = await self._ask(request)
        if request.kind == "end":
            if GOAL_MET in text:
                return UserReply(ended="goal", usage=(usage,))
            if self._persona.stop in text:
                return UserReply(ended="stop", usage=(usage,))
        self._sent_one(text)
        if request.kind == "approval":
            granted = text.lstrip().upper().startswith("APPROVE")
            return UserReply(text=text, granted=granted, usage=(usage,))
        return UserReply(text=text, usage=(usage,))


class AgentUsers:
    """A `core.ports.UserSource`: one `AgentUser` per cell, from the case's persona. With
    ``key_of``, a cell whose provider key is not in the environment fails before its
    conversation starts, at no cost."""

    def __init__(
        self,
        client: UserModel,
        *,
        model: str,
        max_tokens: int,
        key_of: Provider | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._max_tokens = max_tokens
        self._key_of = key_of
        self._environ = environ

    def refusal(self, case: Case) -> str | None:
        thread = read_thread(case)
        if thread is None or thread.simulated_user is None:
            return "it declares no simulated user (a persona and a goal)"
        return None

    def simulator(self, case: CaseInput) -> AgentUser:
        if self._key_of is not None:
            try:
                _key(self._key_of, self._environ)
            except RuntimeError as exc:
                raise TargetError(str(exc), usage=()) from exc
        thread = read_thread(case)
        if thread is None or thread.simulated_user is None:
            raise TargetError(f"case {case.case_id} declares no simulated user", usage=())
        return AgentUser(
            thread.simulated_user, self._client, model=self._model, max_tokens=self._max_tokens
        )


def create(climb: Climb, meter: Meter, client: UserModel | None = None) -> AgentUsers:
    """``user: agent``, with ``user_options: {provider?, model, max_tokens?}``. ``client``
    stands in for the provider's (a test's fake model)."""
    options = climb.user_options
    refuse_unknown(options, _OPTIONS, "user_options", "agent")
    provider = cast(
        Provider,
        choice_option(
            options,
            "provider",
            PROVIDERS,
            DEFAULT_PROVIDER,
            f"user_options.provider is {' or '.join(PROVIDERS)}",
        ),
    )
    model = text_option(options, "model", "user_options.model names the AI user's model")
    check_model(provider, model, meter, section="user_options", role="user")
    max_tokens = options.get("max_tokens", _DEFAULT_MAX_TOKENS)
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        raise ClimbRefused("user_options.max_tokens is a whole number, at least 1")
    if client is not None:
        return AgentUsers(client, model=model, max_tokens=max_tokens)
    made: UserModel = (
        AnthropicUserModel() if provider == "anthropic" else OpenAIUserModel(provider=provider)
    )
    return AgentUsers(made, model=model, max_tokens=max_tokens, key_of=provider)
