"""Fixed inputs for every prompt the loop's model-calling agents send, and what each call is
sent for them, read through the agents' public calls with a recording model. The golden files
in ``tests/adapters/golden_prompts/`` were written by these functions on the code from before
the prompts moved into Markdown templates; `test_agent_prompts` holds the templates to them.

The inputs carry ``$``, ``${...}``, braces and quotes, so a template that re-read a filled value
would show up as a changed prompt."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from auto_hillclimb.adapters.benchmarks.lab.judge import (
    JudgeConfig,
    JudgeReply,
    JudgeRequest,
    LabJudge,
)
from auto_hillclimb.adapters.common.thread import UserPersona
from auto_hillclimb.adapters.drivers.agent import AgentDriver, DriverPolicy
from auto_hillclimb.adapters.owners.agent import AgentOwner, OwnerPolicy
from auto_hillclimb.adapters.users.agent import AgentUser
from auto_hillclimb.core.auto import DriverView, StepSummary, TemplateSummary
from auto_hillclimb.core.decisions import Ask, OwnerEndState, OwnerRule, OwnerView
from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.core.users import UserRequest
from auto_hillclimb.services.metering import PriceTableMeter

GOLDEN = Path(__file__).parent / "golden_prompts"
MODEL = "claude-sonnet-5-5"
TRICKY = "costs $5 or ${budget}, {braces} and {{doubled}}, \"quoted\" and 'single'"


@dataclass
class Recorder:
    """A model client that records what it is sent and says ``replies`` in order."""

    replies: Sequence[str]
    role: str
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        self.calls.append({"system": system, "messages": [dict(m) for m in messages]})
        text = self.replies[len(self.calls) - 1]
        return text, UsageRow(model=model, role=self.role, input_tokens=1, output_tokens=1)


async def user_calls() -> list[dict[str, Any]]:
    """Two conversations: one where the model writes the opening, one with the case's own,
    covering every kind of request."""
    persona = UserPersona(
        persona=f"A release manager in a hurry who {TRICKY}.",
        goal="Get the build deployed to staging; say $HOME literally.",
        max_turns=4,
        stop="[[enough]]",
    )
    model = Recorder(
        replies=["Deploy it, please.", "staging", "APPROVE go ahead", "and the logs?", "fine"],
        role="user",
    )
    user = AgentUser(persona, model, model=MODEL, max_tokens=50)
    await user.reply(UserRequest(kind="opening"))
    await user.reply(UserRequest(kind="question", text="Which environment? {env}"))
    await user.reply(UserRequest(kind="approval", text="Run `deploy --env staging` for $5?"))
    await user.reply(UserRequest(kind="end", text="Deployed."))
    await user.reply(UserRequest(kind="end", text="Logs are at /var/log."))
    opened = UserPersona(persona="A tester.", goal="Check the reply.", opening="Hello $there.")
    other = Recorder(replies=["[[goal met]]"], role="user")
    second = AgentUser(opened, other, model=MODEL, max_tokens=50)
    await second.reply(UserRequest(kind="opening"))
    await second.reply(UserRequest(kind="end", text="Hi! {done}"))
    return model.calls + other.calls


def owner_policy() -> OwnerPolicy:
    return OwnerPolicy(
        name="careful-owner",
        persona=f"Reads every diff; {TRICKY}.",
        goal=OwnerEndState(terminal="reported", winner="any"),
        rules=(
            OwnerRule(kind="review_arms", subject="e*-a2", answer="refuse", reason="too $short"),
            OwnerRule(kind="review_arms", answer="approve"),
            OwnerRule(kind="review_arms", subject="it's {x}", answer="refuse"),
        ),
        model=MODEL,
    )


def owner_view() -> OwnerView:
    def ask(index: int, *, person_only: bool = False) -> Ask:
        return Ask(
            id=f"ask-{index}",
            batch="epoch-1",
            kind="review_arms",
            subject=f"e1-a{index}",
            shown_hash="0" * 64,
            summary=f"arm {index}: {TRICKY}",
            asked_at="2026-12-12T00:00:00Z",
            person_only=person_only,
        )

    return OwnerView(
        climb_id="c1",
        phase="paused",
        said="review",
        epoch=1,
        asks=(ask(1), ask(2), ask(3, person_only=True)),
        diffs={"e1-a1": "--- a\n+++ b\n+$x {y}\n"},
    )


async def owner_calls() -> list[dict[str, Any]]:
    model = Recorder(replies=['{"answers": [], "messages": [], "stop": false}'], role="owner")
    await AgentOwner(owner_policy(), model).turn(owner_view())
    return model.calls


def driver_policy() -> DriverPolicy:
    return DriverPolicy(
        name="careful-driver",
        persona=f"A maintainer who {TRICKY}.",
        policy="Start one climb.\nAsk before anything public; ${never} fill this.\n",
        model=MODEL,
    )


def driver_view() -> DriverView:
    return DriverView(
        goal_id="goal",
        goal=f"Improve the harness; {TRICKY}.",
        step=2,
        max_steps=5,
        cap_usd=10.0,
        committed_usd=1.0,
        driver_spent_usd=0.25,
        left_usd=8.75,
        templates={
            "base": TemplateSummary(
                climb_id="c-$1",
                target="fake",
                benchmark="fake",
                topology="race",
                arms_per_epoch=2,
                max_epochs=1,
                cap_usd=1.0,
            )
        },
        steps=(StepSummary(step=1, kind="stop", status="refused", reason="not yet {x}"),),
    )


async def driver_calls() -> list[dict[str, Any]]:
    model = Recorder(replies=['{"kind": "stop", "reason": "done"}'], role="driver")
    await AgentDriver(driver_policy(), model).step(driver_view())
    return model.calls


class _JudgeRecorder:
    def __init__(self) -> None:
        self.requests: list[JudgeRequest] = []

    async def complete(self, request: JudgeRequest) -> JudgeReply:
        self.requests.append(request)
        return JudgeReply(structured={"reasoning": "ok", "verdict": "pass"})


JUDGE_VARIABLES = {
    "task_description": f"Check a memo that {TRICKY}",
    "agent_output": "## Agent Output: memo.docx\nLeverage is {3.25x} and $4.",
    "criterion_title": "Leverage ratio is 3.25x",
    "match_criteria": "PASS if the memo states ${leverage}. FAIL otherwise.",
}


async def judge_calls() -> list[dict[str, Any]]:
    model = _JudgeRecorder()
    meter = PriceTableMeter()
    judge = LabJudge(model, JudgeConfig(judge_model=MODEL), meter)
    await judge.grade(JUDGE_VARIABLES)
    return [{"shared": r.shared, "question": r.question} for r in model.requests]
