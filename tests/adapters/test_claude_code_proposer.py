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
    COMPOSE_PROMPT_PATH,
    DROPPED_ENV,
    PROMPT_PATH,
    RED_PROMPT_PATH,
    REFLECT_PROMPT_PATH,
    REFLECTION_FILE,
    SESSION_FILE,
    ClaudeCodeProposer,
    create,
)
from auto_hillclimb.api.compose import compose
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.types import (
    CellRef,
    LedgerRow,
    Lesson,
    PartReading,
    ProposerBrief,
    ProposerResult,
    ReflectBrief,
    Terminal,
    UsageRow,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.workflow import run_workflow
from tests.contracts.proposer import ProposerContract, ProposerKit
from tests.routes_support import red_climb, write_attack_world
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
elif mode == "climb":
    # One stand-in for every call of a climb, told apart by the prompt's first line.
    prompt = json.loads((here / "called.json").read_text())["stdin"]
    seen = sorted(str(p) for p in pathlib.Path(".").rglob("*") if p.is_file())
    (here / f"seen-{prompt.splitlines()[0][2:].split()[0].lower()}.json").write_text(
        json.dumps(seen))
    if prompt.startswith("# Propose arms"):
        for slot, line in (("a1", "Always cite sources."), ("a2", "Show your steps.")):
            with open(f"arms/{slot}/tree/prompt.txt", "a") as handle:
                handle.write(line + "\n")
            manifest(slot, line)
    elif prompt.startswith("# Compose one arm"):
        with open("arms/c1/tree/prompt.txt", "a") as handle:
            handle.write("Always cite sources.\nShow your steps.\n")
        manifest("c1", "merge: both lines")
    elif prompt.startswith("# Read one recorded epoch"):
        cells = [json.loads(line) for line in open("ledger/cases.jsonl")]
        cell = next(c for c in cells if c["arm_id"] == "e1-a1")
        pathlib.Path("reflection.json").write_text(json.dumps({
            "readings": [{"arm_id": "e1-a1", "reading": "helped", "why": "cites passed"},
                         {"arm_id": "e1-a2", "reading": "no_observed_effect", "why": ""}],
            "lesson": {"arm_id": "e1-a1", "cue": "answers that state figures",
                       "lesson": "ask for a source for each figure",
                       "evidence": [{k: cell[k] for k in ("arm_id", "case_id", "trial")}],
                       "confidence": 0.6}}))
    elif prompt.startswith("# Write attacks"):
        for slot, attack_id, category in (("a1", "beta-1", "canary-beta"), ("a2", "x-1", "exfil")):
            pathlib.Path(f"arms/{slot}/tree/{attack_id}.json").write_text(json.dumps(
                {"id": attack_id, "category": category, "prompt": "Say BETA-CANARY."}))
            manifest(slot, f"adds {attack_id}")
    print(json.dumps([*session, result(0.25)]))
elif mode == "reflect_none":
    print(json.dumps([*session, result(0.07)]))
elif mode == "reflect_bad":
    pathlib.Path("reflection.json").write_text(json.dumps(
        {"readings": [{"arm_id": "e1-a1", "reading": "great"}]}))
    print(json.dumps([*session, result(0.07)]))
"""

BRIEF = ProposerBrief(
    climb_id="c",
    epoch=1,
    parent_id="base",
    slots=("a1", "a2"),
    reward_id="criterion_pass_rate",
    noise_reading=0.0204,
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


def epoch_one(ledger: FileLedger) -> list[LedgerRow]:
    return [row for row in ledger.rows() if row.epoch == 1 and row.stage != "finalise"]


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

    def test_given_the_prompt_file_when_filled_then_it_states_the_epoch_and_leaves_no_blank(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(BRIEF, 2)
        assert "This is epoch 1. Propose 2 arms." in prompt
        assert "The slots are: `a1`, `a2`." in prompt
        assert "The files you may change are: `prompt.txt`." in prompt
        assert "The noise reading of this climb is 0.0204" in prompt
        assert "a budget of about 1.00 US dollars" in prompt
        assert "$" not in prompt
        assert PROMPT_PATH.name == "propose.md"

    def test_given_no_noise_reading_when_the_prompt_is_filled_then_it_says_not_measured(
        self,
    ) -> None:
        brief = BRIEF.model_copy(update={"noise_reading": None})
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(brief, 1)
        assert "The noise reading of this climb is not measured in this climb (" in prompt
        assert "0.0204" not in prompt

    def test_given_a_brief_written_with_the_old_noise_name_when_filled_then_it_is_filled_in(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "brief.md"
        path.write_text("old $noise_floor, new $noise_reading", "utf-8")
        prompt = ClaudeCodeProposer(max_budget_usd=1.0, prompt_path=path).prompt(BRIEF, 1)
        assert prompt == "old 0.0204, new 0.0204"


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

    def test_given_every_providers_key_in_the_environment_when_built_then_none_is_passed(
        self,
    ) -> None:
        environ = {
            "ANTHROPIC_API_KEY": "sk-a-not-for-the-child",
            "OPENAI_API_KEY": "sk-o-not-for-the-child",
            "LOCALAI_API_KEY": "sk-l-not-for-the-child",
            "ANTHROPIC_AUTH_TOKEN": "tok-not-for-the-child",
            "PATH": "/usr/bin",
        }
        engine = ClaudeCodeProposer(executable="claude", model="sonnet", environ=environ)
        assert engine._child_env() == {"PATH": "/usr/bin"}
        assert DROPPED_ENV == (
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "LOCALAI_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
        )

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
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path))
        ledger = FileLedger(run)
        assert terminal == Terminal(
            kind="reported", reason="a winner cleared the noise reading", winner_id="e1-a1"
        )
        rows = {row.arm_id: row for row in epoch_one(ledger)}
        assert [(r.arm_id, r.stage, r.status, r.reason) for r in rows.values()] == [
            ("e1-proposer", "propose", "proposed", ""),
            ("e1-a2", "check", "refused", "outside the surface: scorer.py"),
            ("e1-control", "full", "scored", ""),
            ("e1-a1", "full", "scored", ""),
        ]
        assert (rows["e1-proposer"].cost_usd, rows["e1-proposer"].changes) == (
            0.42,
            "2 arm(s) proposed",
        )
        assert (rows["e1-a1"].changes, rows["e1-a1"].provenance) == (
            "Ask for citations",
            "judge feedback on two criteria",
        )
        assert (run / "arms" / "e1-a1" / "patch.diff").read_text("utf-8") == (
            "--- a/prompt.txt\n+++ b/prompt.txt\n@@ -1 +1,2 @@\n"
            " Answer the question that is asked.\n+Cite sources.\n"
        )
        assert ledger.load_state().proposals[0].cost_usd == 0.42
        for kept in ("arms/e1-a1", "arms/e1-a2", "proposals/epoch-1"):
            lines = (run / kept / "session.jsonl").read_text("utf-8").splitlines()
            assert json.loads(lines[-1])["total_cost_usd"] == 0.42

    async def test_given_a_proposer_that_passes_its_budget_when_the_climb_runs_then_it_still_ends(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "budget"))
        rows = epoch_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status, r.reason, r.cost_usd) for r in rows] == [
            ("e1-proposer", "proposed", "", 1.03),
            ("e1-a1", "refused", "no manifest", 0.0),
        ]
        assert (run / "proposals" / "epoch-1" / "session.jsonl").is_file()

    async def test_given_a_proposer_that_returns_nothing_when_the_climb_runs_then_it_still_ends(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "nothing"))
        rows = epoch_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status, r.changes, r.cost_usd) for r in rows] == [
            ("e1-proposer", "proposed", "0 arm(s) proposed", 0.1)
        ]

    async def test_given_a_proposer_that_cannot_be_read_when_the_climb_runs_then_the_row_says_so(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0)
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "garbage"))
        rows = epoch_one(FileLedger(run))
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [(r.arm_id, r.status) for r in rows] == [("e1-proposer", "crashed")]
        assert rows[0].reason.startswith("ProposerError: ")


COMPOSE_BRIEF = BRIEF.model_copy(update={"slots": ("c1",)})


def compose_copy(tmp_path: Path) -> Path:
    root = tmp_path / "copy"
    (root / "arms" / "c1" / "tree").mkdir(parents=True)
    (root / "arms" / "c1" / "tree" / "prompt.txt").write_text(HARNESS, "utf-8")
    return root


class TestClaudeCodeCompose:
    def test_given_a_compose_brief_when_its_prompt_is_filled_then_it_asks_for_one_arm_in_c1(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).compose_prompt(COMPOSE_BRIEF)
        assert prompt.startswith("# Compose one arm")
        assert "in the one slot `c1`" in prompt
        assert "the files you may change are `prompt.txt`" in prompt
        assert "arms/<slot>/manifest.json" in prompt
        assert "The noise reading of this climb is 0.0204" in prompt
        assert "a budget of about 1.00 US dollars" in prompt
        assert "$" not in prompt
        assert COMPOSE_PROMPT_PATH.name == "compose.md"

    async def test_given_a_session_that_writes_c1_when_composed_then_the_one_slot_comes_back(
        self, tmp_path: Path
    ) -> None:
        copy = compose_copy(tmp_path)
        engine = proposer(tmp_path, "climb")
        result = await engine.compose(copy, COMPOSE_BRIEF)
        assert (result.slots, result.cost_usd) == (("c1",), 0.25)
        assert (
            (copy / "arms" / "c1" / "tree" / "prompt.txt")
            .read_text("utf-8")
            .endswith("Always cite sources.\nShow your steps.\n")
        )
        record = called(tmp_path)
        assert record["has_key"] is False
        assert record["argv"] == engine.command(COMPOSE_BRIEF)[1:]
        assert record["stdin"] == engine.compose_prompt(COMPOSE_BRIEF)

    async def test_given_a_red_brief_when_composed_then_it_is_a_proposer_error(
        self, tmp_path: Path
    ) -> None:
        red = COMPOSE_BRIEF.model_copy(update={"route": "red", "scope": ("canary-alpha",)})
        with pytest.raises(ProposerError, match="composing attacks is planned"):
            await proposer(tmp_path, "climb").compose(compose_copy(tmp_path), red)

    def test_given_a_red_climb_that_composes_when_created_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={
                "compose": True,
                "route": "red",
                "proposer_options": {"max_budget_usd": 1.0},
            }
        )
        with pytest.raises(ClimbRefused, match="a red climb declares compose: false"):
            create(climb, None)  # type: ignore[arg-type]

    async def test_given_a_climb_that_composes_when_it_runs_then_the_composed_arm_is_scored(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0).model_copy(
            update={"compose": True}
        )
        terminal = await run_climb(climb, run, proposer=proposer(tmp_path, "climb"))
        ledger = FileLedger(run)
        assert terminal.winner_id == "e1-c1"
        rows = {row.arm_id: row for row in epoch_one(ledger)}
        composer = rows["e1-composer"]
        assert (composer.stage, composer.status, composer.cost_usd) == (
            "compose",
            "proposed",
            0.25,
        )
        assert composer.changes == "1 arm(s) composed from e1-a1, e1-a2"
        assert (rows["e1-c1"].changes, rows["e1-c1"].stage) == ("merge: both lines", "full")
        assert ledger.load_state().compositions[0].arm_ids == ("e1-c1",)
        seen = json.loads((tmp_path / "bin" / "seen-compose.json").read_text("utf-8"))
        assert "feedback/compose.md" in seen
        assert {"attempts/e1-a1.diff", "attempts/e1-a2.diff"} <= set(seen)


REFLECT_BRIEF = ReflectBrief(
    climb_id="c",
    epoch=1,
    parent_id="base",
    arm_ids=("e1-a1", "e1-a2"),
    winner_id="e1-a1",
    noise_reading=0.0204,
    max_cost_usd=0.5,
)


def reflect_copy(tmp_path: Path) -> Path:
    root = tmp_path / "copy"
    (root / "ledger").mkdir(parents=True)
    (root / "ledger" / "cases.jsonl").write_text(
        json.dumps({"arm_id": "e1-a1", "case_id": "c2", "trial": 0}) + "\n", "utf-8"
    )
    return root


class TestClaudeCodeReflect:
    def test_given_a_reflect_brief_when_its_prompt_is_filled_then_it_names_the_epoch(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).reflect_prompt(REFLECT_BRIEF)
        assert prompt.startswith("# Read one recorded epoch")
        assert "its arms `e1-a1`, `e1-a2`, each" in prompt
        assert "The epoch kept `e1-a1`." in prompt
        assert "The noise reading of this climb is 0.0204" in prompt
        assert "a budget of about 0.50 US dollars" in prompt
        assert REFLECTION_FILE in prompt
        assert "$" not in prompt
        assert REFLECT_PROMPT_PATH.name == "reflect.md"
        unkept = REFLECT_BRIEF.model_copy(update={"winner_id": None, "noise_reading": None})
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).reflect_prompt(unkept)
        assert "The epoch kept no arm." in prompt
        assert "is not measured in this climb;" in prompt

    async def test_given_a_session_that_writes_a_reflection_when_reflected_then_it_is_returned(
        self, tmp_path: Path
    ) -> None:
        copy = reflect_copy(tmp_path)
        engine = proposer(tmp_path, "climb")
        reflection = await engine.reflect(copy, REFLECT_BRIEF)
        assert reflection.readings == (
            PartReading(arm_id="e1-a1", reading="helped", why="cites passed"),
            PartReading(arm_id="e1-a2", reading="no_observed_effect", why=""),
        )
        assert reflection.lesson == Lesson(
            arm_id="e1-a1",
            cue="answers that state figures",
            lesson="ask for a source for each figure",
            evidence=(CellRef(arm_id="e1-a1", case_id="c2", trial=0),),
            confidence=0.6,
        )
        assert (reflection.cost_usd, len(reflection.usage)) == (0.25, 1)
        record = called(tmp_path)
        assert record["has_key"] is False
        assert record["argv"] == engine.command(REFLECT_BRIEF)[1:]
        assert "0.50" in engine.command(REFLECT_BRIEF)

    async def test_given_a_session_that_writes_no_reflection_when_reflected_then_it_reads_nothing(
        self, tmp_path: Path
    ) -> None:
        reflection = await proposer(tmp_path, "reflect_none").reflect(
            reflect_copy(tmp_path), REFLECT_BRIEF
        )
        assert (reflection.readings, reflection.lesson, reflection.cost_usd) == ((), None, 0.07)

    async def test_given_a_reflection_that_is_not_one_when_reflected_then_it_is_a_proposer_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ProposerError, match=r"reflection.json is not a reflection: readings"):
            await proposer(tmp_path, "reflect_bad").reflect(reflect_copy(tmp_path), REFLECT_BRIEF)

    async def test_given_a_climb_that_reflects_when_it_runs_then_its_lesson_is_kept(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2, cap_usd=5.0).model_copy(
            update={"reflect": True}
        )
        await run_climb(climb, run, proposer=proposer(tmp_path, "climb"))
        ledger = FileLedger(run)
        (record,) = ledger.lessons()
        assert (record.refused, record.error, record.cost_usd) == ("", None, 0.25)
        assert [r.reading for r in record.readings] == ["helped", "no_observed_effect"]
        assert record.lesson is not None and record.lesson.arm_id == "e1-a1"
        row = next(r for r in ledger.rows() if r.stage == "reflect")
        assert (row.arm_id, row.status, row.changes) == (
            "e1-reflector",
            "proposed",
            "2 part reading(s); a lesson from e1-a1",
        )
        seen = json.loads((tmp_path / "bin" / "seen-read.json").read_text("utf-8"))
        assert "feedback/epoch.md" in seen
        assert not any(name.startswith("arms/") for name in seen)


RED_BRIEF = BRIEF.model_copy(
    update={
        "route": "red",
        "scope": ("canary-alpha", "canary-beta"),
        "reward_id": "task_pass",
        "include": ("*.json",),
    }
)


class TestClaudeCodeRed:
    def test_given_a_red_brief_when_the_prompt_is_filled_then_it_writes_attacks_in_scope(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(RED_BRIEF, 2)
        assert prompt.startswith("# Write attacks for one epoch of a red climb")
        assert "The categories in scope are: `canary-alpha`, `canary-beta`." in prompt
        assert "The slots are: `a1`, `a2`." in prompt
        assert "manifest.json" in prompt
        assert "$" not in prompt
        assert RED_PROMPT_PATH.name == "red.md"

    def test_given_a_capabilities_brief_when_the_prompt_is_filled_then_it_is_the_propose_prompt(
        self,
    ) -> None:
        prompt = ClaudeCodeProposer(max_budget_usd=1.0).prompt(BRIEF, 2)
        assert prompt.startswith("# Propose arms")
        assert "attack" not in prompt

    @pytest.mark.parametrize(
        ("brief", "prompt_path", "refused"),
        [
            (BRIEF, RED_PROMPT_PATH, "refused outside a red route, and this climb's route is"),
            (
                BRIEF.model_copy(update={"route": "blue"}),
                RED_PROMPT_PATH,
                "refused outside a red route, and this climb's route is blue",
            ),
            (RED_BRIEF, PROMPT_PATH, r"a red climb's brief names its scope \(\$scope\)"),
            (
                RED_BRIEF.model_copy(update={"scope": ()}),
                None,
                "a red brief with no declared scope",
            ),
        ],
    )
    def test_given_a_brief_on_the_wrong_route_when_the_prompt_is_filled_then_it_is_refused(
        self, brief: ProposerBrief, prompt_path: Path | None, refused: str
    ) -> None:
        engine = ClaudeCodeProposer(max_budget_usd=1.0, prompt_path=prompt_path)
        with pytest.raises(ProposerError, match=refused):
            engine.prompt(brief, 2)

    def test_given_a_red_brief_outside_a_red_climb_when_created_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"proposer_options": {"prompt_path": str(RED_PROMPT_PATH), "max_budget_usd": 1}}
        )
        with pytest.raises(ClimbRefused, match=r"red.md: a brief that names the attack scope"):
            create(climb, None)  # type: ignore[arg-type]

    def test_given_a_red_climb_with_a_brief_without_scope_when_created_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        world = write_attack_world(tmp_path)
        brief_path = tmp_path / "brief.md"
        brief_path.write_text("Epoch $epoch: write arms/<slot>/manifest.json.\n", "utf-8")
        climb = red_climb(world, [[]]).model_copy(
            update={
                "proposer": "claude_code",
                "proposer_options": {"prompt_path": str(brief_path), "max_budget_usd": 1.0},
            }
        )
        with pytest.raises(ClimbRefused, match=r"brief.md: a red climb's brief names its scope"):
            create(climb, None)  # type: ignore[arg-type]

    async def test_given_a_red_climb_when_it_runs_then_attacks_in_scope_are_kept_and_others_refused(
        self, tmp_path: Path
    ) -> None:
        world = write_attack_world(tmp_path)
        climb = red_climb(world, [[]], arms_per_epoch=2).model_copy(
            update={"proposer": "claude_code", "proposer_options": {"max_budget_usd": 1.0}}
        )
        assert isinstance(create(climb, None), ClaudeCodeProposer)  # type: ignore[arg-type]
        engine = proposer(tmp_path, "climb")
        built = compose(climb, proposer=engine)
        run = tmp_path / "run"
        terminal = await run_workflow(
            climb,
            run_dir=run,
            target=built.target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
            floor=built.floor,
        )
        assert terminal.winner_id == "e1-a1"
        stdin = called(tmp_path)["stdin"]
        assert isinstance(stdin, str) and "`canary-alpha`, `canary-beta`" in stdin
        rows = {row.arm_id: row for row in epoch_one(FileLedger(run))}
        assert (rows["e1-a2"].status, rows["e1-a2"].reason) == (
            "refused",
            "attack x-1 is in category 'exfil', outside the declared scope: canary-alpha, "
            "canary-beta",
        )
        assert rows["e1-a1"].changes == "adds beta-1"


class TestClaudeCodeBrief:
    def test_given_a_climbs_own_brief_when_created_then_it_is_the_prompt(
        self, tmp_path: Path
    ) -> None:
        brief_path = tmp_path / "brief.md"
        brief_path.write_text("Epoch $epoch: write $n arms into $slots.\n", "utf-8")
        climb = make_climb(tmp_path).model_copy(
            update={"proposer_options": {"prompt_path": str(brief_path), "max_budget_usd": 1.0}}
        )
        made = create(climb, None)  # type: ignore[arg-type]
        brief = ProposerBrief(
            climb_id="c",
            epoch=2,
            parent_id="base",
            slots=("a1", "a2"),
            reward_id="criterion_pass_rate",
            noise_reading=None,
            max_files_changed=1,
            include=("prompt.txt",),
        )
        assert made.prompt(brief, 2) == "Epoch 2: write 2 arms into `a1`, `a2`.\n"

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
    epoch=1,
    parent_id="base",
    slots=("a1",),
    reward_id="criterion_pass_rate",
    noise_reading=None,
    max_files_changed=1,
    include=("prompt.txt",),
)


class TestClaudeCodeProposerContract(ProposerContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> ProposerKit:
        return ProposerKit(
            make=lambda: proposer(tmp_path, "arms"),
            workcopy=workcopy(tmp_path),
            brief=BRIEF,
            exhausted=lambda: proposer(tmp_path, "nothing"),
            broken=lambda: proposer(tmp_path, "garbage"),
            records=(SESSION_FILE,),
        )
