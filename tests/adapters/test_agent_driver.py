"""The model driver (`adapters/drivers/agent.py`) with a fake model client: each step is one
model call, reserved and settled against the goal's budget, recorded once, never asked again."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.drivers import agent as driver_module
from auto_hillclimb.adapters.drivers.agent import AgentDriver
from auto_hillclimb.api.compose import compose_driver
from auto_hillclimb.core.auto import AutoGoal, DriveEntry, DriverStep
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import Climb, Terminal, UsageRow
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.goals import GoalRecord, goal_dir
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.steering.auto import AutoResult, run_auto
from tests.support import make_climb

T0 = datetime(2026, 12, 9, 12, tzinfo=UTC)
MODEL = "claude-sonnet-5-5"
GOAL_ID = "goal"
#: 1,000 input and 100 output tokens at 2.00 and 10.00 USD per million.
USAGE = UsageRow(model=MODEL, role="driver", input_tokens=1000, output_tokens=100)
POLICY = {
    "name": "careful-driver",
    "persona": "A maintainer who spends little.",
    "policy": "Ask before climbing on an issue. Stop when nothing is left.",
    "model": MODEL,
}


class FakeModel:
    """Says its replies in order and records every call."""

    def __init__(self, replies: Sequence[str]) -> None:
        self._replies = list(replies)
        self.calls: list[dict[str, object]] = []

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        self.calls.append(
            {"model": model, "system": system, "messages": list(messages), "max": max_tokens}
        )
        return self._replies[len(self.calls) - 1], USAGE


def said(**step: object) -> str:
    return "Here is my step:\n```json\n" + json.dumps(step) + "\n```"


async def no_climb(climb: Climb, run_dir: Path) -> Terminal:
    raise AssertionError("no climb is run in these tests")


def policy_file(tmp: Path, **given: object) -> Path:
    path = tmp / "driver.yaml"
    path.write_text(yaml.safe_dump({**POLICY, **given}), "utf-8")
    return path


def a_goal(**given: object) -> AutoGoal:
    body: dict[str, object] = {
        "id": GOAL_ID,
        "goal": "raise the pass rate",
        "cap_usd": 1.0,
        "max_steps": 6,
        "driver_estimate_usd": 0.01,
        "templates": {"prompt": "climb.yaml"},
    }
    return AutoGoal.model_validate({**body, **given})


async def pursue(tmp: Path, model: FakeModel, goal: AutoGoal | None = None) -> AutoResult:
    the_goal = goal or a_goal()
    driver = driver_module.create(the_goal, PriceTableMeter(), str(policy_file(tmp)), model)
    return await run_auto(
        the_goal,
        {"prompt": make_climb(tmp / "world", max_epochs=1)},
        driver,
        no_climb,
        runs_root=tmp / "runs",
        meter=PriceTableMeter(),
        now=lambda: T0,
    )


def entries(tmp: Path) -> list[DriveEntry]:
    return GoalRecord(goal_dir(tmp / "runs", GOAL_ID)).entries()


class TestModelDriverSteps:
    async def test_given_model_steps_when_pursued_then_each_is_judged_priced_and_recorded(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel(
            [said(kind="climb", template="none"), said(kind="stop", reason="nothing left")]
        )
        result = await pursue(tmp_path, model)
        assert [(e.step, e.action.kind, e.status, e.cost_usd) for e in entries(tmp_path)] == [
            (1, "climb", "refused", 0.003),
            (2, "stop", "done", 0.003),
        ]
        assert result.end is not None
        assert (result.end.kind, result.end.reason) == ("done", "nothing left")
        journal = GoalRecord(goal_dir(tmp_path / "runs", GOAL_ID)).reservations()
        assert [(e.event, e.key, e.amount) for e in journal] == [
            ("open", ("driver", "step-1", 0), 0.01),
            ("close", ("driver", "step-1", 0), 0.01),
            ("open", ("driver", "step-2", 0), 0.003),
            ("close", ("driver", "step-2", 0), 0.003),
        ]

    async def test_given_a_step_when_asked_then_the_model_is_shown_persona_policy_and_view(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel([said(kind="stop", reason="done")])
        await pursue(tmp_path, model)
        (call,) = model.calls
        system = str(call["system"])
        assert "Who you are: A maintainer who spends little." in system
        assert "Ask before climbing on an issue. Stop when nothing is left." in system
        assert (call["model"], call["max"]) == (MODEL, 800)
        messages = call["messages"]
        assert isinstance(messages, list)
        (message,) = messages
        view = json.loads(message["content"].removeprefix("The goal and everything so far:\n"))
        assert (view["goal"], view["step"], view["left_usd"]) == ("raise the pass rate", 1, 1.0)

    async def test_given_a_reply_that_is_not_a_step_when_judged_then_it_is_charged_and_fails(
        self, tmp_path: Path
    ) -> None:
        result = await pursue(tmp_path, FakeModel(['{"kind": "dance"}']))
        assert result.end is not None
        assert result.end.kind == "failed"
        assert result.end.reason.startswith("ValueError: the model's reply is not one step")
        assert [e.cost_usd for e in entries(tmp_path)] == [0.01]

    async def test_given_the_budget_spent_when_the_next_step_is_due_then_no_call_is_made(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel([said(kind="climb", template="none")] * 3)
        result = await pursue(tmp_path, model, a_goal(cap_usd=0.007, driver_estimate_usd=0.003))
        assert (len(model.calls), [e.cost_usd for e in entries(tmp_path)]) == (2, [0.003, 0.003])
        assert result.end is not None and result.end.kind == "budget"


class TestModelDriverHolds:
    async def test_given_a_hold_when_asked_then_a_person_only_ask_waits_and_no_call_repeats(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel([said(kind="hold", hold="issue_pick", subject="issue-12")])
        first = await pursue(tmp_path, model)
        assert first.end is None and first.paused.startswith("step 1: the issue_pick hold waits")
        (where, ask), *_ = first.pending
        assert (ask.kind, ask.subject, ask.person_only) == ("hold", "issue_pick:issue-12", True)
        assert OwnerRecord(where).decisions() == []
        again = FakeModel([said(kind="stop", reason="should not be asked")])
        second = await pursue(tmp_path, again)
        assert (second.end, again.calls) == (None, [])


class TestModelDriverDeclaration:
    @pytest.mark.parametrize(
        ("given", "message"),
        [
            ({"model": "gpt-5.5"}, "driver.yaml.model 'gpt-5.5' is not a model of anthropic"),
            ({"model": "claude-unpriced-9"}, "driver.yaml.model 'claude-unpriced-9' has no price"),
            ({"provider": "local"}, "cannot be read"),
            ({"answers_holds": True}, "cannot be read"),
        ],
    )
    def test_given_a_bad_policy_when_made_then_it_is_refused(
        self, tmp_path: Path, given: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=message):
            driver_module.create(
                a_goal(), PriceTableMeter(), str(policy_file(tmp_path, **given)), FakeModel([])
            )

    def test_given_no_key_when_made_then_it_is_refused_before_any_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(ClimbRefused) as caught:
            driver_module.create(a_goal(), PriceTableMeter(), str(policy_file(tmp_path)))
        assert str(caught.value) == (
            "ANTHROPIC_API_KEY is not set: the model driver has no provider key"
        )

    def test_given_the_entry_point_when_named_then_the_model_driver_is_made(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-fake-" + "x" * 32)
        driver = compose_driver(f"agent:{policy_file(tmp_path)}", a_goal(), PriceTableMeter())
        assert isinstance(driver, AgentDriver)
        assert driver.policy.name == "careful-driver"

    def test_given_a_step_when_validated_then_the_driver_has_no_answer_kind(self) -> None:
        with pytest.raises(ValueError, match="kind"):
            DriverStep.model_validate({"kind": "answer", "hold": "release"})
