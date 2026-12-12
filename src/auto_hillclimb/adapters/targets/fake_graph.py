"""A deterministic target whose harness is a small workflow graph: one JSON file of data
(``graph.json``), read by a tiny interpreter here. Not a graph engine: it exists so that an arm
can make one topology move and the score really changes.

    {"start": "<node id>", "nodes": {"<id>": {"kind": ..., ...}, ...}}

A node is one of six kinds, each a topology move an arm may make:

    worker        {skill}               answers one part of the case: ``<skill>:<part>``
    chain         {steps: [id, ...]}    runs each step in order (prompt chaining)
    route         {by, branches: {value: id}, default: id}
                                        one call reads the case's ``by`` field and runs the
                                        branch for its value, else ``default`` (routing)
    fan_out       {branches: [id, ...]} static sectioning: branch i answers part i; the parts
                                        are joined in order
    quorum        {voter: id, n}        runs ``voter`` n times on one part and keeps the most
                                        common answer (voting)
    orchestrator  {worker: id}          one planning call, then ``worker`` once per part, as
                                        many as the case has (orchestrator-workers)
    loop          {body: id, max_rounds} runs ``body``; one evaluator call finds the parts
                                        missing or flawed; runs ``body`` again on those, up to
                                        ``max_rounds`` (evaluator-optimizer)

The graph has no cycle: a loop is a ``loop`` node, so every run ends. A case's context is JSON:
``{"kind": ..., "parts": [...], "hard": bool}``. A part's right answer is ``<kind>:<part>``, so
only a worker whose skill is the case's kind gets it right; on a ``hard`` case the first
attempt at each part is flawed (``<skill>:<part>?``) and later ones are not. The answer is
``{"answer": "<part answers joined by commas>"}``. Each worker, router, planner or evaluator
call is one model call, priced as play money, so a bigger topology costs more.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.adapters.common.trace import TRACE_FILE, TraceWriter
from auto_hillclimb.adapters.common.variant import apply_arm
from auto_hillclimb.core.errors import ArmRefused, ClimbRefused, TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    Component,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

__all__ = ["GRAPH_FILE", "FakeGraphTarget", "Graph", "create", "load_graph", "run_graph"]

GRAPH_FILE: Final = "graph.json"
#: The play-money model of the fake targets (the meter has a row for it).
_MODEL: Final = "fake-model"
_MAX_CALLS: Final = 1_000


class _Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Worker(_Node):
    kind: Literal["worker"]
    skill: str = Field(min_length=1)


class Chain(_Node):
    kind: Literal["chain"]
    steps: tuple[str, ...] = Field(min_length=1)


class RouteNode(_Node):
    kind: Literal["route"]
    by: str = Field(min_length=1)
    branches: dict[str, str]
    default: str


class FanOut(_Node):
    kind: Literal["fan_out"]
    branches: tuple[str, ...] = Field(min_length=1)


class Quorum(_Node):
    kind: Literal["quorum"]
    voter: str
    n: int = Field(ge=1, le=9)


class Orchestrator(_Node):
    kind: Literal["orchestrator"]
    worker: str


class Loop(_Node):
    kind: Literal["loop"]
    body: str
    max_rounds: int = Field(ge=1, le=9)


Node = Annotated[
    Worker | Chain | RouteNode | FanOut | Quorum | Orchestrator | Loop,
    Field(discriminator="kind"),
]


class Graph(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    start: str
    nodes: dict[str, Node]


def _children(node: Node) -> tuple[str, ...]:
    match node:
        case Worker():
            return ()
        case Chain(steps=steps):
            return steps
        case RouteNode(branches=branches, default=default):
            return (*branches.values(), default)
        case FanOut(branches=branches):
            return branches
        case Quorum(voter=voter):
            return (voter,)
        case Orchestrator(worker=worker):
            return (worker,)
        case Loop(body=body):
            return (body,)


def load_graph(text: str) -> Graph:
    """A graph, checked: every node it names exists and no node reaches itself. Raises
    ValueError saying what is wrong."""
    try:
        graph = Graph.model_validate_json(text)
    except ValidationError as exc:
        raise ValueError(f"{GRAPH_FILE} is not a graph: {exc.errors()[0]['msg']}") from exc
    if graph.start not in graph.nodes:
        raise ValueError(f"{GRAPH_FILE}: the start node {graph.start!r} does not exist")
    for node_id, node in graph.nodes.items():
        missing = [child for child in _children(node) if child not in graph.nodes]
        if missing:
            raise ValueError(f"{GRAPH_FILE}: node {node_id!r} names no such node {missing[0]!r}")

    def visit(node_id: str, path: tuple[str, ...]) -> None:
        if node_id in path:
            raise ValueError(f"{GRAPH_FILE}: a cycle through {node_id!r}; use a loop node")
        for child in _children(graph.nodes[node_id]):
            visit(child, (*path, node_id))

    visit(graph.start, ())
    return graph


class _Run:
    """One case through one graph: the draft answer, the attempts per part, the calls."""

    def __init__(self, graph: Graph, case: Mapping[str, object], trace: TraceWriter) -> None:
        self.graph = graph
        self.kind = str(case.get("kind", ""))
        parts = case.get("parts")
        self.parts = [str(p) for p in parts] if isinstance(parts, list) else ["answer"]
        self.hard = case.get("hard") is True
        self.draft: dict[str, str] = {}
        self.attempts: Counter[str] = Counter()
        self.calls = 0
        self._trace = trace
        self._case = case

    def _call(self, node_id: str, what: str) -> None:
        self.calls += 1
        if self.calls > _MAX_CALLS:
            raise TargetError(f"the graph made more than {_MAX_CALLS} calls on one case")
        self._trace.write("call", {"model": _MODEL, "node": node_id, "role": what})

    def _next_part(self, focus: str | None) -> str | None:
        if focus is not None:
            return focus
        return next((p for p in self.parts if p not in self.draft), None)

    def run(self, node_id: str, focus: str | None = None) -> None:
        node = self.graph.nodes[node_id]
        self._trace.write("node", {"id": node_id, "kind": node.kind})
        match node:
            case Worker(skill=skill):
                part = self._next_part(focus)
                if part is None:
                    return
                self._call(node_id, "worker")
                flawed = self.hard and self.attempts[part] == 0
                self.attempts[part] += 1
                self.draft[part] = f"{skill}:{part}{'?' if flawed else ''}"
            case Chain(steps=steps):
                for step in steps:
                    self.run(step, focus)
            case RouteNode(by=by, branches=branches, default=default):
                self._call(node_id, "router")
                self.run(branches.get(str(self._case.get(by, "")), default), focus)
            case FanOut(branches=branches):
                for index, branch in enumerate(branches):
                    if index < len(self.parts):
                        self.run(branch, self.parts[index])
            case Quorum(voter=voter, n=n):
                part = self._next_part(focus)
                if part is None:
                    return
                votes: list[str] = []
                for _ in range(n):
                    self.draft.pop(part, None)
                    self.run(voter, part)
                    if part in self.draft:
                        votes.append(self.draft[part])
                if votes:
                    self.draft[part] = Counter(votes).most_common(1)[0][0]
            case Orchestrator(worker=worker):
                self._call(node_id, "planner")
                for part in self.parts:
                    self.run(worker, part)
            case Loop(body=body, max_rounds=rounds):
                for _ in range(rounds):
                    self.run(body, focus)
                    self._call(node_id, "evaluator")
                    bad = [
                        p
                        for p in ([focus] if focus else self.parts)
                        if p not in self.draft or self.draft[p].endswith("?")
                    ]
                    if not bad:
                        return
                    for part in bad:
                        self.draft.pop(part, None)

    def answer(self) -> str:
        return ",".join(self.draft.get(part, "") for part in self.parts)


def run_graph(graph: Graph, case: Mapping[str, object], trace: TraceWriter) -> tuple[str, int]:
    """The answer of ``graph`` on one case and how many model calls it made."""
    run = _Run(graph, case, trace)
    run.run(graph.start)
    return run.answer(), run.calls


class FakeGraphTarget:
    def __init__(self, surface: Surface) -> None:
        self._surface = surface

    def surface(self) -> Surface:
        return self._surface

    def components(self) -> tuple[Component, ...]:
        """One piece: the graph, on the ``control`` axis. A topology move can add model calls
        (a quorum, a loop), so its cost class says so."""
        return (
            Component(name="graph", axis="control", include=(GRAPH_FILE,), cost_class="adds_calls"),
        )

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        apply_arm(base, arm, dest)
        graph = dest / GRAPH_FILE
        if not graph.is_file():
            raise ArmRefused(f"arm {arm.id} leaves no {GRAPH_FILE}")
        try:
            load_graph(graph.read_text("utf-8"))
        except ValueError as exc:
            raise ArmRefused(str(exc)) from exc
        return Variant(arm_id=arm.id, root=str(dest))

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        graph = load_graph((Path(variant.root) / GRAPH_FILE).read_text("utf-8"))
        try:
            facts = json.loads(case.context or "{}")
        except ValueError as exc:
            raise TargetError(f"case {case.case_id}: the context is not JSON") from exc
        if not isinstance(facts, dict):
            raise TargetError(f"case {case.case_id}: the context is not a JSON object")
        trace = TraceWriter(Path(case.workdir) / TRACE_FILE, ())
        try:
            answer, calls = run_graph(graph, facts, trace)
            output = json.dumps({"answer": answer})
            trace.write("result", {"text": output})
        finally:
            trace.close()
        return RunOutcome(
            output=output,
            usage=(UsageRow(model=_MODEL, input_tokens=1_000 * calls, output_tokens=100 * calls),),
            trace_path=str(trace.path),
            facts={"model_calls": calls},
        )

    async def close(self, variant: Variant) -> None:
        return None


def create(climb: Climb, meter: Meter) -> FakeGraphTarget:
    """``target: fake_graph``; it takes no options."""
    refuse_unknown(climb.target_options, (), "target_options", "fake_graph")
    if GRAPH_FILE not in climb.surface.include:
        raise ClimbRefused(f"the fake_graph surface includes {GRAPH_FILE}")
    return FakeGraphTarget(climb.surface)
