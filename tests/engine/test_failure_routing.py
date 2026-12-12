"""Failure routing in a climb: what reaches the proposer, and what is queued for a person."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.classifiers.fake import FakeClassifier
from auto_hillclimb.core.errors import ClimbPaused, ClimbRefused
from auto_hillclimb.core.types import Climb, FailureRouting
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CASES, CITES, CONCISE, STEPS, SpyProposer, make_climb, run_climb

#: c4 asks for a phrase no arm can write: every arm fails it the same way.
WITH_DEFECT = (
    CASES
    + """\
  - id: c4
    split: full
    prompt: "Name the governing law."
    criteria:
      - {id: law, keyword: "a phrase no arm writes"}
"""
)


def routed_climb(tmp_path: Path, routing: FailureRouting) -> Climb:
    climb = make_climb(tmp_path, max_epochs=2, cases=WITH_DEFECT)
    return climb.model_copy(update={"failure_routing": routing})


def cases_seen(files: list[str]) -> set[str]:
    return {name.split("__")[1] for name in files if name.startswith("feedback/")}


def queue(run: Path, route: str) -> list[dict[str, object]]:
    path = run / "queues" / f"{route}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


class TestFailureRoutingInAClimb:
    async def test_given_a_case_every_arm_fails_alike_when_routed_then_epoch_2_does_not_see_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        proposer = SpyProposer([[CITES, CONCISE], [STEPS]])
        await run_climb(routed_climb(tmp_path, FailureRouting()), run, proposer=proposer)
        assert "c4" in cases_seen(proposer.seen[0])
        assert "c4" not in cases_seen(proposer.seen[1])
        assert [
            (e["epoch"], e["stage"], e["case_id"], e["signal"], e["arms"])
            for e in queue(run, "case_defect")
        ] == [
            (2, "propose", "c4", "same_failure_on_every_arm", ["base", "e1-a1", "e1-a2"]),
            (2, "finalise", "c4", "same_failure_on_every_arm", ["base", "e1-a1", "e1-a2", "e2-a1"]),
        ]
        assert queue(run, "train") == queue(run, "context") == []

    async def test_given_no_routing_declared_when_climbed_then_every_case_is_shown_as_before(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        proposer = SpyProposer([[CITES, CONCISE], [STEPS]])
        climb = make_climb(tmp_path, max_epochs=2, cases=WITH_DEFECT)
        await run_climb(climb, run, proposer=proposer)
        assert "c4" in cases_seen(proposer.seen[1])
        assert not (run / "queues").exists()

    async def test_given_a_classifier_naming_train_when_routed_then_rollouts_are_exported(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        proposer = SpyProposer([[CITES, CONCISE], [STEPS]])
        climb = routed_climb(tmp_path, FailureRouting(classifier="fake"))
        await run_climb(climb, run, proposer=proposer, classifier=FakeClassifier({"c2": "train"}))
        assert "c2" not in cases_seen(proposer.seen[0])
        assert [(e["epoch"], e["stage"], e["signal"]) for e in queue(run, "train")][:1] == [
            (1, "propose", "classifier")
        ]
        lines = (run / "queues" / "train-rollouts.jsonl").read_text("utf-8").splitlines()
        first = json.loads(lines[0])
        assert first == {
            "prompt": [{"role": "user", "content": "List the deadlines."}],
            "completion": [
                {
                    "role": "assistant",
                    "content": "Answer the question that is asked.\nCase: List the deadlines.",
                }
            ],
            "reward": 0.0,
            "info": {
                "climb_id": "test-climb",
                "case_id": "c2",
                "arm_id": "base",
                "trial": 0,
                "split": "full",
                "failed_criteria": ["cites", "steps"],
                "signal": "classifier",
            },
        }
        keys = [
            (r["info"]["case_id"], r["info"]["arm_id"], r["info"]["trial"])
            for r in map(json.loads, lines)
        ]
        assert len(keys) == len(set(keys))

    async def test_given_a_declared_classifier_and_none_given_when_climbed_then_it_fails(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = routed_climb(tmp_path, FailureRouting(classifier="fake"))
        with pytest.raises(
            ClimbRefused, match="the climb declares the failure classifier 'fake' and none"
        ):
            await run_climb(climb, run, script=[[CITES]])
        assert not FileLedger(run).exists()


class TestClassifierSpend:
    """A classifier that calls a model is charged to the climb's cap, through the gate, and a
    recorded call is never made again. The fake reports a play-money cost; no model is called."""

    async def test_given_a_classifier_that_reports_a_cost_when_climbed_then_each_call_is_charged(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = routed_climb(tmp_path, FailureRouting(classifier="fake"))
        classifier = FakeClassifier({"c2": "train"}, cost_usd=0.05)
        await run_climb(climb, run, script=[[CITES, CONCISE], [STEPS]], classifier=classifier)
        calls = FileLedger(run).load_state().classifications
        assert len(calls) == len(classifier.asked) > 0
        assert {(c.cost_usd, c.error) for c in calls} == {(0.05, None)}
        assert (1, "propose", "c2", "train") in [
            (c.epoch, c.stage, c.case_id, c.route) for c in calls
        ]

    async def test_given_a_cap_the_classifier_would_pass_when_climbed_then_the_climb_stops(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = routed_climb(tmp_path, FailureRouting(classifier="fake"))
        budget = climb.budget.model_copy(update={"cap_usd": 0.30, "classifier_estimate_usd": 0.2})
        classifier = FakeClassifier({"c2": "train"}, cost_usd=0.2)
        terminal = await run_climb(
            climb.model_copy(update={"budget": budget}),
            run,
            script=[[CITES, CONCISE], [STEPS]],
            classifier=classifier,
        )
        assert terminal.kind == "stopped"
        assert "classifier call" in terminal.reason
        cells = sum(c.cost_usd for c in FileLedger(run).case_results())
        charged = sum(c.cost_usd for c in FileLedger(run).load_state().classifications)
        assert cells + charged <= 0.30 + 1e-9

    async def test_given_a_resumed_climb_when_routed_again_then_no_recorded_call_is_repeated(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = routed_climb(tmp_path, FailureRouting(classifier="fake"))
        script = [[CITES, CONCISE], [STEPS]]
        first = FakeClassifier({"c2": "train"}, cost_usd=0.05)
        with pytest.raises(ClimbPaused):
            await run_climb(climb, run, script=script, classifier=first, max_new_cells=12)
        recorded = len(FileLedger(run).load_state().classifications)
        second = FakeClassifier({"c2": "train"}, cost_usd=0.05)
        await run_climb(climb, run, script=script, classifier=second)
        calls = FileLedger(run).load_state().classifications
        assert recorded > 0
        assert len(first.asked) + len(second.asked) == len(calls)
