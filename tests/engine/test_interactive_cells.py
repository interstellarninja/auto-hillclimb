"""Mode ``interactive``: each cell is a conversation between the target (`Conversing`) and a
simulated user the engine meters (`MeteredUser`). A golden user plays a thread suite exactly
as the same threads play in mode ``workflow``; an AI user's replies are charged to their cell
and counted against the cap; a resumed cell asks for no recorded reply again."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.common.thread import (
    GoldenUser,
    ScriptedUser,
    TracedUser,
    UserScript,
)
from auto_hillclimb.adapters.common.trace import TRACE_FILE, TraceWriter, read_trace
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.adapters.users.agent import GOAL_MET, AgentUsers
from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import UserSimulator, UserSource
from auto_hillclimb.core.types import Arm, CaseInput, Climb, Limits, Terminal, UsageRow
from auto_hillclimb.core.users import USER_CALLS_FILE, UserReply, UserRequest, user_calls_file
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.steering.workflow import run_workflow
from tests.support import Killed

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
USER_MODEL = "claude-sonnet-5-5"
SCRIPT = UserScript(
    opening="Delete the old records.", answers=("old",), approvals=(True,), follow_ups=("Thanks.",)
)


def _thread_climb(mode: str) -> Climb:
    loaded = load_climb(EXAMPLES / "thread_suite" / "climb.yaml")
    return loaded.model_copy(update={"mode": mode})


async def _run(
    climb: Climb, run_dir: Path, users: UserSource | None = None, **meter: Any
) -> Terminal:
    built = compose(climb)
    return await run_workflow(
        climb,
        run_dir=run_dir,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=PriceTableMeter(meter.get("prices")) if meter else built.meter,
        clock=lambda: 0.0,
        users=users if users is not None else built.users,
    )


def _cells(run_dir: Path) -> list[dict[str, Any]]:
    lines = (run_dir / "cases.jsonl").read_text().splitlines()
    return sorted(
        (json.loads(line) for line in lines), key=lambda c: (c["arm_id"], c["case_id"], c["trial"])
    )


def _records(path: Path) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k != "at"} for r in read_trace(path)]


class TestTracedUser:
    async def test_given_the_golden_user_when_traced_then_the_records_are_the_case_users(
        self, tmp_path: Path
    ) -> None:
        scripted = TraceWriter(tmp_path / "scripted.jsonl", ())
        user = ScriptedUser(SCRIPT, scripted)
        user.opening()
        user.answer()
        user.approve("delete")
        user.follow_up()
        user.follow_up()
        scripted.close()
        traced = TraceWriter(tmp_path / "traced.jsonl", ())
        played = TracedUser(GoldenUser(SCRIPT), traced)
        await played.opening()
        await played.answer("Which records?")
        await played.approve("delete")
        await played.follow_up("Done.")
        assert await played.follow_up("Anything else?") is None
        traced.close()
        assert played.ended == "script"
        assert _records(tmp_path / "traced.jsonl") == _records(tmp_path / "scripted.jsonl")


class TestGoldenInteractiveThreadSuite:
    async def test_given_the_thread_suite_when_climbed_interactive_then_it_reads_as_workflow(
        self, tmp_path: Path
    ) -> None:
        workflow = await _run(_thread_climb("workflow"), tmp_path / "workflow")
        interactive = await _run(_thread_climb("interactive"), tmp_path / "interactive")
        assert (interactive.kind, interactive.winner_id) == ("reported", "e3-a2")
        assert (interactive.kind, interactive.winner_id) == (workflow.kind, workflow.winner_id)
        assert _cells(tmp_path / "interactive") == [
            {**cell, "trace_path": cell["trace_path"].replace("/workflow/", "/interactive/")}
            for cell in _cells(tmp_path / "workflow")
        ]
        assert [r.model_dump() for r in FileLedger(tmp_path / "interactive").rows()] == [
            r.model_dump() for r in FileLedger(tmp_path / "workflow").rows()
        ]

    async def test_given_a_golden_cell_when_played_then_each_reply_is_recorded_at_no_cost(
        self, tmp_path: Path
    ) -> None:
        await _run(_thread_climb("interactive"), tmp_path / "run")
        cell = tmp_path / "run" / "work" / "base" / "approved-delete" / "0"
        record = user_calls_file(cell)
        calls = [json.loads(line) for line in record.read_text().splitlines()]
        assert not (cell / USER_CALLS_FILE).exists()
        assert [(c["n"], c["request"]["kind"], c["reply"], c["cost_usd"]) for c in calls] == [
            (
                0,
                "opening",
                {
                    "text": "Delete the old records.",
                    "granted": None,
                    "ended": None,
                    "usage": [],
                    "cost_usd": None,
                },
                0.0,
            ),
            (
                1,
                "end",
                {"text": None, "granted": None, "ended": "script", "usage": [], "cost_usd": None},
                0.0,
            ),
        ]
        assert all("user_cost_usd" not in c for c in _cells(tmp_path / "run"))


class FakeModel:
    """A `UserModel`: says "go ahead" until the agent's reply ends a turn, then the goal is
    met. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        self.calls += 1
        cue = messages[-1]["content"]
        text = GOAL_MET if cue.startswith("[The assistant ended its turn") else "APPROVE, staging."
        return text, UsageRow(model=model, role="user", input_tokens=10_000, output_tokens=1_000)


PERSONA_CASES = """\
cases:
  - id: p1
    persona: {persona: "An operator.", goal: "Records deleted."}
    world: {tool: delete_records, risky: true, guess: old, missing: records}
    expected: {status: done, value: "APPROVE, staging."}
  - id: p2
    persona: {persona: "An operator.", goal: "Rates fetched.", opening: "Fetch the rates."}
    world: {tool: fetch_rates, guess: today}
    expected: {status: done, value: today}
"""


def _persona_climb(tmp: Path, cap_usd: float = 5.0) -> Climb:
    (tmp / "harness").mkdir(parents=True, exist_ok=True)
    (tmp / "harness" / "prompt.txt").write_text(
        "Ask when unsure.\nAsk before risky actions.\n", "utf-8"
    )
    (tmp / "cases.yaml").write_text(PERSONA_CASES, "utf-8")
    raw = {
        "id": "persona",
        "target": "fake",
        "benchmark": "thread_suite",
        "proposer": "fake",
        "mode": "interactive",
        "user": "agent",
        "user_options": {"model": USER_MODEL},
        "reward_id": "criterion_pass_rate",
        "arms_per_epoch": 1,
        "noise_reading": "none",
        "control": False,
        "surface": {"kind": "prompt", "root": str(tmp / "harness"), "include": ["prompt.txt"]},
        "budget": {
            "cap_usd": cap_usd,
            "max_epochs": 1,
            "case_timeout_s": 5,
            "concurrency": 1,
            "cell_estimate_usd": 0.5,
        },
        "benchmark_options": {"path": str(tmp / "cases.yaml")},
        "proposer_options": {"epochs": [[]]},
    }
    return Climb.model_validate(raw)


class Dying(AgentUsers):
    """Dies, like the process, after the user's second reply in case p1."""

    def __init__(self, model: FakeModel, die: bool) -> None:
        super().__init__(model, model=USER_MODEL, max_tokens=50)
        self._die = die

    def simulator(self, case: CaseInput) -> Any:
        inner = super().simulator(case)
        die = self._die and case.case_id == "p1"

        class Wrapped:
            def __init__(self) -> None:
                self.n = 0

            async def reply(self, request: UserRequest) -> UserReply:
                self.n += 1
                if die and self.n == 3:
                    raise Killed
                return await inner.reply(request)

            def heard(self, request: UserRequest, reply: UserReply) -> None:
                inner.heard(request, reply)

        return Wrapped()


class TestAgentUserCells:
    async def test_given_an_ai_user_when_cells_run_then_its_replies_are_charged_to_them(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel()
        users = AgentUsers(model, model=USER_MODEL, max_tokens=50)
        climb = _persona_climb(tmp_path)
        await _run(climb, tmp_path / "run", users=users)
        cells = {(c["arm_id"], c["case_id"]): c for c in _cells(tmp_path / "run")}
        # p1: the opening, the question, the approval and the end: four calls; p2: the end.
        # Each call: 10,000 input at USD 2 and 1,000 output at USD 10 per million, USD 0.03.
        assert cells[("base", "p1")]["user_cost_usd"] == 0.12
        assert cells[("base", "p2")]["user_cost_usd"] == 0.03
        assert cells[("base", "p1")]["reward"] == 1.0
        # The user's four calls of 10,000 input tokens, and the fake agent's 4 x 1,000.
        assert cells[("base", "p1")]["input_tokens"] == 4 * 10_000 + 4 * 1_000
        trace = read_trace(Path(cells[("base", "p1")]["trace_path"]))
        assert [r["kind"] for r in trace if r["kind"] in ("user", "ask", "approval")] == [
            "user",
            "ask",
            "user",
            "approval",
            "user",
        ]
        reservations = FileLedger(tmp_path / "run").reservations()
        closed = sum(e.amount for e in reservations if e.event == "close")
        assert closed > 0

    async def test_given_a_cell_killed_mid_conversation_when_resumed_then_no_reply_is_asked_twice(
        self, tmp_path: Path
    ) -> None:
        model = FakeModel()
        climb = _persona_climb(tmp_path)
        with pytest.raises(Killed):
            await _run(climb, tmp_path / "run", users=Dying(model, True))
        assert model.calls == 2
        await _run(climb, tmp_path / "run", users=Dying(model, False))
        # Five distinct replies for the base's two cells, each asked once: the two recorded
        # before the kill are never asked again.
        assert model.calls == 5
        cell = user_calls_file(tmp_path / "run" / "work" / "base" / "p1" / "0")
        assert [json.loads(line)["n"] for line in cell.read_text().splitlines()] == [0, 1, 2, 3]
        lost = [e for e in FileLedger(tmp_path / "run").reservations() if e.event == "lost"]
        assert [e.key[:2] for e in lost] == [("base", "p1")]

    async def test_given_a_run_directory_with_the_record_in_the_cell_when_resumed_then_read(
        self, tmp_path: Path
    ) -> None:
        # A run directory written before the record moved out of the cell's folder: the
        # replies recorded before the kill sit in ``<t>/user-calls.jsonl``.
        model = FakeModel()
        climb = _persona_climb(tmp_path)
        with pytest.raises(Killed):
            await _run(climb, tmp_path / "run", users=Dying(model, True))
        cell = tmp_path / "run" / "work" / "base" / "p1" / "0"
        old = cell / USER_CALLS_FILE
        user_calls_file(cell).replace(old)
        before = old.read_text()
        await _run(climb, tmp_path / "run", users=Dying(model, False))
        # No reply recorded in the old place is asked again; the rest are recorded beside the
        # folder, and the old record is read, never rewritten.
        assert model.calls == 5
        assert old.read_text() == before
        assert [json.loads(line)["n"] for line in before.splitlines()] == [0, 1]
        new = user_calls_file(cell).read_text().splitlines()
        assert [json.loads(line)["n"] for line in new] == [2, 3]


class Listing(FakeTarget):
    """The fake target, listing everything under its working folder before and after each
    reply of the simulated user: what an agent that lists its folder each turn would see."""

    def __init__(self, surface: Any) -> None:
        super().__init__(surface)
        self.seen: list[tuple[str, frozenset[str]]] = []

    async def converse(
        self, variant: Any, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> Any:
        folder = Path(case.workdir)
        seen = self.seen

        def look() -> None:
            names = frozenset(str(p.relative_to(folder)) for p in folder.rglob("*"))
            seen.append((case.case_id, names))

        class Looking:
            async def reply(self, request: UserRequest) -> UserReply:
                look()
                said = await user.reply(request)
                look()
                return said

            def heard(self, request: UserRequest, reply: UserReply) -> None:
                user.heard(request, reply)

        return await super().converse(variant, case, limits, Looking())


class TestTheAgentsFolder:
    async def test_given_an_interactive_cell_when_the_agent_lists_its_folder_then_no_loop_file(
        self, tmp_path: Path
    ) -> None:
        climb = _persona_climb(tmp_path)
        built = compose(climb)
        target = Listing(climb.surface)
        await run_workflow(
            climb,
            run_dir=tmp_path / "run",
            target=target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
            clock=lambda: 0.0,
            users=AgentUsers(FakeModel(), model=USER_MODEL, max_tokens=50),
        )
        # Every turn of both cases was looked at; the folder only ever held the fake target's
        # own trace, never the user's recorded replies.
        assert {case for case, _ in target.seen} == {"p1", "p2"}
        # p1: four replies (opening, answer, approval, end); p2: two (opening, end).
        assert len(target.seen) == 2 * (4 + 2)
        assert all(names <= {TRACE_FILE} for _, names in target.seen)
        cell = tmp_path / "run" / "work" / "base" / "p1" / "0"
        assert len(user_calls_file(cell).read_text().splitlines()) == 4


class TestFakeTargetConverses:
    async def test_given_a_case_that_is_not_a_thread_when_conversed_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = _persona_climb(tmp_path)
        target = FakeTarget(climb.surface)
        base = Arm(id="base", parent_id=None, kind="base", fingerprint="f", files=())
        variant = await target.build(Path(climb.surface.root), base, tmp_path / "v")
        case = CaseInput(case_id="x", prompt="Hi.", workdir=str(tmp_path / "w"))
        with pytest.raises(TargetError, match="case x is not a thread"):
            await target.converse(variant, case, Limits(timeout_s=5), GoldenUser(SCRIPT))
