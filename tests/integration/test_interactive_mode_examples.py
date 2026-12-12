"""The run-mode examples at no spend: ``examples/interactive_mode`` (the thread suite played as
conversations with the golden user, and an AI user played by a fake model client) and
``examples/interactive_mode_hermes`` (declared, not run)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from auto_hillclimb.adapters.users.agent import GOAL_MET
from auto_hillclimb.adapters.users.agent import create as agent_users
from auto_hillclimb.api.compose import compose, compose_benchmark, load_climb
from auto_hillclimb.core.types import Climb, Terminal, UsageRow
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.workflow import run_workflow

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


async def climb(loaded: Climb, run_dir: Path, **given: object) -> Terminal:
    built = compose(loaded)
    adapters = {**built.adapters(), **given}
    return await run_workflow(loaded, run_dir=run_dir, clock=lambda: 0.0, **adapters)  # type: ignore[arg-type]


class Persona:
    """A `UserModel` standing in for the provider: answers a question with "staging",
    approves, and says the goal is met when the agent ends its turn."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(
        self, *, model: str, system: str, messages: Sequence[Mapping[str, str]], max_tokens: int
    ) -> tuple[str, UsageRow]:
        self.calls += 1
        cue = messages[-1]["content"]
        text = (
            "staging"
            if cue.startswith("[The assistant asked")
            else "APPROVE"
            if cue.startswith("[The assistant asks your approval")
            else GOAL_MET
            if cue.startswith("[The assistant ended")
            else "Purge the cache, please."
        )
        return text, UsageRow(model=model, role="user", input_tokens=400, output_tokens=20)


class TestInteractiveModeExample:
    async def test_given_the_golden_user_when_climbed_then_it_reads_as_the_thread_suite(
        self, tmp_path: Path
    ) -> None:
        terminal = await climb(
            load_climb(EXAMPLES / "interactive_mode" / "climb.yaml"), tmp_path / "run"
        )
        workflow = await climb(
            load_climb(EXAMPLES / "thread_suite" / "climb.yaml"), tmp_path / "wf"
        )
        state = FileLedger(tmp_path / "run").load_state()
        assert (terminal.kind, terminal.winner_id) == ("reported", "e3-a2")
        assert [s.winner_id for s in state.selections] == ["e1-a2", "e2-a2", "e3-a2"]
        assert (workflow.kind, workflow.winner_id) == (terminal.kind, terminal.winner_id)
        calls = tmp_path / "run" / "work" / "base" / "ambiguous-deploy" / "0.user-calls.jsonl"
        assert [json.loads(line)["request"]["kind"] for line in calls.read_text().splitlines()] == [
            "opening",
            "end",
        ]

    async def test_given_an_ai_user_when_climbed_offline_then_its_calls_are_charged_to_cells(
        self, tmp_path: Path
    ) -> None:
        loaded = load_climb(EXAMPLES / "interactive_mode" / "agent_user.yaml")
        built = compose(loaded)
        model = Persona()
        users = agent_users(loaded, built.meter, client=model)
        terminal = await climb(loaded, tmp_path / "run", users=users)
        cells = [
            json.loads(line) for line in (tmp_path / "run" / "cases.jsonl").read_text().splitlines()
        ]
        assert terminal.kind == "reported"
        assert terminal.winner_id == "e1-a2"
        assert all(cell["user_cost_usd"] > 0 for cell in cells)
        spent = sum(c["agent_cost_usd"] + c["judge_cost_usd"] + c["user_cost_usd"] for c in cells)
        assert round(spent, 6) <= loaded.budget.cap_usd
        assert model.calls > 0


class TestInteractiveModeHermesExample:
    def test_given_the_declaration_when_loaded_then_it_is_interactive_with_the_golden_user(
        self,
    ) -> None:
        loaded = load_climb(EXAMPLES / "interactive_mode_hermes" / "climb.yaml")
        assert (loaded.target, loaded.mode, loaded.user) == ("hermes", "interactive", "golden")
        home = EXAMPLES / "interactive_mode_hermes" / "home" / "config.yaml"
        assert "cli: [file, clarify]" in home.read_text("utf-8")

    def test_given_the_declaration_when_its_cells_are_counted_then_they_fit_the_cap(
        self,
    ) -> None:
        loaded = load_climb(EXAMPLES / "interactive_mode_hermes" / "climb.yaml")
        benchmark = compose_benchmark(loaded)
        search = len(benchmark.cases("full"))
        held_out = [c.id for c in benchmark.cases("held_out")]
        assert (search, held_out) == (3, ["which-project", "missing-settings"])
        budget = loaded.budget
        # base, its repeat, the control and one arm per epoch on the search cases; base and
        # the winner on the held-out cases.
        arms = 2 + budget.max_epochs * (1 + loaded.arms_per_epoch)
        cells = (search * arms + len(held_out) * 2) * budget.trials
        planned = cells * budget.cell_estimate_usd + budget.max_epochs * (
            budget.proposer_estimate_usd or 0.0
        )
        assert (cells, round(planned, 2), budget.cap_usd) == (16, 3.7, 4.0)
