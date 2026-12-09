"""The Claude Code proposer against a stand-in ``claude`` executable: no network, no spend."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.proposers.claude_code import (
    PROMPT_PATH,
    SESSION_FILE,
    ClaudeCodeProposer,
    create,
)
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.types import (
    LedgerRow,
    ProposerBrief,
    ProposerResult,
    Terminal,
    UsageRow,
)
from auto_hillclimb.services.ledger import FileLedger
from tests.support import HARNESS, make_climb, run_climb

#: Plays Claude Code. FAKE_CLAUDE_MODE picks what it does; what it was given lands in
#: ``called.json`` beside it.
FAKE = r"""
import json, os, pathlib, sys, time

here = pathlib.Path(__file__).parent
mode = os.environ.get("FAKE_CLAUDE_MODE", "arms")
(here / "called.json").write_text(json.dumps({
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "stdin": sys.stdin.read(),
    "has_key": "ANTHROPIC_API_KEY" in os.environ,
    "pid": os.getpid(),
}))

def manifest(slot, changes):
    pathlib.Path(f"arms/{slot}/manifest.json").write_text(
        json.dumps({"changes": changes, "provenance": "judge feedback on two criteria"}))

def result(cost, **more):
    usage = {"claude-sonnet-5-5": {"inputTokens": 12, "outputTokens": 340,
             "cacheReadInputTokens": 9000, "cacheCreationInputTokens": 700, "costUSD": cost}}
    return {"type": "result", "subtype": "success", "is_error": False, "result": "done",
            "total_cost_usd": cost, "modelUsage": usage, **more}

session = [{"type": "system", "subtype": "init", "tools": ["Read", "Edit", "Write"]},
           {"type": "assistant", "message": {"content": [{"type": "text", "text": "editing"}]}}]
if mode == "arms":
    with open("arms/a1/tree/prompt.txt", "a") as handle:
        handle.write("Cite sources.\n")
    manifest("a1", "Ask for citations")
    pathlib.Path("arms/a2/tree/scorer.py").write_text("PASS = True\n")
    manifest("a2", "Edit the scorer")
    print(json.dumps([*session, result(0.42)]))
elif mode == "budget":
    with open("arms/a1/tree/prompt.txt", "a") as handle:
        handle.write("Half an idea")
    print(json.dumps([*session, result(1.03, subtype="error_max_budget_usd", is_error=True,
                                       result=None, errors=["Reached maximum budget ($1)"])]))
    sys.exit(1)
elif mode == "nothing":
    print(json.dumps([*session, result(0.1)]))
elif mode == "single":
    manifest("a1", "A manifest and no change")
    print(json.dumps(result(0.05)))
elif mode == "garbage":
    print("Error: not logged in", file=sys.stderr)
    print("this is not json")
    sys.exit(2)
elif mode == "hang":
    time.sleep(60)
"""

BRIEF = ProposerBrief(
    climb_id="c",
    round=1,
    parent_id="base",
    slots=("a1", "a2"),
    reward_id="criterion_pass_rate",
    noise_floor=0.0204,
    max_files_changed=1,
    include=("prompt.txt",),
    max_cost_usd=1.0,
)


def fake_claude(tmp_path: Path) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    path = folder / "claude"
    path.write_text(f"#!{sys.executable}\n{FAKE}", "utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def proposer(tmp_path: Path, mode: str = "arms", timeout_s: float = 30.0) -> ClaudeCodeProposer:
    environ = {**os.environ, "FAKE_CLAUDE_MODE": mode, "ANTHROPIC_API_KEY": "sk-not-for-the-child"}
    return ClaudeCodeProposer(
        executable=str(fake_claude(tmp_path)), model="sonnet", environ=environ, timeout_s=timeout_s
    )


def workcopy(tmp_path: Path) -> Path:
    root = tmp_path / "copy"
    for slot in BRIEF.slots:
        (root / "arms" / slot / "tree").mkdir(parents=True)
        (root / "arms" / slot / "tree" / "prompt.txt").write_text(HARNESS, "utf-8")
    return root


def called(tmp_path: Path) -> dict[str, object]:
    record: dict[str, object] = json.loads((tmp_path / "bin" / "called.json").read_text("utf-8"))
    return record


def round_one(ledger: FileLedger) -> list[LedgerRow]:
    return [row for row in ledger.rows() if row.round == 1 and row.stage != "finalise"]


def alive(pid: object) -> bool:
    assert isinstance(pid, int)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class TestClaudeCodeCommand:
    def test_given_a_brief_when_the_command_is_built_then_it_is_the_isolated_headless_call(
        self,
    ) -> None:
        argv = ClaudeCodeProposer(model="sonnet", max_budget_usd=1.0).command(BRIEF)
        assert argv == [
            "claude",
            "-p",
            "--output-format",
            "json",
            "--verbose",
            "--model",
            "sonnet",
            "--tools",
            "Read,Glob,Grep,Edit,Write",
            "--permission-mode",
            "acceptEdits",
            "--permission-prompts",
            "none",
            "--restricted",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--max-budget-usd",
            "1.00",
            "--no-session-persistence",
        ]

    def test_given_less_reserved_than_its_own_cap_when_built_then_the_lower_budget_is_passed(
        self,
    ) -> None:
        tight = BRIEF.model_copy(update={"max_cost_usd": 0.4})
        assert ClaudeCodeProposer(max_budget_usd=1.0).command(tight)[-2] == "0.40"
        assert ClaudeCodeProposer(max_budget_usd=0.25).command(BRIEF)[-2] == "0.25"
        assert "--model" not in ClaudeCodeProposer().command(BRIEF)

    def test_given_the_prompt_file_when_filled_then_it_states_the_round_and_leaves_no_blank(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(BRIEF, 2)
        assert "This is round 1. Propose 2 arms." in prompt
        assert "The slots are: `a1`, `a2`." in prompt
        assert "The files you may change are: `prompt.txt`." in prompt
        assert "The noise reading of this climb is 0.0204" in prompt
        assert "a budget of about 1.00 US dollars" in prompt
        assert "$" not in prompt
        assert PROMPT_PATH.name == "propose.md"

    def test_given_no_noise_reading_when_the_prompt_is_filled_then_it_says_not_measured(
        self,
    ) -> None:
        brief = BRIEF.model_copy(update={"noise_floor": None})
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(brief, 1)
        assert "The noise reading of this climb is not measured in this climb (" in prompt
        assert "0.0204" not in prompt


class TestClaudeCodePropose:
    async def test_given_a_session_that_writes_two_arms_when_proposed_then_both_slots_come_back(
        self, tmp_path: Path
    ) -> None:
        copy = workcopy(tmp_path)
        result = await proposer(tmp_path).propose(copy, BRIEF, 2)
        assert result == ProposerResult(
            slots=("a1", "a2"),
            usage=(
                UsageRow(
                    model="claude-sonnet-5-5",
                    role="proposer",
                    input_tokens=12,
                    output_tokens=340,
                    cached_input_tokens=9000,
                    cache_write_tokens=700,
                ),
            ),
            cost_usd=0.42,
            session_path=str(copy / SESSION_FILE),
        )
        session = (copy / SESSION_FILE).read_text("utf-8").splitlines()
        assert [json.loads(line)["type"] for line in session] == ["system", "assistant", "result"]

    async def test_given_the_climbs_key_in_the_environment_when_run_then_the_child_never_has_it(
        self, tmp_path: Path
    ) -> None:
        copy = workcopy(tmp_path)
        engine = proposer(tmp_path)
        await engine.propose(copy, BRIEF, 2)
        record = called(tmp_path)
        assert record["has_key"] is False
        assert record["cwd"] == str(copy.resolve())
        assert record["argv"] == engine.command(BRIEF)[1:]
        assert record["stdin"] == engine.prompt(BRIEF, 2)

    async def test_given_a_single_json_result_when_proposed_then_it_is_read_like_a_session(
        self, tmp_path: Path
    ) -> None:
        copy = workcopy(tmp_path)
        result = await proposer(tmp_path, "single").propose(copy, BRIEF, 2)
        assert (result.slots, result.cost_usd) == (("a1",), 0.05)
        assert len((copy / SESSION_FILE).read_text("utf-8").splitlines()) == 1

    async def test_given_a_call_that_passes_its_budget_when_proposed_then_its_cost_is_returned(
        self, tmp_path: Path
    ) -> None:
        result = await proposer(tmp_path, "budget").propose(workcopy(tmp_path), BRIEF, 2)
        assert (result.slots, result.cost_usd) == ((), 1.03)

    async def test_given_output_that_is_not_json_when_proposed_then_it_is_a_proposer_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ProposerError, match=r"no JSON result.*Error: not logged in"):
            await proposer(tmp_path, "garbage").propose(workcopy(tmp_path), BRIEF, 2)

    async def test_given_a_missing_executable_when_proposed_then_it_is_a_proposer_error(
        self, tmp_path: Path
    ) -> None:
        engine = ClaudeCodeProposer(executable=str(tmp_path / "no-such-claude"))
        with pytest.raises(ProposerError, match="could not start"):
            await engine.propose(workcopy(tmp_path), BRIEF, 2)

    async def test_given_a_session_that_hangs_when_the_timeout_passes_then_its_process_is_gone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The child's id is taken from the call that starts it, not from a file the child
        # writes: on a busy machine the timeout can pass before its interpreter has started.
        started: list[int] = []
        start = asyncio.create_subprocess_exec

        async def recording(*argv: str, **options: Any) -> asyncio.subprocess.Process:
            process = await start(*argv, **options)
            started.append(process.pid)
            return process

        monkeypatch.setattr(asyncio, "create_subprocess_exec", recording)
        engine = proposer(tmp_path, "hang", timeout_s=1.0)
        with pytest.raises(ProposerError, match=r"no result from .* within 1s"):
            await engine.propose(workcopy(tmp_path), BRIEF, 2)
        assert [alive(pid) for pid in started] == [False]


class TestClaudeCodeInAClimb:
    async def test_given_two_proposed_arms_when_the_climb_runs_then_the_engine_diffs_and_checks(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1, arms_per_round=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path))
        ledger = FileLedger(run)
        assert terminal == Terminal(
            kind="reported", reason="a winner cleared the noise reading", winner_id="r1-a1"
        )
        rows = {row.arm_id: row for row in round_one(ledger)}
        assert [(r.arm_id, r.stage, r.status, r.reason) for r in rows.values()] == [
            ("r1-proposer", "propose", "proposed", ""),
            ("r1-a2", "check", "refused", "outside the surface: scorer.py"),
            ("r1-control", "full", "scored", ""),
            ("r1-a1", "full", "scored", ""),
        ]
        assert (rows["r1-proposer"].cost_usd, rows["r1-proposer"].changes) == (
            0.42,
            "2 arm(s) proposed",
        )
        assert (rows["r1-a1"].changes, rows["r1-a1"].provenance) == (
            "Ask for citations",
            "judge feedback on two criteria",
        )
        assert (run / "arms" / "r1-a1" / "patch.diff").read_text("utf-8") == (
            "--- a/prompt.txt\n+++ b/prompt.txt\n@@ -1 +1,2 @@\n"
            " Answer the question that is asked.\n+Cite sources.\n"
        )
        assert ledger.load_state().proposals[0].cost_usd == 0.42
        for kept in ("arms/r1-a1", "arms/r1-a2", "proposals/round-1"):
            lines = (run / kept / "session.jsonl").read_text("utf-8").splitlines()
            assert json.loads(lines[-1])["total_cost_usd"] == 0.42

    async def test_given_a_proposer_that_passes_its_budget_when_the_climb_runs_then_it_still_ends(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1, arms_per_round=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "budget"))
        rows = round_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status, r.reason, r.cost_usd) for r in rows] == [
            ("r1-proposer", "proposed", "", 1.03),
            ("r1-a1", "refused", "no manifest", 0.0),
        ]
        assert (run / "proposals" / "round-1" / "session.jsonl").is_file()

    async def test_given_a_proposer_that_returns_nothing_when_the_climb_runs_then_it_still_ends(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1, arms_per_round=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "nothing"))
        rows = round_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status, r.changes, r.cost_usd) for r in rows] == [
            ("r1-proposer", "proposed", "0 arm(s) proposed", 0.1)
        ]

    async def test_given_a_proposer_that_cannot_be_read_when_the_climb_runs_then_the_row_says_so(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1, arms_per_round=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "garbage"))
        rows = round_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status) for r in rows] == [("r1-proposer", "crashed")]
        assert rows[0].reason.startswith("ProposerError: ")


class TestClaudeCodeBrief:
    def test_given_a_climbs_own_brief_when_created_then_it_is_the_prompt(
        self, tmp_path: Path
    ) -> None:
        brief_path = tmp_path / "brief.md"
        brief_path.write_text("Round $round: write $n arms into $slots.\n", "utf-8")
        climb = make_climb(tmp_path).model_copy(
            update={"proposer_options": {"prompt_path": str(brief_path), "max_budget_usd": 1.0}}
        )
        made = create(climb, None)  # type: ignore[arg-type]
        brief = ProposerBrief(
            climb_id="c",
            round=2,
            parent_id="base",
            slots=("a1", "a2"),
            reward_id="criterion_pass_rate",
            noise_floor=None,
            max_files_changed=1,
            include=("prompt.txt",),
        )
        assert made.prompt(brief, 2) == "Round 2: write 2 arms into `a1`, `a2`.\n"

    def test_given_a_brief_that_is_not_there_when_created_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"proposer_options": {"prompt_path": str(tmp_path / "missing.md")}}
        )
        with pytest.raises(ClimbRefused, match="prompt_path is not a file"):
            create(climb, None)  # type: ignore[arg-type]


class TestClaudeCodeBudget:
    def test_given_no_cap_and_no_estimate_when_created_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        with pytest.raises(ClimbRefused, match="a proposer call would be capped at 0 USD"):
            create(climb, None)  # type: ignore[arg-type]

    def test_given_only_the_estimate_when_created_then_it_is_the_calls_cap(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        budget = climb.budget.model_copy(update={"proposer_estimate_usd": 0.5})
        made = create(climb.model_copy(update={"budget": budget}), None)  # type: ignore[arg-type]
        assert made._budget(BRIEF_NO_CAP) == 0.5

    def test_given_only_its_own_cap_when_created_then_it_is_the_calls_cap(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"proposer_options": {"max_budget_usd": 0.75}}
        )
        made = create(climb, None)  # type: ignore[arg-type]
        assert made._budget(BRIEF_NO_CAP) == 0.75


BRIEF_NO_CAP = ProposerBrief(
    climb_id="c",
    round=1,
    parent_id="base",
    slots=("a1",),
    reward_id="criterion_pass_rate",
    noise_floor=None,
    max_files_changed=1,
    include=("prompt.txt",),
)
