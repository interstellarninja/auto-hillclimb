"""Hermes source on the surface, against a stand-in export and a stand-in driver: no hermes,
no network, no key that works."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.process import seatbelt_available
from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.adapters.targets.hermes import (
    CONFIG_FILE,
    REFERENCE_DIR,
    SOUL_FILE,
    SOURCE_DIR,
    HermesTarget,
)
from auto_hillclimb.adapters.targets.hermes.adapter import SOURCE_CLONES_DIR
from auto_hillclimb.adapters.targets.hermes.driver import (
    CallRecorder,
    budget_record,
    deliverables_record,
)
from auto_hillclimb.adapters.targets.hermes.source import MARKER, source_includes
from auto_hillclimb.core.errors import ArmRefused, ClimbDrift, TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    FileChange,
    Limits,
    RunOutcome,
    Surface,
    Variant,
)
from auto_hillclimb.engine.checks import surface_hash
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter
from tests.adapters.standin import KEY, MODEL
from tests.adapters.test_hermes_target import CONFIG, SOUL
from tests.support import Killed, SpyTarget, make_climb, run_climb

LOOP = 'NOTICE = "keep going"\nFINAL_TOOLS: list[str] = []\n'
SAVING = 'NOTICE = "save the work now, then keep going"\nFINAL_TOOLS = ["write_file"]\n'
BROKEN = 'NOTICE = "stop"\nFINAL_TOOLS: list[str] = []\n'
LOOP_TEST = (
    "from agent.loop import NOTICE\n\n\n"
    "def test_notice_tells_the_agent_to_keep_going():\n"
    '    assert "keep going" in NOTICE\n'
)
LOOP_PATH = f"{SOURCE_DIR}/agent/loop.py"
BUDGET_CONFIG = CONFIG.replace(
    "  reasoning_effort: low\n", "  reasoning_effort: low\n  budget_warning_ratio: 0.5\n"
)

#: Plays the hermes driver. It loads ``agent.loop`` the way the real one loads hermes: from
#: PYTHONPATH when a variant's clone is there, else from the export (the installed copy).
FAKE = r"""
import json, os, pathlib, sys

MODE = "__MODE__"
if MODE == "ignores_the_clone":
    sys.path.insert(0, "__EXPORT__")
else:
    sys.path.append("__EXPORT__")
import agent.loop as loop

home = pathlib.Path(os.environ["HERMES_HOME"])

def emit(**record):
    print(json.dumps(record), flush=True)

emit(type="system", subtype="init", model="m", session_id="")
if MODE != "no_deliverable":
    pathlib.Path("output/memo.md").write_text("# Memo\n" + loop.NOTICE + "\n")
emit(type="text", text="Done.")
emit(type="result", session_id="s1", exit_code=0, text="Done.", tokens={}, duration_ms=5)
if MODE not in ("priced_by_call", "calls_that_do_not_add_up", "a_call_the_store_missed"):
    emit(type="usage", model="claude-sonnet-5-5", provider="anthropic", api_calls=4,
         completed=True, turn_exit_reason="max_iterations_reached(4/4)", estimated_cost_usd=0.0,
         input_tokens=10, output_tokens=5, cache_read_tokens=0, cache_write_tokens=0)
emit(type="budget", iterations=4, max_iterations=4, api_calls=4, budget_reached=True,
     notice_shown="save" in loop.NOTICE, notice_text=loop.NOTICE,
     final_call=bool(loop.FINAL_TOOLS), final_call_tools=loop.FINAL_TOOLS,
     home_files=sorted(p.name for p in home.iterdir() if p.is_file()))
BY_CALL = ("priced_by_call", "calls_that_do_not_add_up", "a_call_the_store_missed")
if MODE in BY_CALL:
    each = 70000 if MODE == "calls_that_do_not_add_up" else 80000
    extra = [{"input_tokens": 90000, "output_tokens": 200, "cache_read_tokens": 0,
              "cache_write_tokens": 0}] if MODE == "a_call_the_store_missed" else []
    emit(type="usage", model="claude-haiku-5-5", provider="anthropic", api_calls=2,
         completed=True, turn_exit_reason="done", estimated_cost_usd=0.0,
         input_tokens=0, output_tokens=1000, cache_read_tokens=0, cache_write_tokens=160000)
    emit(type="calls", calls=[
        {"input_tokens": 0, "output_tokens": 500, "cache_read_tokens": 0,
         "cache_write_tokens": each}] * 2 + extra)
if MODE != "says_nothing_of_modules":
    emit(type="modules", files={"agent.loop": loop.__file__})
"""


class SourceWorld:
    """A stand-in export of hermes, a base home, a run directory and a staged case."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.export = tmp / "export"
        for rel, text in {
            "agent/__init__.py": "",
            "agent/loop.py": LOOP,
            "tests/test_loop.py": LOOP_TEST,
            "docs/guide.md": "# How the loop ends\n",
        }.items():
            (self.export / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.export / rel).write_text(text, "utf-8")
        self.base = tmp / "base"
        self.base.mkdir()
        (self.base / SOUL_FILE).write_text(SOUL, "utf-8")
        (self.base / CONFIG_FILE).write_text(CONFIG, "utf-8")
        self.run = tmp / "run"
        self.workdir = self.run / "work" / "arm" / "c1" / "0"
        (self.workdir / "documents").mkdir(parents=True)
        self.temp = tmp / "temp"
        self.temp.mkdir()
        self.surface = Surface(
            kind="hermes_home",
            root=str(self.base),
            include=(SOUL_FILE, CONFIG_FILE, LOOP_PATH, f"{SOURCE_DIR}/tests/test_*.py"),
            max_files_changed=4,
            reference=(f"{REFERENCE_DIR}/**",),
        )

    def target(self, mode: str = "ok", **more: Any) -> HermesTarget:
        driver = self.tmp / f"driver_{mode}.py"
        driver.write_text(
            FAKE.replace("__MODE__", mode).replace("__EXPORT__", str(self.export)), "utf-8"
        )
        options: dict[str, Any] = {
            "model": MODEL,
            "python": Path(sys.executable),
            "render_docx": write_docx,
            "driver": driver,
            "sandbox": "none",
            "source": self.export,
            "environ": {"ANTHROPIC_API_KEY": KEY},
            "temp_parent": self.temp,
            "test_python": Path(sys.executable),
            "source_tests": ("tests/test_loop.py",),
            "reference_files": ("docs/guide.md",),
            **more,
        }
        return HermesTarget(self.surface, PriceTableMeter(), **options)

    def variant_dir(self, arm_id: str) -> Path:
        return self.run / "variants" / arm_id

    def clone(self, arm_id: str) -> Path:
        return self.run / SOURCE_CLONES_DIR / arm_id

    async def base_variant(self, target: HermesTarget) -> Variant:
        arm = Arm(id="base", kind="base", fingerprint="f")
        return await target.build(self.base, arm, self.variant_dir("base"))

    async def arm_variant(
        self, target: HermesTarget, files: dict[str, str | None], arm_id: str = "e1-a1"
    ) -> Variant:
        await self.base_variant(target)
        arm = Arm(
            id=arm_id,
            parent_id="base",
            kind="candidate",
            files=tuple(FileChange(path=path, content=text) for path, text in files.items()),
            fingerprint="f",
        )
        return await target.build(self.variant_dir("base"), arm, self.variant_dir(arm_id))

    async def run_case(self, target: HermesTarget, variant: Variant) -> RunOutcome:
        case = CaseInput(case_id="c1", prompt="Write the memo.", workdir=str(self.workdir))
        return await target.run_case(variant, case, Limits(timeout_s=60.0))

    def export_files(self) -> dict[str, str]:
        return {
            path.relative_to(self.export).as_posix(): path.read_text("utf-8")
            for path in sorted(self.export.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts
        }

    def outcome(self) -> dict[str, Any]:
        lines = trace_file(self.workdir).read_text("utf-8").splitlines()
        return next(r for r in map(json.loads, lines) if r["kind"] == "outcome")


@pytest.fixture
def world(tmp_path: Path) -> SourceWorld:
    return SourceWorld(tmp_path)


class TestSourceIncludes:
    def test_given_a_surface_when_read_then_only_the_paths_named_outright_are_source_files(
        self,
    ) -> None:
        include = (SOUL_FILE, CONFIG_FILE, LOOP_PATH, f"{SOURCE_DIR}/tests/test_*.py")
        assert source_includes(include) == ("agent/loop.py",)


class TestBuildWithSource:
    async def test_given_the_base_arm_when_built_then_the_source_and_reference_files_are_copied(
        self, world: SourceWorld
    ) -> None:
        variant = await world.base_variant(world.target())
        root = Path(variant.root)
        assert (root / LOOP_PATH).read_text("utf-8") == LOOP
        assert (root / REFERENCE_DIR / "docs" / "guide.md").read_text("utf-8").startswith("# How")
        assert set(variant.handle) == {"fingerprint"}
        assert not world.clone("base").exists()

    async def test_given_an_arm_that_changes_source_when_built_then_a_clone_holds_the_change(
        self, world: SourceWorld
    ) -> None:
        variant = await world.arm_variant(world.target(), {LOOP_PATH: SAVING})
        clone = world.clone("e1-a1")
        assert variant.handle["source"] == str(clone)
        assert variant.handle["checks"] == "hermes tests 1 passed (1 file(s))"
        assert (clone / "agent" / "loop.py").read_text("utf-8") == SAVING
        assert (clone / "docs" / "guide.md").is_file()
        marker = json.loads((clone / MARKER).read_text("utf-8"))
        assert marker == {
            "fingerprint": variant.handle["source_fingerprint"],
            "checks": "hermes tests 1 passed (1 file(s))",
        }

    async def test_given_an_arm_that_changes_source_when_built_then_the_export_is_not_edited(
        self, world: SourceWorld
    ) -> None:
        before = world.export_files()
        await world.arm_variant(world.target(), {LOOP_PATH: SAVING})
        assert world.export_files() == before

    async def test_given_an_arm_that_breaks_hermes_tests_when_built_then_it_is_refused(
        self, world: SourceWorld
    ) -> None:
        with pytest.raises(ArmRefused, match=r"hermes tests 1 failed \(1 file\(s\)\)") as refusal:
            await world.arm_variant(world.target(), {LOOP_PATH: BROKEN})
        assert "test_notice_tells_the_agent_to_keep_going" in str(refusal.value)

    async def test_given_an_arm_that_adds_a_failing_test_when_built_then_that_test_is_run_too(
        self, world: SourceWorld
    ) -> None:
        added = "def test_the_new_behaviour():\n    assert False\n"
        files: dict[str, str | None] = {
            LOOP_PATH: SAVING,
            f"{SOURCE_DIR}/tests/test_saving.py": added,
        }
        with pytest.raises(ArmRefused, match=r"1 failed, 1 passed \(2 file\(s\)\)"):
            await world.arm_variant(world.target(), files)

    async def test_given_an_arm_that_removes_a_source_file_when_built_then_it_is_refused(
        self, world: SourceWorld
    ) -> None:
        with pytest.raises(ArmRefused, match=r"removes hermes source files: agent/loop\.py"):
            await world.arm_variant(world.target(), {LOOP_PATH: None})

    async def test_given_an_arm_already_checked_when_built_again_then_the_tests_are_not_rerun(
        self, world: SourceWorld
    ) -> None:
        first = await world.arm_variant(world.target(), {LOOP_PATH: SAVING})
        nowhere = world.tmp / "no-such-python"
        again = await world.arm_variant(world.target(test_python=nowhere), {LOOP_PATH: SAVING})
        assert again.handle == first.handle

    async def test_given_a_run_directory_named_relatively_when_an_arm_is_built_then_it_is_cloned(
        self, world: SourceWorld, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(world.tmp)
        world.run = Path("run")
        variant = await world.arm_variant(world.target(), {LOOP_PATH: SAVING})
        clone = Path(variant.handle["source"])
        assert clone.is_absolute()
        assert (clone / "agent" / "loop.py").read_text("utf-8") == SAVING

    async def test_given_only_a_setting_changed_when_built_then_there_is_no_clone_and_no_check(
        self, world: SourceWorld
    ) -> None:
        variant = await world.arm_variant(world.target(), {CONFIG_FILE: BUDGET_CONFIG})
        assert set(variant.handle) == {"fingerprint"}
        assert not world.clone("e1-a1").exists()

    @pytest.mark.skipif(not seatbelt_available(), reason="needs the macOS sandbox")
    async def test_given_the_sandbox_when_hermes_tests_run_then_they_are_offline_and_confined(
        self, world: SourceWorld
    ) -> None:
        probe = (
            "import pathlib, socket\n\nimport pytest\n\n\n"
            "def test_the_clone_cannot_be_written():\n"
            "    with pytest.raises(PermissionError):\n"
            '        pathlib.Path(__file__).with_name("left_behind.txt").write_text("x")\n\n\n'
            "def test_no_other_machine_can_be_reached():\n"
            "    with pytest.raises(OSError):\n"
            '        socket.create_connection(("192.0.2.1", 443), 2)\n'
        )
        files: dict[str, str | None] = {
            LOOP_PATH: SAVING,
            f"{SOURCE_DIR}/tests/test_probe.py": probe,
        }
        variant = await world.arm_variant(world.target(sandbox="seatbelt"), files)
        assert variant.handle["checks"] == "hermes tests 3 passed (2 file(s))"
        assert sorted(p.name for p in world.temp.iterdir()) == []


class TestRunWithSource:
    async def test_given_a_source_variant_when_run_then_the_clone_is_what_ran(
        self, world: SourceWorld
    ) -> None:
        target = world.target()
        outcome = await world.run_case(target, await world.arm_variant(target, {LOOP_PATH: SAVING}))
        assert outcome.facts == {
            "steps": 0,
            "repeated_tool_calls": 0,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "announced_then_stopped": False,
            "deliverable_written": True,
            "iterations": 4,
            "max_turns": 40,
            "budget_reached": True,
            "notice_shown": True,
            "final_call": True,
            "final_call_tools": ["write_file"],
            "first_write": None,
        }
        assert world.outcome()["facts"] == outcome.facts
        assert "save the work now" in (world.workdir / "output" / "memo.md").read_text("utf-8")

    async def test_given_the_base_variant_when_run_then_the_export_runs_and_the_home_is_two_files(
        self, world: SourceWorld
    ) -> None:
        target = world.target()
        outcome = await world.run_case(target, await world.base_variant(target))
        assert (outcome.facts["notice_shown"], outcome.facts["final_call"]) == (False, False)
        lines = trace_file(world.workdir).read_text("utf-8").splitlines()
        budget = next(r for r in map(json.loads, lines) if r["kind"] == "budget")
        assert budget["home_files"] == [SOUL_FILE, CONFIG_FILE]

    async def test_given_a_source_variant_whose_clone_did_not_load_when_run_then_the_cell_fails(
        self, world: SourceWorld
    ) -> None:
        target = world.target("ignores_the_clone")
        variant = await world.arm_variant(target, {LOOP_PATH: SAVING})
        with pytest.raises(TargetError, match=r"was not what ran: agent\.loop"):
            await world.run_case(target, variant)

    async def test_given_a_driver_that_names_no_modules_when_a_source_variant_runs_then_it_fails(
        self, world: SourceWorld
    ) -> None:
        target = world.target("says_nothing_of_modules")
        variant = await world.arm_variant(target, {LOOP_PATH: SAVING})
        with pytest.raises(TargetError, match="did not say which modules"):
            await world.run_case(target, variant)

    async def test_given_a_run_that_writes_nothing_when_it_ends_then_no_deliverable_is_reported(
        self, world: SourceWorld
    ) -> None:
        target = world.target("no_deliverable")
        outcome = await world.run_case(target, await world.base_variant(target))
        assert outcome.facts["deliverable_written"] is False
        assert outcome.artifacts == ()


class TestPricedByCall:
    async def test_given_calls_that_add_up_when_a_run_ends_then_each_call_is_priced_on_its_own(
        self, world: SourceWorld
    ) -> None:
        target = world.target("priced_by_call")
        outcome = await world.run_case(target, await world.base_variant(target))
        assert [row.cache_write_tokens for row in outcome.usage] == [80000, 80000]
        recorded = world.outcome()
        # Two prompts of 80,000 tokens are each under the 100,000 at which the price rises:
        # 160,000 x $0.125 + 1,000 x $0.50, per million tokens.
        assert (recorded["usage_rows"], recorded["cost_usd"]) == ("per_call", 0.0205)

    async def test_given_calls_that_do_not_add_up_when_a_run_ends_then_the_totals_are_priced(
        self, world: SourceWorld
    ) -> None:
        target = world.target("calls_that_do_not_add_up")
        outcome = await world.run_case(target, await world.base_variant(target))
        assert [row.cache_write_tokens for row in outcome.usage] == [160000]
        recorded = world.outcome()
        # One prompt of 160,000 tokens is over it: 160,000 x $0.625 + 1,000 x $2.50.
        assert (recorded["usage_rows"], recorded["cost_usd"]) == ("per_run", 0.1025)

    async def test_given_a_call_the_store_did_not_count_when_a_run_ends_then_it_is_priced_too(
        self, world: SourceWorld
    ) -> None:
        target = world.target("a_call_the_store_missed")
        outcome = await world.run_case(target, await world.base_variant(target))
        assert len(outcome.usage) == 3
        recorded = world.outcome()
        assert recorded["tokens_beyond_store"] == {"input_tokens": 90000, "output_tokens": 200}
        # The two counted calls as before, and 90,000 x $0.10 + 200 x $0.50 for the third.
        assert (recorded["usage_rows"], recorded["cost_usd"]) == ("per_call", 0.0296)


def response(ident: str, **usage: int) -> Any:
    return SimpleNamespace(id=ident, usage=SimpleNamespace(**usage))


class TestCallRecorder:
    def test_given_one_seam_that_calls_the_other_when_recorded_then_a_response_counts_once(
        self,
    ) -> None:
        class Agent:
            def _interruptible_api_call(self, kwargs: dict[str, Any]) -> Any:
                return response(
                    kwargs["id"],
                    input_tokens=3,
                    output_tokens=7,
                    cache_read_input_tokens=11,
                    cache_creation_input_tokens=13,
                )

            def _interruptible_streaming_api_call(self, kwargs: dict[str, Any]) -> Any:
                return self._interruptible_api_call(kwargs)

        agent, recorder = Agent(), CallRecorder()
        recorder.attach(agent)
        agent._interruptible_streaming_api_call({"id": "m1"})
        agent._interruptible_api_call({"id": "m2"})
        one = {
            "input_tokens": 3,
            "output_tokens": 7,
            "cache_read_tokens": 11,
            "cache_write_tokens": 13,
        }
        assert recorder.calls == [one, one]

    def test_given_a_response_with_no_usage_when_recorded_then_it_is_left_out(self) -> None:
        recorder = CallRecorder()
        recorder.record(SimpleNamespace(id="m1"))
        assert recorder.calls == []

    def test_given_an_openai_response_when_recorded_then_its_usage_is_passed_on_as_named(
        self,
    ) -> None:
        usage = SimpleNamespace(
            input_tokens=1_000,
            output_tokens=300,
            total_tokens=1_300,
            input_tokens_details=SimpleNamespace(cached_tokens=600, cache_write_tokens=100),
            output_tokens_details=SimpleNamespace(reasoning_tokens=120),
            service_tier="default",
        )
        recorder = CallRecorder(openai=True)
        recorder.record(SimpleNamespace(id="r1", usage=usage))
        assert recorder.calls == [
            {
                "openai_usage": {
                    "input_tokens": 1_000,
                    "output_tokens": 300,
                    "total_tokens": 1_300,
                    "input_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 100},
                    "output_tokens_details": {"reasoning_tokens": 120},
                }
            }
        ]


def call(name: str) -> dict[str, Any]:
    return {"id": name, "type": "function", "function": {"name": name, "arguments": "{}"}}


def agent(used: int, maximum: int) -> Any:
    return SimpleNamespace(iteration_budget=SimpleNamespace(used=used, max_total=maximum))


class TestBudgetRecord:
    def test_given_a_turn_cut_by_the_budget_when_read_then_the_summary_request_is_found(
        self,
    ) -> None:
        result = {
            "turn_exit_reason": "max_iterations_reached(2/2)",
            "api_calls": 2,
            "messages": [
                {"role": "user", "content": "task"},
                {"role": "assistant", "tool_calls": [call("read_file")]},
                {"role": "tool", "content": "text"},
                {"role": "assistant", "tool_calls": [call("read_file")]},
                {"role": "tool", "content": "more text"},
                {"role": "user", "content": "Summarise without calling any more tools."},
                {"role": "assistant", "content": "I read two files."},
            ],
        }
        record = budget_record(agent(2, 2), result)
        assert {
            key: record[key]
            for key in (
                "iterations",
                "max_iterations",
                "budget_reached",
                "notice_shown",
                "final_call",
                "final_call_tools",
                "budget_request",
                "rows_after_budget",
                "tools_by_call",
                "first_write_call",
                "calls_after_first_write",
            )
        } == {
            "iterations": 2,
            "max_iterations": 2,
            "budget_reached": True,
            "notice_shown": False,
            "final_call": False,
            "final_call_tools": [],
            "budget_request": "Summarise without calling any more tools.",
            "rows_after_budget": ["user", "assistant"],
            "tools_by_call": [["read_file"], ["read_file"]],
            "first_write_call": None,
            "calls_after_first_write": None,
        }

    def test_given_a_notice_on_a_tool_result_and_a_last_epoch_when_read_then_both_are_seen(
        self,
    ) -> None:
        notice = "[SYSTEM NOTICE — iteration budget checkpoint] You have used 1 of 2 iterations."
        result = {
            "turn_exit_reason": "max_iterations_reached(2/2)",
            "messages": [
                {"role": "user", "content": "task"},
                {"role": "assistant", "tool_calls": [call("read_file")]},
                {"role": "tool", "content": [{"type": "text", "text": f"text\n\n{notice}"}]},
                {"role": "assistant", "tool_calls": [call("read_file")]},
                {"role": "tool", "content": "more text"},
                {"role": "user", "content": "Save your work."},
                {"role": "assistant", "tool_calls": [call("write_file"), call("patch")]},
                {"role": "tool", "content": "written"},
                {"role": "assistant", "content": "Saved; the analysis is not finished."},
            ],
        }
        record = budget_record(agent(2, 2), result)
        assert (record["notice_shown"], record["notice_text"]) == (True, notice)
        assert (record["final_call"], record["final_call_tools"]) == (True, ["write_file", "patch"])

    def test_given_a_turn_that_ended_of_its_own_accord_when_read_then_nothing_is_reported(
        self,
    ) -> None:
        result = {
            "turn_exit_reason": "text_response(finish_reason=stop)",
            "messages": [
                {"role": "user", "content": "task"},
                {"role": "assistant", "tool_calls": [call("write_file")]},
                {"role": "tool", "content": "a [SYSTEM NOTICE] about something else"},
                {"role": "assistant", "content": "Done."},
            ],
        }
        record = budget_record(agent(2, 40), result)
        assert (record["budget_reached"], record["notice_shown"], record["final_call"]) == (
            False,
            False,
            False,
        )
        assert (record["tools_by_call"], record["first_write_call"]) == ([["write_file"], []], 1)
        assert record["calls_after_first_write"] == 1


class TestDeliverablesRecord:
    def test_given_files_under_output_when_the_turn_ends_then_the_driver_lists_them(
        self, tmp_path: Path
    ) -> None:
        assert deliverables_record(str(tmp_path)) == {"type": "deliverables", "files": []}
        (tmp_path / "output" / "sub").mkdir(parents=True)
        (tmp_path / "output" / "sub" / "b.txt").write_text("b", "utf-8")
        (tmp_path / "output" / "a.txt").write_text("a", "utf-8")
        assert deliverables_record(str(tmp_path)) == {
            "type": "deliverables",
            "files": ["output/a.txt", "output/sub/b.txt"],
        }


class SourcedSpy(SpyTarget):
    """The fake target that runs the cells, reading its surface where a hermes target would:
    the home from the surface root and ``hermes-src/`` from the stand-in export."""

    def __init__(self, climb: Climb, export: Path, *, kill_after: int | None = None) -> None:
        super().__init__(climb, kill_after=kill_after)
        self._hermes = HermesTarget(
            climb.surface,
            PriceTableMeter(),
            model=MODEL,
            python=Path(sys.executable),
            source=export,
        )

    def surface_sources(self) -> Mapping[str, Path]:
        return self._hermes.surface_sources()


def _source_climb(tmp: Path) -> Climb:
    climb = make_climb(tmp)
    include = ("prompt.txt", LOOP_PATH, f"{SOURCE_DIR}/tests/test_*.py")
    return climb.model_copy(
        update={"surface": climb.surface.model_copy(update={"include": include})}
    )


class TestBaseHashOfASourceSurface:
    """The base hash covers the files a source surface is really laid from: hermes's export
    for ``hermes-src/``. A run directory written before keeps the hash and rule it began with."""

    def test_given_a_source_surface_when_its_sources_are_read_then_hermes_src_is_the_export(
        self, world: SourceWorld
    ) -> None:
        assert world.target().surface_sources() == {"": world.base, SOURCE_DIR: world.export}

    def test_given_a_home_surface_when_its_sources_are_read_then_it_is_the_root_alone(
        self, world: SourceWorld
    ) -> None:
        home = world.surface.model_copy(update={"include": (SOUL_FILE, CONFIG_FILE)})
        target = HermesTarget(
            home, PriceTableMeter(), model=MODEL, python=Path(sys.executable), source=world.export
        )
        assert target.surface_sources() == {"": world.base}

    def test_given_a_home_surface_when_hashed_then_the_hash_is_the_one_before_sources(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "home"
        (root / SOURCE_DIR).mkdir(parents=True)
        (root / SOUL_FILE).write_text("You are careful.\n", "utf-8")
        (root / CONFIG_FILE).write_text("agent:\n  max_turns: 4\n", "utf-8")
        (root / SOURCE_DIR / "stale.py").write_text("x\n", "utf-8")
        home = Surface(kind="hermes_home", root=str(root), include=(SOUL_FILE, CONFIG_FILE))
        target = HermesTarget(home, PriceTableMeter(), model=MODEL, python=Path(sys.executable))
        before = "a3ce79bc75368ccfa588d863baa726cfa1db83d0d3a4a676968f27ea0fcf9bd5"
        assert surface_hash(home) == before
        assert surface_hash(home, target.surface_sources()) == before

    def test_given_a_source_surface_when_hashed_then_the_export_files_it_takes_in_count(
        self, world: SourceWorld
    ) -> None:
        sources = world.target().surface_sources()
        before = surface_hash(world.surface, sources)
        assert before != surface_hash(world.surface)
        (world.export / "docs" / "guide.md").write_text("# Another guide\n", "utf-8")
        assert surface_hash(world.surface, sources) == before
        (world.export / "tests" / "test_loop.py").write_text(LOOP_TEST + "\n", "utf-8")
        assert surface_hash(world.surface, sources) != before

    async def test_given_a_source_climb_whose_export_changed_when_resumed_then_it_is_refused(
        self, world: SourceWorld
    ) -> None:
        climb, run = _source_climb(world.tmp / "climb"), world.tmp / "climb-run"
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SourcedSpy(climb, world.export, kill_after=4))
        ledger = FileLedger(run)
        state = ledger.load_state()
        assert state.base_sources == {"": climb.surface.root, SOURCE_DIR: str(world.export)}
        assert state.base_hash == surface_hash(
            climb.surface, {"": Path(climb.surface.root), SOURCE_DIR: world.export}
        )
        before = (ledger.load_state(), ledger.rows(), ledger.case_results())
        (world.export / "agent" / "loop.py").write_text(SAVING, "utf-8")
        target = SourcedSpy(climb, world.export)
        with pytest.raises(ClimbDrift, match="the base's surface changed since the climb began"):
            await run_climb(climb, run, target=target)
        assert (ledger.load_state(), ledger.rows(), ledger.case_results()) == before
        assert target.ran == []

    async def test_given_a_source_climb_whose_export_held_still_when_resumed_then_it_runs(
        self, world: SourceWorld
    ) -> None:
        climb, run = _source_climb(world.tmp / "climb"), world.tmp / "climb-run"
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SourcedSpy(climb, world.export, kill_after=4))
        began = FileLedger(run).load_state().base_hash
        terminal = await run_climb(climb, run, target=SourcedSpy(climb, world.export))
        assert terminal.kind == "reported"
        assert FileLedger(run).load_state().base_hash == began

    async def test_given_a_run_directory_from_before_sources_when_resumed_then_it_keeps_its_rule(
        self, world: SourceWorld
    ) -> None:
        climb, run = _source_climb(world.tmp / "climb"), world.tmp / "climb-run"
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        ledger = FileLedger(run)
        # As the loop wrote it before sources: the root's hash and no record of where it read.
        ledger.save_state(ledger.load_state().model_copy(update={"base_sources": None}))
        began = ledger.load_state().base_hash
        assert began == surface_hash(climb.surface)
        (world.export / "agent" / "loop.py").write_text(SAVING, "utf-8")
        terminal = await run_climb(climb, run, target=SourcedSpy(climb, world.export))
        assert terminal.kind == "reported"
        state = ledger.load_state()
        assert (state.base_hash, state.base_sources) == (began, None)
