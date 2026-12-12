"""The model owner (`adapters/owners/agent.py`) with a fake model client: it answers the asks it
is shown from its persona and rules, every answer is audited, every turn that shows asks is
one metered model call, and no ask only a person may answer ever reaches it."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from auto_hillclimb.adapters.owners import agent as owner_module
from auto_hillclimb.adapters.owners.agent import AgentOwner
from auto_hillclimb.api.compose import compose, compose_owner, load_climb
from auto_hillclimb.core.decisions import Ask, OwnerTurn, OwnerView, SimulatedAnswer
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.steering.interactive import simulate
from auto_hillclimb.steering.interactive.simulate import SimulationResult
from tests.api.test_interactive_cli import climb_yaml

MODEL = "claude-sonnet-5-5"
#: 1,000 input and 100 output tokens at 2.00 and 10.00 USD per million.
USAGE = UsageRow(model=MODEL, role="owner", input_tokens=1000, output_tokens=100)
POLICY: dict[str, object] = {
    "name": "careful-owner",
    "persona": "Reads every diff; refuses an arm that only shortens the prompt.",
    "goal": {"terminal": "reported", "winner": "any"},
    "rules": [
        {"kind": "review_arms", "subject": "e*-a2", "answer": "refuse", "reason": "too short"},
        {"kind": "review_arms", "answer": "approve"},
    ],
    "model": MODEL,
    "estimate_usd": 0.01,
}

Reply = Callable[[dict[str, Any]], dict[str, Any]]


def by_the_rules(view: dict[str, Any]) -> dict[str, Any]:
    """A model that follows its rules: refuse each epoch's second arm, approve the rest."""
    answers = [
        {"ask_id": a["id"], "answer": "refuse", "rule": 0, "reason": "too short"}
        if a["subject"].endswith("-a2")
        else {"ask_id": a["id"], "answer": "approve", "rule": 1}
        for a in view["asks"]
    ]
    return {"answers": answers, "messages": [], "stop": False}


class FakeModel:
    """Reads the view it is shown and answers with ``reply``; records every call."""

    def __init__(self, reply: Reply | str = by_the_rules) -> None:
        self._reply = reply
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        content = messages[0]["content"]
        view = json.loads(content.removeprefix("The climb as you see it now:\n"))
        self.calls.append({"system": system, "view": view, "max": max_tokens})
        if isinstance(self._reply, str):
            return self._reply, USAGE
        return "```json\n" + json.dumps(self._reply(view)) + "\n```", USAGE


def policy_file(tmp: Path, **given: object) -> Path:
    path = tmp / "owner.yaml"
    path.write_text(yaml.safe_dump({**POLICY, **given}), "utf-8")
    return path


async def drive(tmp: Path, model: FakeModel, *, max_epochs: int = 1) -> SimulationResult:
    climb = load_climb(climb_yaml(tmp, max_epochs=max_epochs))
    built = compose(climb)
    owner = owner_module.create(climb, built.meter, str(policy_file(tmp)), model)
    runs = tmp / "runs"
    return await simulate(
        climb,
        owner,
        run_dir=runs / climb.id,
        runs_dir=runs,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
    )


def an_ask(ask_id: str, subject: str, *, person_only: bool = False) -> Ask:
    return Ask(
        id=ask_id,
        batch="epoch-1" if not person_only else "release",
        kind="review_arms" if not person_only else "release",
        subject=subject,
        shown_hash="0" * 64,
        summary="shown",
        asked_at="2026-12-10T00:00:00+00:00",
        person_only=person_only,
    )


def owner(model: FakeModel) -> AgentOwner:
    return owner_module.AgentOwner(owner_module.OwnerPolicy.model_validate(POLICY), model)


class TestModelOwnerDrivesAClimb:
    async def test_given_a_model_that_follows_its_rules_when_it_drives_then_the_climb_ends(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel()
        result = await drive(tmp_path, model)
        run = tmp_path / "runs" / "owner-climb"
        assert result.terminal is not None and result.terminal.kind == "reported"
        assert (result.goal_met, result.invalid) == (True, [])
        decisions = OwnerRecord(run).decisions()
        assert [(d.ask_id.split(".")[-2], d.answer, d.by) for d in decisions] == [
            ("e1-a1", "approve", "simulated:careful-owner"),
            ("e1-a2", "refuse", "simulated:careful-owner"),
        ]
        # One call, at the review pause; the start and the end show no asks and make none.
        assert len(model.calls) == 1
        assert [a["subject"] for a in model.calls[0]["view"]["asks"]] == ["e1-a1", "e1-a2"]
        calls = OwnerRecord(run).owner_calls()
        assert [(c.n, c.cost_usd) for c in calls] == [(1, 0.003), (2, 0.0)]
        assert calls[0].turn is not None and calls[0].turn.usage == (USAGE,)

    async def test_given_a_model_that_breaks_a_rule_when_audited_then_it_is_not_a_decision(
        self, tmp_path: Path
    ) -> None:
        def approve_all(view: dict[str, Any]) -> dict[str, Any]:
            return {
                "answers": [
                    {"ask_id": a["id"], "answer": "approve", "rule": 1} for a in view["asks"]
                ]
            }

        model = FakeModel(approve_all)
        result = await drive(tmp_path, model)
        (wrong,) = {i.ask_id for i in result.invalid}
        # Asked again with the one ask still open, it breaks the rule again; then only a
        # person can move the climb on.
        assert [i.reason for i in result.invalid] == [
            f"it names rule 1; the rule for {wrong} is 0"
        ] * 2
        assert wrong.split(".")[-2] == "e1-a2"
        assert len(model.calls) == 2
        assert result.terminal is None
        assert [a.subject for a in result.pending] == ["e1-a2"]

    async def test_given_an_ended_climb_when_driven_again_then_no_model_call_is_made(
        self, tmp_path: Path
    ) -> None:
        await drive(tmp_path, FakeModel())
        again = FakeModel()
        result = await drive(tmp_path, again)
        assert (result.terminal is not None, again.calls) == (True, [])

    async def test_given_an_unreadable_reply_when_called_then_it_is_charged_and_stops(
        self, tmp_path: Path
    ) -> None:
        result = await drive(tmp_path, FakeModel("I approve all of them."))
        (call,) = OwnerRecord(tmp_path / "runs" / "owner-climb").owner_calls()
        assert (call.turn, call.cost_usd) == (None, 0.01)
        assert call.error is not None
        assert call.error.startswith("ValueError: the model's reply is not one turn")
        assert result.terminal is None


class TestModelOwnerSeesOnlyWhatItMayAnswer:
    async def test_given_a_person_only_ask_in_the_view_when_asked_then_the_model_never_sees_it(
        self,
    ) -> None:
        model = FakeModel()
        view = OwnerView(
            climb_id="c",
            phase="paused",
            asks=(an_ask("r1", "e1-a1"), an_ask("p1", "e1-a1", person_only=True)),
        )
        turn = await owner(model).turn(view)
        assert [a["id"] for a in model.calls[0]["view"]["asks"]] == ["r1"]
        assert turn.answers == (SimulatedAnswer(ask_id="r1", answer="approve", rule=1),)

    @pytest.mark.parametrize(
        "view",
        [
            OwnerView(climb_id="c", phase="start"),
            OwnerView(climb_id="c", phase="paused"),
            OwnerView(climb_id="c", phase="paused", asks=(an_ask("p1", "w", person_only=True),)),
        ],
    )
    async def test_given_no_ask_it_may_answer_when_asked_then_no_call_is_made(
        self, view: OwnerView
    ) -> None:
        model = FakeModel()
        assert (await owner(model).turn(view), model.calls) == (OwnerTurn(), [])

    async def test_given_the_end_when_asked_then_it_stops_without_a_call(self) -> None:
        model = FakeModel()
        turn = await owner(model).turn(OwnerView(climb_id="c", phase="ended"))
        assert (turn, model.calls) == (OwnerTurn(stop=True), [])

    async def test_given_a_turn_when_asked_then_the_model_is_shown_persona_and_numbered_rules(
        self,
    ) -> None:
        model = FakeModel()
        await owner(model).turn(
            OwnerView(climb_id="c", phase="paused", asks=(an_ask("r1", "e1-a1"),))
        )
        system = model.calls[0]["system"]
        assert "Who you are: Reads every diff; refuses an arm that only shortens the prompt." in (
            system
        )
        assert "  rule 0: an ask of kind review_arms whose subject matches 'e*-a2': refuse" in (
            system
        )
        assert "reported" not in system  # its goal is read by the final check only


class TestModelOwnerDeclaration:
    @pytest.mark.parametrize(
        ("given", "message"),
        [
            ({"model": "gpt-5.5"}, "owner.yaml.model 'gpt-5.5' is not a model of anthropic"),
            ({"model": "claude-unpriced-9"}, "owner.yaml.model 'claude-unpriced-9' has no price"),
            ({"may_answer_person_only": True}, "cannot be read"),
            ({"estimate_usd": -1}, "cannot be read"),
        ],
    )
    def test_given_a_bad_policy_when_made_then_it_is_refused(
        self, tmp_path: Path, given: dict[str, object], message: str
    ) -> None:
        climb = load_climb(climb_yaml(tmp_path))
        with pytest.raises(ClimbRefused, match=message):
            owner_module.create(
                climb, PriceTableMeter(), str(policy_file(tmp_path, **given)), FakeModel()
            )

    def test_given_no_key_when_made_then_it_is_refused_before_any_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        climb = load_climb(climb_yaml(tmp_path))
        with pytest.raises(ClimbRefused) as caught:
            owner_module.create(climb, PriceTableMeter(), str(policy_file(tmp_path)))
        assert (
            str(caught.value) == "ANTHROPIC_API_KEY is not set: the model owner has no provider key"
        )

    def test_given_the_entry_point_when_named_then_the_model_owner_is_made(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-fake-" + "x" * 32)
        climb = load_climb(climb_yaml(tmp_path))
        made = compose_owner(f"agent:{policy_file(tmp_path)}", climb, PriceTableMeter())
        assert isinstance(made, AgentOwner)
        assert (made.instruction.name, made.estimate_usd) == ("careful-owner", 0.01)
