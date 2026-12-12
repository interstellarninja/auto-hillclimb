"""The two mode ``auto`` examples, from their declarations through the composition root, at no
spend: ``examples/auto_mode`` (the fake target's recursive loop under a depth cap) and
``examples/rlm`` (the rlm target on long-context questions, with a scripted model in both
seats in place of the provider)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.rlm import RlmTarget
from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.loop import NestedReply
from auto_hillclimb.core.types import Manifest, UsageRow
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.workflow import run_workflow

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


class TestAutoModeExample:
    async def test_given_a_depth_cap_when_climbed_then_the_arm_that_fits_under_it_wins(
        self, tmp_path: Path
    ) -> None:
        loaded = load_climb(EXAMPLES / "auto_mode" / "climb.yaml")
        assert loaded.mode == "auto"
        built = compose(loaded)
        terminal = await run_workflow(
            loaded,
            run_dir=tmp_path / "run",
            target=built.target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
            clock=lambda: 0.0,
        )
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")
        ledger = FileLedger(tmp_path / "run")
        cells = {(c.arm_id, c.case_id): c for c in ledger.case_results()}
        assert {k: cells["base", "c1"].facts[k] for k in ("depth", "stopped_at_cap")} == {
            "depth": 2,
            "stopped_at_cap": True,
        }
        assert {k: cells["e1-a1", "c1"].facts[k] for k in ("fan_out", "nested_calls")} == {
            "fan_out": 3,
            "nested_calls": 4,
        }
        assert [r.status for r in ledger.nested(("base", "c1", 0))] == [
            "settled",
            "settled",
            "refused",
        ]
        missed = {s.arm_id: s.note for s in ledger.load_state().selections[0].standings}
        assert "hard threshold missed: fact:stopped_at_cap" in missed["e1-a2"]


def _solver(question: str) -> str:
    """The code a careful root model would write for one of the example's questions."""
    if "passphrase" in question:
        found = "re.search(r'passphrase (\\S+)', context).group(1)"
    elif question.startswith("How many"):
        team, status = re.findall(r"team=(\w+) and status=(\w+)", question)[0]
        found = (
            f"str(sum(1 for l in context.splitlines() if ' team={team} ' in l "
            f"and ' status={status} ' in l))"
        )
    else:
        (team,) = re.findall(r"team=(\w+)", question)
        found = (
            "str(sum(int(re.search(r'amount=(\\d+)', l).group(1)) for l in "
            f"context.splitlines() if ' team={team} ' in l and ' status=closed ' not in l))"
        )
    return f"import json, re\nans = json.dumps({{'answer': {found}}})"


class SolvingModel:
    """Turn 1: look and ask the sub-model about the first lines; turn 2: solve in code;
    turn 3: answer with the variable."""

    def __init__(self) -> None:
        self.turns: dict[str, int] = {}

    async def complete(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
    ) -> NestedReply:
        usage = (UsageRow(model=model, input_tokens=2_000, output_tokens=200),)
        if model == "claude-haiku-5-5":
            return NestedReply(text="a log of teams and amounts", usage=usage)
        question = messages[0]["content"].split("\n\nThe context is")[0]
        turn = (len(messages) + 1) // 2
        replies = {
            1: "```repl\nprint(context[:200])\n"
            "shape = llm_query('What is this? ' + context[:500])\n```",
            2: f"```repl\n{_solver(question)}\nprint(ans)\n```",
        }
        return NestedReply(text=replies.get(turn, "FINAL_VAR(ans)"), usage=usage)


class TestRlmExample:
    async def test_given_the_declaration_when_climbed_offline_then_every_call_is_metered(
        self, tmp_path: Path
    ) -> None:
        loaded = load_climb(EXAMPLES / "rlm" / "climb.yaml")
        built = compose(loaded)
        assert isinstance(built.target, RlmTarget)
        target = RlmTarget(
            loaded.surface,
            built.meter,
            model="claude-sonnet-5-5",
            sub_model="claude-haiku-5-5",
            sandbox="none",
            client=SolvingModel(),
        )
        tighter = "max_iterations: 6\noutput_chars: 4000\nmax_output_tokens: 2000\n"
        proposer = FakeProposer(
            [
                [
                    ScriptedArm(
                        write={"config.yaml": tighter + "exec_timeout_s: 30\n"},
                        manifest=Manifest(changes="fewer turns", provenance="a test"),
                    )
                ]
            ]
        )
        terminal = await run_workflow(
            loaded.model_copy(update={"proposer": "fake", "proposer_options": {}}),
            run_dir=tmp_path / "run",
            target=target,
            benchmark=built.benchmark,
            proposer=proposer,
            meter=built.meter,
            clock=lambda: 0.0,
        )
        assert terminal.kind == "reported"
        ledger = FileLedger(tmp_path / "run")
        cells = ledger.case_results()
        assert {c.reward for c in cells} == {1.0}
        for cell in cells:
            nested = ledger.nested(cell.key)
            assert [(r.call_id, r.depth) for r in nested] == [
                ("1", 1),
                ("1.1", 2),
                ("2", 1),
                ("3", 1),
            ]
            # Four calls of 2,000 input and 200 output tokens: three on the root's price
            # (2 and 10 per million), one on the sub-model's.
            assert cell.agent_cost_usd == round(sum(r.cost_usd for r in nested), 6)
            assert cell.facts["final_given"] is True
        answers = {
            json.loads(line)["id"]: json.loads(line)["metadata"]["expected"]["answer"]
            for line in (EXAMPLES / "rlm" / "cases.jsonl").read_text("utf-8").splitlines()
        }
        assert len(answers) == 6
