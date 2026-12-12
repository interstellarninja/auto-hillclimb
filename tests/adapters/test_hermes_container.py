"""The hermes target inside a benchmark's container, against a stand-in ``docker`` program
and a stand-in driver: no Docker, no hermes, no network, no key that works."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.adapters.targets.hermes import CONFIG_FILE, SOUL_FILE, HermesTarget
from auto_hillclimb.adapters.targets.hermes.container import (
    DRIVER_IN,
    HOME_IN,
    PID_IN,
    RUNTIME_PYTHON,
    SOURCE_IN,
    TASK_IN,
    docker_environment,
    driver_command,
    kill_command,
)
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Environment,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)
from auto_hillclimb.services.metering import PriceTableMeter

MODEL = "claude-haiku-5-5"
KEY = "sk-test-0123456789abcdef-never-a-real-key"
SOUL = "You work in a terminal.\n"
#: The small program that ends the driver inside the container.
KILL = kill_command("c")[-2]
CONFIG = """\
platform_toolsets:
  cli: [terminal, file]
agent:
  max_turns: 200
  reasoning_effort: medium
model:
  default: claude-haiku-5-5
  provider: anthropic
auth:
  adopt_external_logins: false
auxiliary:
  title_generation:
    enabled: false
telemetry:
  shared_metrics:
    enabled: false
    send: false
updates:
  check: false
"""

#: Plays the ``docker`` command line: keeps what it was asked and with which environment,
#: and runs the stand-in driver in place of the one inside the container.
FAKE_DOCKER = r"""#!__PYTHON__
import io, json, os, sys, tarfile

argv = sys.argv[1:]
record = {
    "argv": argv,
    "has_key": os.environ.get("ANTHROPIC_API_KEY", "").startswith("sk-test-"),
    "secret_names": sorted(n for n in os.environ if n.endswith(("_API_KEY", "_TOKEN"))),
}
if "--interactive" in argv:
    data = sys.stdin.buffer.read()
    record["archive"] = sorted(tarfile.open(fileobj=io.BytesIO(data)).getnames())
with open(os.environ["FAKE_DOCKER_LOG"], "a") as log:
    log.write(json.dumps(record) + "\n")
if os.environ.get("FAKE_DOCKER_NO_RUNTIME") and argv[-1] == "-V":
    sys.exit(127)
if "-B" in argv:
    rest = argv[argv.index("-B") + 2 :]
    os.execv(sys.executable, [sys.executable, os.environ["FAKE_DRIVER"], *rest])
"""

#: Plays the driver inside the container. MODE picks what it does.
FAKE_DRIVER = r"""
import json, os, sys, time

MODE = "__MODE__"
key = os.environ.get("ANTHROPIC_API_KEY", "")

def emit(**record):
    print(json.dumps(record), flush=True)

def call(n, fresh, output, read=0, written=0):
    emit(type="call", n=n, input_tokens=fresh, output_tokens=output, cache_read_tokens=read,
         cache_write_tokens=written)
    return {"input_tokens": fresh, "output_tokens": output, "cache_read_tokens": read,
            "cache_write_tokens": written}

emit(type="system", subtype="init", model="claude-haiku-5-5", session_id="")
if MODE in ("ok", "leak", "stray"):
    calls = [call(1, 1000, 100, 0, 4000)]
    emit(type="tool_use", name="terminal", tool_call_id="t1", input={"command": "ls"})
    emit(type="tool_result", name="terminal", tool_call_id="t1", duration_ms=3, is_error=False,
         output="done.txt" + (f" and the key is {key}" if MODE == "leak" else ""))
    calls.append(call(2, 200, 50, 5000, 0))
    emit(type="text", text="All done.")
    emit(type="result", session_id="s1", exit_code=0, text="All done.", tokens={}, duration_ms=5)
    emit(type="usage", model="claude-haiku-5-5", provider="anthropic", api_calls=2,
         completed=True, turn_exit_reason="text_response", estimated_cost_usd=0.01,
         input_tokens=1200, output_tokens=150, cache_read_tokens=5000, cache_write_tokens=4000)
    emit(type="budget", iterations=2, max_iterations=200, api_calls=2, budget_reached=False,
         notice_shown=False, final_call=False, final_call_tools=[],
         tools_by_call=[["terminal", "terminal"], []], first_write_call=None)
    emit(type="calls", calls=calls)
    where = "/somewhere/else" if MODE == "stray" else "__SOURCE__"
    emit(type="modules", files={"run_agent": where + "/run_agent.py"})
    emit(type="deliverables", files=["output/answer.txt"] if MODE == "ok" else [])
elif MODE == "hang":
    call(1, 1000, 100)
    time.sleep(600)
elif MODE == "costly":
    call(1, 90_000, 400_000)
    time.sleep(600)
elif MODE == "failed":
    emit(type="result", session_id="s1", exit_code=1, text="", tokens={}, duration_ms=5,
         error="HTTP 401: invalid x-api-key")
    sys.exit(1)
"""


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.base = tmp / "base"
        self.base.mkdir()
        (self.base / SOUL_FILE).write_text(SOUL, "utf-8")
        (self.base / CONFIG_FILE).write_text(CONFIG, "utf-8")
        self.export = tmp / "export"
        (self.export / "agent" / "__pycache__").mkdir(parents=True)
        (self.export / "tests").mkdir()
        (self.export / "run_agent.py").write_text("# pristine\n", "utf-8")
        (self.export / "agent" / "loop.py").write_text("# pristine\n", "utf-8")
        (self.export / "agent" / "__pycache__" / "loop.pyc").write_bytes(b"\0")
        (self.export / "tests" / "test_loop.py").write_text("# a test\n", "utf-8")
        self.workdir = tmp / "run" / "work" / "base" / "t1" / "t0"
        self.variant_dir = tmp / "run" / "variants" / "base"
        self.bin = tmp / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(FAKE_DOCKER.replace("__PYTHON__", sys.executable), "utf-8")
        docker.chmod(0o755)
        self.log = tmp / "docker.jsonl"

    def target(self, mode: str, *, container: bool = True, **environ: str) -> HermesTarget:
        driver = self.tmp / f"driver_{mode}.py"
        driver.write_text(
            FAKE_DRIVER.replace("__MODE__", mode).replace("__SOURCE__", SOURCE_IN), "utf-8"
        )
        return HermesTarget(
            Surface(kind="hermes_home", root=str(self.base), include=(SOUL_FILE, CONFIG_FILE)),
            PriceTableMeter(),
            model=MODEL,
            python=Path(sys.executable),
            source=self.export,
            sandbox="none",
            container=container,
            watch_every_s=0.2,
            environ={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "ANTHROPIC_API_KEY": KEY,
                "OTHER_TOKEN": "tok-abcdefgh-12345",
                "FAKE_DOCKER_LOG": str(self.log),
                "FAKE_DRIVER": str(driver),
                **environ,
            },
        )

    async def variant(self, target: HermesTarget) -> Variant:
        return await target.build(
            self.base, Arm(id="base", kind="base", fingerprint="f"), self.variant_dir
        )

    def case(self, *, agent_timeout_s: float | None = 900.0) -> CaseInput:
        return CaseInput(
            case_id="t1",
            prompt="Make the file /app/done.txt.",
            workdir=str(self.workdir),
            container=Environment(
                container="ahc-tb2-1-t1-ff", workdir="/app", agent_timeout_s=agent_timeout_s
            ),
        )

    async def run_case(
        self, mode: str, *, timeout_s: float = 60.0, max_cost_usd: float | None = None, **more: Any
    ) -> RunOutcome:
        target = self.target(mode)
        limits = Limits(timeout_s=timeout_s, max_cost_usd=max_cost_usd)
        return await target.run_case(await self.variant(target), self.case(**more), limits)

    def asked(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.log.read_text("utf-8").splitlines()]

    def trace(self) -> list[dict[str, Any]]:
        lines = trace_file(self.workdir).read_text("utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def outcome(self) -> dict[str, Any]:
        return next(r for r in self.trace() if r["kind"] == "outcome")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestCommands:
    def test_given_a_container_when_the_driver_is_started_then_the_key_is_named_not_written(
        self,
    ) -> None:
        assert driver_command("c1", "/app", 840.0, "ANTHROPIC_API_KEY") == [
            "docker",
            "exec",
            "--workdir",
            "/app",
            "--env",
            f"HERMES_HOME={HOME_IN}",
            "--env",
            "HERMES_YOLO_MODE=1",
            "--env",
            "ANTHROPIC_API_KEY",
            "c1",
            RUNTIME_PYTHON,
            "-B",
            DRIVER_IN,
            "--task-file",
            TASK_IN,
            "--cwd",
            "/app",
            "--run-budget-s",
            "840",
            "--source",
            SOURCE_IN,
            "--pid-file",
            PID_IN,
        ]

    def test_given_other_credentials_when_the_drivers_command_is_run_then_only_the_key_is_kept(
        self,
    ) -> None:
        environ = {"PATH": "/usr/bin", "OPENAI_API_KEY": "sk-other-0123456789", "GH_TOKEN": "x" * 9}
        assert docker_environment(environ, "ANTHROPIC_API_KEY", KEY) == {
            "PATH": "/usr/bin",
            "ANTHROPIC_API_KEY": KEY,
        }


class TestRunInContainer:
    async def test_given_a_staged_container_when_run_then_the_turn_runs_inside_it(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok", timeout_s=1000.0)
        asked = world.asked()
        container = "ahc-tb2-1-t1-ff"
        assert asked[0]["argv"][:2] + asked[0]["argv"][-2:] == [
            "exec",
            container,
            RUNTIME_PYTHON,
            "-V",
        ]
        assert asked[1]["archive"] == [
            "driver.py",
            "home/.hermes/SOUL.md",
            "home/.hermes/config.yaml",
            "task.txt",
        ]
        assert asked[2]["archive"] == ["agent", "agent/loop.py", "run_agent.py"]
        assert asked[3]["argv"] == driver_command(container, "/app", 840.0, "ANTHROPIC_API_KEY")[1:]
        assert asked[4]["argv"][-4:] == [RUNTIME_PYTHON, "-c", KILL, PID_IN]
        assert len(asked) == 5
        assert outcome == RunOutcome(
            output="All done.",
            usage=(
                UsageRow(
                    model=MODEL, input_tokens=1000, output_tokens=100, cache_write_tokens=4000
                ),
                UsageRow(model=MODEL, input_tokens=200, output_tokens=50, cached_input_tokens=5000),
            ),
            trace_path=str(trace_file(world.workdir)),
            facts={
                "steps": 1,
                "repeated_tool_calls": 1,
                "tool_errors": 0,
                "tool_errors_unrecovered": 0,
                "errors_dropped": 0,
                "claimed_done_after_error": False,
                "repeated_tool_results": 1,
                "announced_then_stopped": False,
                "iterations": 2,
                "max_turns": 200,
                "budget_reached": False,
                "notice_shown": False,
                "final_call": False,
                "final_call_tools": [],
                "first_write": None,
                "tool_calls": 2,
                "agent_timed_out": False,
                "deliverable_written": True,
                "model_calls": 2,
            },
        )

    async def test_given_a_run_when_docker_is_asked_then_the_key_reaches_one_process_by_name(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        asked = world.asked()
        assert [a["has_key"] for a in asked] == [False, False, False, True, False]
        assert [a["secret_names"] for a in asked] == [[], [], [], ["ANTHROPIC_API_KEY"], []]
        assert not [a for a in asked if any(KEY in word for word in a["argv"])]
        assert not [a for a in asked if any("PYTHONPATH" in word for word in a["argv"])]

    async def test_given_a_tool_result_holding_the_key_when_run_then_the_trace_does_not(
        self, world: World
    ) -> None:
        await world.run_case("leak")
        text = trace_file(world.workdir).read_text("utf-8")
        assert KEY not in text
        assert "and the key is [redacted]" in text
        assert "tok-abcdefgh-12345" not in text

    async def test_given_a_source_arm_when_run_then_its_clone_is_what_is_copied_in(
        self, world: World
    ) -> None:
        clone = world.tmp / "run" / "hermes-sources" / "e1-a1"
        (clone / "agent").mkdir(parents=True)
        (clone / "run_agent.py").write_text("# pristine\n", "utf-8")
        (clone / "agent" / "loop.py").write_text("# the arm's change\n", "utf-8")
        (clone / "agent" / "budget_notice.py").write_text("# new in the arm\n", "utf-8")
        target = world.target("ok")
        base = await world.variant(target)
        variant = base.model_copy(update={"handle": {**base.handle, "source": str(clone)}})
        await target.run_case(variant, world.case(), Limits(timeout_s=60.0))
        assert world.asked()[2]["archive"] == [
            "agent",
            "agent/budget_notice.py",
            "agent/loop.py",
            "run_agent.py",
        ]
        assert world.trace()[0]["source"] == "variant"

    async def test_given_modules_loaded_from_elsewhere_when_run_then_the_cell_fails(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="the variant's source was not what ran: run_agent"):
            await world.run_case("stray")

    async def test_given_a_run_that_outlasts_the_tasks_time_when_run_then_it_is_cut_and_returned(
        self, world: World
    ) -> None:
        outcome = await world.run_case("hang", agent_timeout_s=1.0)
        assert outcome.facts == {
            "steps": 0,
            "repeated_tool_calls": 0,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "announced_then_stopped": False,
            "agent_timed_out": True,
            "deliverable_written": False,
            "model_calls": 1,
        }
        assert outcome.usage == (UsageRow(model=MODEL, input_tokens=1000, output_tokens=100),)
        assert world.outcome()["stop"] == "timeout"
        assert world.asked()[-1]["argv"][-3:] == ["-c", KILL, PID_IN]
        assert world.trace()[0]["run_budget_s"] == 0.9

    async def test_given_a_run_past_its_cost_ceiling_when_run_then_it_is_stopped_and_priced(
        self, world: World
    ) -> None:
        outcome = await world.run_case("costly", max_cost_usd=0.05)
        assert world.outcome()["stop"].startswith("cost_ceiling: 0.2090 of 0.0500 USD")
        assert PriceTableMeter().cost(outcome.usage) == pytest.approx(0.209)
        assert world.asked()[-1]["argv"][-3:] == ["-c", KILL, PID_IN]

    async def test_given_a_turn_hermes_reports_as_failed_when_run_then_the_cell_fails(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="hermes reported: HTTP 401"):
            await world.run_case("failed")

    async def test_given_a_container_without_the_runtime_when_run_then_nothing_is_copied_in(
        self, world: World
    ) -> None:
        target = world.target("ok", FAKE_DOCKER_NO_RUNTIME="1")
        with pytest.raises(TargetError, match="the container has no hermes runtime"):
            await target.run_case(await world.variant(target), world.case(), Limits(timeout_s=60.0))
        assert [a["argv"][-1] for a in world.asked()] == ["-V", PID_IN]


class TestWhereItRuns:
    def test_given_a_container_target_when_asked_then_it_says_the_container_holds_each_run(
        self, world: World
    ) -> None:
        assert world.target("ok").confinement() == (
            "container: each case runs hermes inside the container the benchmark staged for "
            "it, never on this machine; the container mounts no folder of this machine and the "
            "provider key reaches the one driver process by name"
        )

    async def test_given_a_container_target_when_a_case_has_no_container_then_it_is_refused(
        self, world: World
    ) -> None:
        target = world.target("ok")
        plain = world.case().model_copy(update={"container": None})
        with pytest.raises(TargetError, match="the case was staged without one"):
            await target.run_case(await world.variant(target), plain, Limits(timeout_s=60.0))
        assert not world.log.exists()

    async def test_given_a_host_target_when_a_variant_enables_the_terminal_then_it_is_refused(
        self, world: World
    ) -> None:
        target = world.target("ok", container=False)
        with pytest.raises(TargetError, match="refused: terminal"):
            await world.variant(target)

    async def test_given_a_host_target_when_a_case_is_staged_in_a_container_then_it_is_refused(
        self, world: World
    ) -> None:
        (world.base / CONFIG_FILE).write_text(
            CONFIG.replace("cli: [terminal, file]", "cli: [file]"), "utf-8"
        )
        target = world.target("ok", container=False)
        with pytest.raises(TargetError, match=r"runs\s+there only when target_options\.runs_in"):
            await target.run_case(await world.variant(target), world.case(), Limits(timeout_s=60.0))
        assert not world.log.exists()
