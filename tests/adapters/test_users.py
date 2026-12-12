"""Simulated users (`adapters/users`): the golden user plays a case's script, the AI user is a
model playing the case's persona; each is refused at declare on a case it cannot play."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from auto_hillclimb.adapters.common.thread import (
    GoldenUser,
    Thread,
    UserPersona,
    UserScript,
    read_thread,
    thread_context,
)
from auto_hillclimb.adapters.users import agent as agent_module
from auto_hillclimb.adapters.users import golden as golden_module
from auto_hillclimb.adapters.users.agent import (
    GOAL_MET,
    AgentUser,
    AnthropicUserModel,
    OpenAIUserModel,
)
from auto_hillclimb.core.errors import ClimbRefused, TargetError
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, Climb, UsageRow
from auto_hillclimb.core.users import UserReply, UserRequest
from auto_hillclimb.services.metering import PriceTableMeter
from tests.support import make_climb

SCRIPT = UserScript(
    opening="Deploy the build.",
    answers=("staging",),
    approvals=(True, False),
    follow_ups=("Thanks.",),
)
PERSONA = UserPersona(
    persona="A release manager in a hurry.",
    goal="Get the build deployed to staging.",
    max_turns=2,
)
MODEL = "claude-sonnet-5-5"
KEY = "sk-test-not-a-real-key-0000"


def _case(context: str | None) -> Case:
    return Case(id="t1", prompt="Deploy the build.", context=context)


def _staged(context: str | None) -> CaseInput:
    return CaseInput(case_id="t1", prompt="Deploy the build.", context=context, workdir="/w")


def _interactive(tmp: Path, **update: Any) -> Climb:
    return make_climb(tmp).model_copy(update={"mode": "interactive", **update})


class FakeModel:
    """A `UserModel` that says the given replies in order and records each call."""

    def __init__(self, replies: Sequence[str]) -> None:
        self._replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        self.calls.append(
            {"model": model, "system": system, "messages": list(messages), "max": max_tokens}
        )
        text = self._replies.pop(0)
        return text, UsageRow(model=model, role="user", input_tokens=100, output_tokens=10)


def _usage() -> tuple[UsageRow, ...]:
    return (UsageRow(model=MODEL, role="user", input_tokens=100, output_tokens=10),)


class TestThreadWithPersona:
    def test_given_a_script_only_thread_when_written_then_its_context_is_as_before(self) -> None:
        assert json.loads(thread_context(SCRIPT, {"tool": "deploy"})) == {
            "scripted_user": SCRIPT.model_dump(mode="json"),
            "world": {"tool": "deploy"},
        }

    def test_given_a_persona_only_thread_when_read_then_it_comes_back(self) -> None:
        thread = read_thread(_staged(thread_context(None, persona=PERSONA)))
        assert thread == Thread(simulated_user=PERSONA)

    def test_given_neither_user_when_a_thread_is_made_then_refused(self) -> None:
        with pytest.raises(ValueError, match="a case user, a simulated user or both"):
            Thread()


class TestGoldenUser:
    async def test_given_a_script_when_asked_in_turn_then_it_says_the_script(self) -> None:
        user = GoldenUser(SCRIPT)
        said = [
            await user.reply(UserRequest(kind="opening")),
            await user.reply(UserRequest(kind="question", text="Which environment?")),
            await user.reply(UserRequest(kind="approval", text="deploy")),
            await user.reply(UserRequest(kind="approval", text="drop_db")),
            await user.reply(UserRequest(kind="end", text="Done.")),
            await user.reply(UserRequest(kind="end", text="Anything else?")),
        ]
        assert said == [
            UserReply(text="Deploy the build."),
            UserReply(text="staging"),
            UserReply(text="Yes, go ahead.", granted=True),
            UserReply(text="No, do not do that.", granted=False),
            UserReply(text="Thanks."),
            UserReply(ended="script"),
        ]

    async def test_given_replies_heard_when_asked_next_then_it_goes_on_from_there(self) -> None:
        user = GoldenUser(SCRIPT)
        user.heard(UserRequest(kind="opening"), UserReply(text="Deploy the build."))
        user.heard(UserRequest(kind="question", text="?"), UserReply(text="staging"))
        assert await user.reply(UserRequest(kind="approval", text="deploy")) == UserReply(
            text="Yes, go ahead.", granted=True
        )

    def test_given_a_thread_case_when_checked_then_it_can_be_played(self) -> None:
        users = golden_module.GoldenUsers()
        assert users.refusal(_case(thread_context(SCRIPT))) is None

    def test_given_a_plain_or_persona_case_when_checked_then_it_is_refused(self) -> None:
        users = golden_module.GoldenUsers()
        why = "it declares no case user (a script of what the person says)"
        assert users.refusal(_case(None)) == why
        assert users.refusal(_case(thread_context(None, persona=PERSONA))) == why

    def test_given_user_options_when_golden_is_built_then_refused(self, tmp_path: Path) -> None:
        climb = _interactive(tmp_path, user_options={"model": MODEL})
        with pytest.raises(ClimbRefused, match="unknown user_options for golden: model"):
            golden_module.create(climb, PriceTableMeter())


class TestAgentUser:
    async def test_given_no_opening_when_asked_then_the_model_writes_it_as_the_persona(
        self,
    ) -> None:
        model = FakeModel(["Please deploy build 42 to staging."])
        user = AgentUser(PERSONA, model, model=MODEL, max_tokens=50)
        reply = await user.reply(UserRequest(kind="opening"))
        assert reply == UserReply(text="Please deploy build 42 to staging.", usage=_usage())
        assert model.calls[0]["model"] == MODEL
        assert model.calls[0]["max"] == 50
        assert "A release manager in a hurry." in model.calls[0]["system"]
        assert "Get the build deployed to staging." in model.calls[0]["system"]
        assert model.calls[0]["messages"] == [
            {"role": "user", "content": "[Write your first message to the assistant.]"}
        ]

    async def test_given_a_declared_opening_when_asked_then_it_is_said_with_no_call(
        self,
    ) -> None:
        model = FakeModel([])
        persona = PERSONA.model_copy(update={"opening": "Deploy it."})
        user = AgentUser(persona, model, model=MODEL, max_tokens=50)
        assert await user.reply(UserRequest(kind="opening")) == UserReply(text="Deploy it.")
        assert model.calls == []

    async def test_given_a_question_and_approvals_when_asked_then_it_answers_and_decides(
        self,
    ) -> None:
        model = FakeModel(["Staging, please.", "APPROVE, go on.", "refuse: not prod."])
        user = AgentUser(
            PERSONA.model_copy(update={"opening": "Deploy it."}), model, model=MODEL, max_tokens=50
        )
        await user.reply(UserRequest(kind="opening"))
        asked = await user.reply(UserRequest(kind="question", text="Which environment?"))
        yes = await user.reply(UserRequest(kind="approval", text="deploy to staging"))
        no = await user.reply(UserRequest(kind="approval", text="deploy to prod"))
        assert (asked.text, yes.granted, no.granted) == ("Staging, please.", True, False)
        assert model.calls[0]["messages"] == [
            {"role": "assistant", "content": "Deploy it."},
            {
                "role": "user",
                "content": "[The assistant asked you this. Answer it.\n\nWhich environment?]",
            },
        ]
        assert model.calls[1]["messages"][-3:] == [
            {"role": "user", "content": "Which environment?"},
            {"role": "assistant", "content": "Staging, please."},
            {
                "role": "user",
                "content": "[The assistant asks your approval before this action. Start with "
                "APPROVE or REFUSE.\n\ndeploy to staging]",
            },
        ]

    async def test_given_the_goal_met_when_the_agent_ends_its_turn_then_the_user_ends_it(
        self,
    ) -> None:
        user = AgentUser(PERSONA, FakeModel(["Go.", GOAL_MET]), model=MODEL, max_tokens=50)
        await user.reply(UserRequest(kind="opening"))
        reply = await user.reply(UserRequest(kind="end", text="Deployed."))
        assert reply == UserReply(ended="goal", usage=_usage())

    async def test_given_the_stop_token_when_said_then_the_conversation_ends(self) -> None:
        user = AgentUser(
            PERSONA, FakeModel(["Go.", "Never mind. [[stop]]"]), model=MODEL, max_tokens=5
        )
        await user.reply(UserRequest(kind="opening"))
        reply = await user.reply(UserRequest(kind="end", text="Which build?"))
        assert reply == UserReply(ended="stop", usage=_usage())

    async def test_given_the_turn_cap_when_reached_then_it_ends_with_no_call(self) -> None:
        model = FakeModel(["Go.", "And the notes?"])
        user = AgentUser(PERSONA, model, model=MODEL, max_tokens=50)
        await user.reply(UserRequest(kind="opening"))
        follow = await user.reply(UserRequest(kind="end", text="Deployed."))
        capped = await user.reply(UserRequest(kind="end", text="Notes written."))
        assert (follow.text, capped) == ("And the notes?", UserReply(ended="turn_cap"))
        assert len(model.calls) == 2

    async def test_given_replies_heard_when_asked_next_then_the_model_sees_them(self) -> None:
        model = FakeModel(["Thanks."])
        user = AgentUser(PERSONA, model, model=MODEL, max_tokens=50)
        user.heard(UserRequest(kind="opening"), UserReply(text="Go."))
        await user.reply(UserRequest(kind="end", text="Deployed."))
        assert model.calls[0]["messages"][0] == {"role": "assistant", "content": "Go."}

    def test_given_cases_when_checked_then_only_one_with_a_persona_can_be_played(
        self, tmp_path: Path
    ) -> None:
        users = agent_module.create(
            _interactive(tmp_path, user="agent", user_options={"model": MODEL}),
            PriceTableMeter(),
            client=FakeModel([]),
        )
        assert users.refusal(_case(thread_context(SCRIPT, persona=PERSONA))) is None
        assert users.refusal(_case(thread_context(SCRIPT))) == (
            "it declares no simulated user (a persona and a goal)"
        )


class TestAgentUserOptions:
    @pytest.mark.parametrize(
        ("options", "message"),
        [
            ({"model": MODEL, "temperature": 1}, "unknown user_options for agent: temperature"),
            ({}, "user_options.model names the AI user's model"),
            ({"model": MODEL, "provider": "other"}, "user_options.provider is anthropic or openai"),
            ({"model": "gpt-5.5"}, "user_options.model 'gpt-5.5' is not a model of anthropic"),
            ({"model": "claude-unpriced-9"}, "user_options.model 'claude-unpriced-9' has no price"),
            ({"model": MODEL, "max_tokens": 0}, "user_options.max_tokens is a whole number"),
        ],
    )
    def test_given_bad_options_when_built_then_refused(
        self, tmp_path: Path, options: dict[str, Any], message: str
    ) -> None:
        climb = _interactive(tmp_path, user="agent", user_options=options)
        with pytest.raises(ClimbRefused, match=message):
            agent_module.create(climb, PriceTableMeter())

    def test_given_each_provider_when_built_then_its_own_client_is_used(
        self, tmp_path: Path
    ) -> None:
        anthropic = agent_module.create(
            _interactive(tmp_path, user="agent", user_options={"model": MODEL}), PriceTableMeter()
        )
        openai = agent_module.create(
            _interactive(
                tmp_path, user="agent", user_options={"provider": "openai", "model": "gpt-5.5"}
            ),
            PriceTableMeter(),
        )
        assert isinstance(anthropic._client, AnthropicUserModel)
        assert isinstance(openai._client, OpenAIUserModel)

    def test_given_user_options_on_a_workflow_climb_when_declared_then_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ValueError, match="declared by an interactive climb only"):
            Climb.model_validate(
                {**make_climb(tmp_path).model_dump(), "user": "agent", "user_options": {}}
            )


class TestProviderClients:
    async def test_given_an_anthropic_client_when_called_then_text_and_tokens_come_back(
        self,
    ) -> None:
        seen: dict[str, Any] = {}

        class Messages:
            async def create(self, **kwargs: Any) -> Any:
                seen.update(kwargs)
                return SimpleNamespace(
                    content=[SimpleNamespace(type="text", text="Staging.")],
                    usage=SimpleNamespace(
                        input_tokens=12,
                        output_tokens=3,
                        cache_read_input_tokens=0,
                        cache_creation_input_tokens=0,
                    ),
                )

        client = AnthropicUserModel(SimpleNamespace(messages=Messages()))
        text, usage = await client.complete(
            model=MODEL, system="S", messages=[{"role": "user", "content": "Q"}], max_tokens=9
        )
        assert (text, usage) == (
            "Staging.",
            UsageRow(model=MODEL, role="user", input_tokens=12, output_tokens=3),
        )
        assert seen["system"] == "S"
        assert seen["max_tokens"] == 9

    async def test_given_an_openai_client_when_called_then_the_key_is_sent_in_the_header(
        self,
    ) -> None:
        posted: list[tuple[str, dict[str, str], dict[str, Any]]] = []

        def post(url: str, headers: Mapping[str, str], body: bytes) -> Mapping[str, Any]:
            posted.append((url, dict(headers), json.loads(body)))
            return {
                "choices": [{"message": {"content": "Staging."}}],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 4,
                    "prompt_tokens_details": {"cached_tokens": 5},
                },
            }

        client = OpenAIUserModel(post, environ={"OPENAI_API_KEY": KEY})
        text, usage = await client.complete(
            model="gpt-5.5", system="S", messages=[{"role": "user", "content": "Q"}], max_tokens=9
        )
        assert (text, usage) == (
            "Staging.",
            UsageRow(
                model="gpt-5.5",
                role="user",
                input_tokens=15,
                output_tokens=4,
                cached_input_tokens=5,
            ),
        )
        url, headers, body = posted[0]
        assert url == "https://api.openai.com/v1/chat/completions"
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert body["messages"] == [
            {"role": "system", "content": "S"},
            {"role": "user", "content": "Q"},
        ]

    async def test_given_no_key_when_called_then_it_fails_before_any_request(self) -> None:
        posted: list[str] = []

        def post(url: str, headers: Mapping[str, str], body: bytes) -> Mapping[str, Any]:
            posted.append(url)
            return {}

        client = OpenAIUserModel(post, environ={})
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY is not set"):
            await client.complete(model="gpt-5.5", system="S", messages=[], max_tokens=9)
        assert posted == []


class TestAgentUserKey:
    def test_given_no_key_when_a_cell_starts_then_it_fails_at_no_cost(self, tmp_path: Path) -> None:
        users = agent_module.AgentUsers(
            FakeModel([]), model=MODEL, max_tokens=5, key_of="anthropic", environ={}
        )
        with pytest.raises(TargetError, match="ANTHROPIC_API_KEY is not set") as caught:
            users.simulator(_staged(thread_context(None, persona=PERSONA)))
        assert caught.value.usage == ()

    def test_given_the_key_when_a_cell_starts_then_its_user_is_made(self) -> None:
        users = agent_module.AgentUsers(
            FakeModel([]),
            model=MODEL,
            max_tokens=5,
            key_of="anthropic",
            environ={"ANTHROPIC_API_KEY": KEY},
        )
        assert isinstance(
            users.simulator(_staged(thread_context(None, persona=PERSONA))), AgentUser
        )
