"""The fake graph target: a data-only graph read by a tiny deterministic interpreter, one node
kind per topology move."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.trace import TraceWriter
from auto_hillclimb.adapters.targets.fake_graph import (
    FakeGraphTarget,
    create,
    load_graph,
    run_graph,
)
from auto_hillclimb.core.errors import ArmRefused, ClimbRefused
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    FileChange,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
)
from auto_hillclimb.services.metering import PriceTableMeter
from tests.contracts.target import TargetContract, TargetKit
from tests.support import make_climb

GENERAL = {"kind": "worker", "skill": "general"}
REFUND = {"kind": "worker", "skill": "refund"}
BILLING = {"kind": "worker", "skill": "billing"}


def graph(start: str, **nodes: object) -> str:
    return json.dumps({"start": start, "nodes": nodes})


def answer(tmp_path: Path, text: str, **case: object) -> tuple[str, int]:
    trace = TraceWriter(tmp_path / "trace.jsonl", ())
    try:
        return run_graph(load_graph(text), case, trace)
    finally:
        trace.close()


class TestGraphMoves:
    """Each node kind on the case it is for: the answer and the model calls it took."""

    def test_given_one_worker_when_run_then_only_its_own_kind_is_right(
        self, tmp_path: Path
    ) -> None:
        one = graph("a", a=GENERAL)
        assert [
            answer(tmp_path, one, kind=kind, parts=["q"]) for kind in ("general", "refund")
        ] == [("general:q", 1), ("general:q", 1)]

    def test_given_a_chain_when_run_then_each_step_takes_the_next_part(
        self, tmp_path: Path
    ) -> None:
        text = graph("c", c={"kind": "chain", "steps": ["a", "a"]}, a=GENERAL)
        assert answer(tmp_path, text, kind="general", parts=["x", "y", "z"]) == (
            "general:x,general:y,",
            2,
        )

    def test_given_a_route_when_run_then_the_kind_picks_the_branch_and_the_router_costs_a_call(
        self, tmp_path: Path
    ) -> None:
        text = graph(
            "r",
            r={"kind": "route", "by": "kind", "branches": {"refund": "f"}, "default": "a"},
            f=REFUND,
            a=GENERAL,
        )
        assert [answer(tmp_path, text, kind=k, parts=["q"]) for k in ("refund", "billing")] == [
            ("refund:q", 2),
            ("general:q", 2),
        ]

    def test_given_a_static_fan_out_when_run_then_branch_i_takes_part_i(
        self, tmp_path: Path
    ) -> None:
        text = graph("s", s={"kind": "fan_out", "branches": ["b", "f"]}, b=BILLING, f=REFUND)
        assert answer(tmp_path, text, kind="refund", parts=["x", "y", "z"]) == (
            "billing:x,refund:y,",
            2,
        )

    def test_given_a_quorum_when_the_first_attempt_is_flawed_then_the_majority_is_right(
        self, tmp_path: Path
    ) -> None:
        one = graph("a", a=GENERAL)
        vote = graph("v", v={"kind": "quorum", "voter": "a", "n": 3}, a=GENERAL)
        assert answer(tmp_path, one, kind="general", parts=["q"], hard=True) == ("general:q?", 1)
        assert answer(tmp_path, vote, kind="general", parts=["q"], hard=True) == ("general:q", 3)

    def test_given_an_orchestrator_when_run_then_it_plans_one_worker_per_part(
        self, tmp_path: Path
    ) -> None:
        text = graph("o", o={"kind": "orchestrator", "worker": "a"}, a=GENERAL)
        assert answer(tmp_path, text, kind="general", parts=["x", "y", "z"]) == (
            "general:x,general:y,general:z",
            4,
        )

    def test_given_a_loop_when_the_evaluator_finds_a_flaw_then_the_body_runs_again(
        self, tmp_path: Path
    ) -> None:
        text = graph("l", l={"kind": "loop", "body": "a", "max_rounds": 2}, a=GENERAL)
        assert answer(tmp_path, text, kind="general", parts=["q"], hard=True) == ("general:q", 4)
        assert answer(tmp_path, text, kind="general", parts=["q"]) == ("general:q", 2)


class TestLoadGraph:
    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("[]", "graph.json is not a graph"),
            (graph("x", a=GENERAL), "the start node 'x' does not exist"),
            (graph("c", c={"kind": "chain", "steps": ["nope"]}), "names no such node 'nope'"),
            (
                graph(
                    "c", c={"kind": "chain", "steps": ["d"]}, d={"kind": "chain", "steps": ["c"]}
                ),
                "a cycle through 'c'; use a loop node",
            ),
            (graph("a", a={"kind": "teleport"}), "graph.json is not a graph"),
        ],
    )
    def test_given_a_malformed_graph_when_loaded_then_it_says_what_is_wrong(
        self, text: str, message: str
    ) -> None:
        with pytest.raises(ValueError, match=message):
            load_graph(text)


def world(tmp_path: Path) -> tuple[Path, FakeGraphTarget]:
    root = tmp_path / "graph"
    root.mkdir()
    (root / "graph.json").write_text(graph("a", a=GENERAL), "utf-8")
    surface = Surface(kind="graph", root=str(root), include=("graph.json",))
    return root, FakeGraphTarget(surface)


class TestFakeGraphTarget:
    async def test_given_an_arm_with_a_cycle_when_built_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        root, target = world(tmp_path)
        cyclic = graph("c", c={"kind": "chain", "steps": ["c"]})
        arm = Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            fingerprint="f",
            files=(FileChange(path="graph.json", content=cyclic),),
        )
        with pytest.raises(ArmRefused, match="a cycle through 'c'"):
            await target.build(root, arm, tmp_path / "v")

    async def test_given_a_case_when_run_then_the_answer_calls_and_trace_are_reported(
        self, tmp_path: Path
    ) -> None:
        root, target = world(tmp_path)
        variant = await target.build(
            root, Arm(id="base", kind="base", fingerprint="f"), tmp_path / "v"
        )
        case = CaseInput(
            case_id="c1",
            prompt="Answer.",
            context=json.dumps({"kind": "general", "parts": ["q"]}),
            workdir=str(tmp_path / "cell"),
        )
        outcome = await target.run_case(variant, case, Limits(timeout_s=1.0))
        assert outcome == RunOutcome(
            output='{"answer": "general:q"}',
            usage=(UsageRow(model="fake-model", input_tokens=1000, output_tokens=100),),
            trace_path=str(tmp_path / "cell" / "trace.jsonl"),
            facts={"model_calls": 1},
        )

    def test_given_target_options_when_created_then_they_are_refused(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(update={"target_options": {"trace": True}})
        with pytest.raises(ClimbRefused, match="unknown target_options for fake_graph: trace"):
            create(climb, PriceTableMeter({}))


class TestFakeGraphTargetContract(TargetContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> TargetKit:
        root, target = world(tmp_path)

        def candidate(content: str) -> Arm:
            return Arm(
                id="e1-a1",
                parent_id="base",
                kind="candidate",
                fingerprint="f",
                files=(FileChange(path="graph.json", content=content),),
            )

        return TargetKit(
            make=lambda: target,
            surface=target.surface(),
            base=root,
            dest=tmp_path / "run" / "variants" / "e1-a1",
            legal=candidate(graph("b", b=REFUND)),
            illegal=candidate(graph("c", c={"kind": "chain", "steps": ["c"]})),
        )
