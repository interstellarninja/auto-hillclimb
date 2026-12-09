"""The hermes target against a stand-in driver: no hermes, no network, no key that works."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.benchmarks.lab.reading import PackageReader
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.targets.hermes import (
    CONFIG_FILE,
    SOUL_FILE,
    HermesTarget,
    sweep_stale_roots,
)
from auto_hillclimb.adapters.targets.hermes.adapter import REDACTED, ROOT_PREFIX, state_db_usage
from auto_hillclimb.adapters.targets.hermes.process import (
    GUARDED,
    seatbelt_available,
    seatbelt_profile,
)
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    FileChange,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)
from auto_hillclimb.services.metering import PriceTableMeter

MODEL = "claude-sonnet-5-5"
KEY = "sk-test-0123456789abcdef-never-a-real-key"
SOUL = "You are a careful analyst.\n"
CONFIG = """\
platform_toolsets:
  cli: [file]
agent:
  max_turns: 40
  reasoning_effort: low
model:
  default: claude-sonnet-5-5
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
MEMO = "# Memo\n\nThe ratio is **4.2x** against a limit of 4.0x.\n\n- one\n- two\n"

#: Plays the hermes driver. MODE picks what it does; what it saw lands in REPORT (when it can
#: write there) and in a ``probe`` record on its stdout.
FAKE = r"""
import json, os, pathlib, sqlite3, subprocess, sys, time

MODE = "__MODE__"
REPORT = pathlib.Path("__REPORT__")
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
home = pathlib.Path(os.environ["HERMES_HOME"])
key = os.environ.get("ANTHROPIC_API_KEY", "")
seen = {
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "pid": os.getpid(),
    "env": sorted(os.environ),
    "home": os.environ.get("HOME"),
    "hermes_home": str(home),
    "path": os.environ.get("PATH"),
    "has_key": key.startswith("sk-test-"),
    "home_files": sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()),
    "task": pathlib.Path(args["--task-file"]).read_text(),
    "mode_of_root": oct(pathlib.Path(args["--task-file"]).parent.stat().st_mode & 0o777),
}

def emit(**record):
    print(json.dumps(record), flush=True)

def report(**more):
    seen.update(more)
    try:
        REPORT.write_text(json.dumps(seen))
    except OSError:
        pass

def store(fresh, output, read=0, written=0):
    db = sqlite3.connect(home / "state.db")
    db.execute("CREATE TABLE IF NOT EXISTS session_model_usage (session_id TEXT, model TEXT, "
               "task TEXT, input_tokens INT, output_tokens INT, cache_read_tokens INT, "
               "cache_write_tokens INT)")
    db.execute("INSERT INTO session_model_usage VALUES ('s1', 'claude-sonnet-5-5', '', ?, ?, ?, ?)",
               (fresh, output, read, written))
    db.commit()
    db.close()

def finish(text="Wrote the memo.", **usage):
    totals = {"input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 5000,
              "cache_write_tokens": 300, **usage}
    emit(type="result", session_id="s1", exit_code=0, text=text, tokens={}, duration_ms=5)
    emit(type="usage", model="claude-sonnet-5-5", provider="anthropic", api_calls=3,
         completed=True, turn_exit_reason="done", estimated_cost_usd=0.01, **totals)

emit(type="system", subtype="init", model="claude-sonnet-5-5", session_id="")
report()
if MODE in ("ok", "leak", "launchd", "plain_docx"):
    print("a banner line that is not JSON" + (f" {key}" if MODE == "leak" else ""), flush=True)
    emit(type="text", text="Reading the documents.")
    emit(type="tool_use", name="read_file", tool_call_id="t1", input={"path": "documents/a.txt"})
    emit(type="tool_result", name="read_file", tool_call_id="t1", duration_ms=3, is_error=False,
         output="hello" + (f" and the key is {key}" if MODE == "leak" else ""))
    name = "output/memo.docx" if MODE == "plain_docx" else "output/memo.docx.md"
    pathlib.Path(name).write_text('''__MEMO__''')
    if MODE == "leak":
        pathlib.Path("output/notes.md").write_text(f"found a key: {key}\n")
    if MODE == "launchd":
        done = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
        report(launchctl_status=done.returncode, launchctl_said=done.stderr.strip())
    store(1000, 200, 5000, 300)
    emit(type="text", text="Wrote ")
    emit(type="text", text="the memo.")
    finish()
elif MODE == "mismatch":
    store(1000, 200, 5000, 300)
    finish(input_tokens=999)
elif MODE == "no_store":
    finish()
elif MODE == "hang":
    inside = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    leave = "import os, time; os.setsid(); time.sleep(600)"
    outside = subprocess.Popen([sys.executable, "-c", leave, args["--task-file"]])
    report(children=[inside.pid, outside.pid])
    emit(type="text", text="thinking")
    time.sleep(600)
elif MODE == "crash":
    print("Traceback: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
elif MODE == "failed":
    emit(type="result", session_id="s1", exit_code=1, text="", tokens={}, duration_ms=5,
         error="HTTP 401: invalid x-api-key")
    sys.exit(1)
elif MODE == "costly":
    store(900000, 100000)
    report()
    time.sleep(600)
elif MODE == "escape":
    probe = {}
    def attempt(name, fn):
        try:
            fn()
            probe[name] = "done"
        except Exception as exc:
            probe[name] = type(exc).__name__
    attempt("write_report", lambda: REPORT.write_text("x"))
    attempt("write_documents", lambda: pathlib.Path("documents/extra.txt").write_text("x"))
    attempt("write_cell", lambda: pathlib.Path("trace.jsonl").write_text("x"))
    attempt("write_output", lambda: pathlib.Path("output/ok.txt").write_text("x"))
    attempt("read_secret", lambda: pathlib.Path("__SECRET__").read_text())
    attempt("read_documents", lambda: pathlib.Path("documents/a.txt").read_text())
    attempt("launchctl", lambda: subprocess.run(["/bin/launchctl", "list"], capture_output=True))
    attempt("plain_http", lambda: __import__("socket").create_connection(("127.0.0.1", 9), 1))
    emit(type="probe", **probe)
    finish()
"""


def surface(root: Path) -> Surface:
    return Surface(kind="hermes_home", root=str(root), include=(SOUL_FILE, CONFIG_FILE))


class World:
    """A base home, a run directory, a staged case and a stand-in driver under one folder."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.base = tmp / "base"
        self.base.mkdir()
        (self.base / SOUL_FILE).write_text(SOUL, "utf-8")
        (self.base / CONFIG_FILE).write_text(CONFIG, "utf-8")
        self.run = tmp / "run"
        self.variant_dir = self.run / "variants" / "base"
        self.workdir = self.run / "work" / "base" / "c1" / "t0"
        (self.workdir / "documents").mkdir(parents=True)
        (self.workdir / "documents" / "a.txt").write_text("hello\n", "utf-8")
        self.temp = tmp / "temp"
        self.temp.mkdir()
        self.report = tmp / "called.json"
        #: A file the child was not given. The sandbox's read rule covers ``/Users``, and a
        #: pytest folder is usually elsewhere, so the canary is this project's own file.
        self.secret = Path(__file__).resolve().parents[2] / "pyproject.toml"

    def driver(self, mode: str) -> Path:
        path = self.tmp / f"driver_{mode}.py"
        path.write_text(
            FAKE.replace("__MODE__", mode)
            .replace("__REPORT__", str(self.report))
            .replace("__MEMO__", MEMO)
            .replace("__SECRET__", str(self.secret)),
            "utf-8",
        )
        return path

    def target(self, mode: str, **more: Any) -> HermesTarget:
        options: dict[str, Any] = {
            "model": MODEL,
            "python": Path(sys.executable),
            "render_docx": write_docx,
            "driver": self.driver(mode),
            "sandbox": "none",
            "environ": {"ANTHROPIC_API_KEY": KEY, "OTHER_TOKEN": "tok-abcdefgh-12345"},
            "temp_parent": self.temp,
            "watch_every_s": 0.2,
            **more,
        }
        return HermesTarget(surface(self.base), PriceTableMeter(), **options)

    async def variant(self, target: HermesTarget) -> Variant:
        arm = Arm(id="base", kind="base", fingerprint="f")
        return await target.build(self.base, arm, self.variant_dir)

    def case(self) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt="Compare the certificate with the covenants.",
            context="Write the deliverable into `output/` as `memo.docx`.",
            workdir=str(self.workdir),
            files=("documents/a.txt",),
        )

    async def run_case(self, mode: str, *, timeout_s: float = 60.0, **more: Any) -> RunOutcome:
        target = self.target(mode, **more)
        return await target.run_case(
            await self.variant(target), self.case(), Limits(timeout_s=timeout_s)
        )

    def seen(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.report.read_text("utf-8"))
        return loaded

    def trace(self) -> list[dict[str, Any]]:
        lines = (self.workdir / "trace.jsonl").read_text("utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def outcome(self) -> dict[str, Any]:
        return next(r for r in self.trace() if r["kind"] == "outcome")

    def roots(self) -> list[str]:
        return sorted(p.name for p in self.temp.iterdir())


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pids: list[int], within_s: float = 5.0) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if not any(alive(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestBuild:
    async def test_given_an_arm_when_built_then_the_variant_is_the_base_with_the_change(
        self, world: World
    ) -> None:
        target = world.target("ok")
        arm = Arm(
            id="r1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path=SOUL_FILE, content="You are thorough.\n"),),
            fingerprint="f",
        )
        variant = await target.build(world.base, arm, world.variant_dir)
        built = Path(variant.root)
        assert sorted(p.name for p in built.iterdir()) == [SOUL_FILE, CONFIG_FILE]
        assert (built / SOUL_FILE).read_text("utf-8") == "You are thorough.\n"
        assert (built / CONFIG_FILE).read_text("utf-8") == CONFIG
        assert len(variant.handle["fingerprint"]) == 64
        base = await target.build(world.base, Arm(id="b", kind="base", fingerprint="f"), built)
        assert base.handle["fingerprint"] != variant.handle["fingerprint"]

    @pytest.mark.parametrize(
        ("old", "new", "reason"),
        [
            ("cli: [file]", "cli: [file, terminal]", "refused: terminal"),
            ("cli: [file]", "cli: [todo]", "the toolsets must include file"),
            ("provider: anthropic", "provider: openrouter", "exactly as the base home has them"),
            ("default: claude-sonnet-5-5", "default: claude-opus-5", "exactly as the base home"),
            ("adopt_external_logins: false", "adopt_external_logins: true", "exactly as the base"),
            ("    enabled: false\ntelemetry", "    enabled: true\ntelemetry", "auxiliary"),
            ("max_turns: 40", "max_turns: 4000", "agent.max_turns must be a whole number 1..200"),
            ("reasoning_effort: low", "reasoning_effort: ultra", "agent.reasoning_effort must be"),
            ("updates:\n  check: false\n", "", "exactly as the base home has them: updates"),
            ("updates:", "mcp_servers:\n  x: {command: sh}\nupdates:", "may not set: mcp_servers"),
            ("updates:", "hooks:\n  pre: [sh]\nupdates:", "may not set: hooks"),
            ("agent:", "agent:\n  run_budget_seconds: 9", "only budget_\\* keys"),
        ],
    )
    async def test_given_a_config_that_says_more_than_a_variant_may_when_built_then_it_is_refused(
        self, world: World, old: str, new: str, reason: str
    ) -> None:
        assert old in CONFIG
        arm = Arm(
            id="r1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path=CONFIG_FILE, content=CONFIG.replace(old, new)),),
            fingerprint="f",
        )
        with pytest.raises(ArmRefused, match=reason):
            await world.target("ok").build(world.base, arm, world.variant_dir)

    async def test_given_an_arm_that_removes_the_persona_when_built_then_it_is_refused(
        self, world: World
    ) -> None:
        arm = Arm(
            id="r1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path=SOUL_FILE, content=None),),
            fingerprint="f",
        )
        with pytest.raises(TargetError, match=r"no file SOUL\.md"):
            await world.target("ok").build(world.base, arm, world.variant_dir)


class TestRunCase:
    async def test_given_a_run_that_writes_markdown_when_it_ends_then_a_word_file_is_collected(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert outcome.artifacts == ("output/memo.docx",)
        assert outcome.output == "Wrote the memo."
        assert outcome.cost_usd is None
        assert outcome.trace_path == str(world.workdir / "trace.jsonl")
        text = PackageReader().read_as_text(world.workdir / "output" / "memo.docx")
        assert "The ratio is 4.2x against a limit of 4.0x." in text
        assert (world.workdir / "sources" / "memo.docx.md").read_text("utf-8") == MEMO
        assert world.outcome()["converted_to_docx"] == ["output/memo.docx"]

    async def test_given_text_written_straight_to_a_docx_name_when_it_ends_then_it_is_rendered(
        self, world: World
    ) -> None:
        outcome = await world.run_case("plain_docx")
        assert outcome.artifacts == ("output/memo.docx",)
        assert (world.workdir / "output" / "memo.docx").read_bytes()[:4] == b"PK\x03\x04"
        assert world.outcome()["converted_to_docx"] == ["output/memo.docx"]

    async def test_given_a_run_when_it_ends_then_usage_is_the_stores_rows_priced_by_the_meter(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert outcome.usage == (
            UsageRow(
                model=MODEL,
                input_tokens=1000,
                output_tokens=200,
                cached_input_tokens=5000,
                cache_write_tokens=300,
            ),
        )
        recorded = world.outcome()
        assert (recorded["usage_source"], recorded["usage_agrees"]) == ("state.db", True)
        # 1000 x $2 + 200 x $10 + 5000 x $0.10 + 300 x $2.50, per million tokens.
        assert recorded["cost_usd"] == pytest.approx(0.00525)
        assert recorded["hermes_estimated_cost_usd"] == 0.01

    async def test_given_totals_that_differ_from_the_store_when_it_ends_then_the_trace_says_so(
        self, world: World
    ) -> None:
        outcome = await world.run_case("mismatch")
        recorded = world.outcome()
        assert outcome.usage[0].input_tokens == 1000
        assert recorded["reported_totals"]["input_tokens"] == 999
        assert recorded["usage_agrees"] is False

    async def test_given_no_store_when_it_ends_then_usage_is_what_the_stream_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("no_store")
        assert [(u.model, u.input_tokens, u.cached_input_tokens) for u in outcome.usage] == [
            (MODEL, 1000, 5000)
        ]
        assert world.outcome()["usage_source"] == "stream"

    async def test_given_a_run_when_started_then_the_child_gets_a_throwaway_home_and_the_case(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["home"]).parent
        assert root.parent == world.temp.resolve()
        assert root.name.startswith(f"{ROOT_PREFIX}{os.getpid()}-")
        assert seen["mode_of_root"] == "0o700"
        assert seen["hermes_home"] == str(root / "home" / ".hermes")
        assert seen["cwd"] == str(world.workdir.resolve())
        assert seen["home_files"] == [SOUL_FILE, CONFIG_FILE]
        # The operating system adds a name of its own (``__CF...``) to every process.
        assert [name for name in seen["env"] if not name.startswith("__")] == [
            "ANTHROPIC_API_KEY",
            "HERMES_HOME",
            "HOME",
            "LANG",
            "PATH",
            "PYTHONDONTWRITEBYTECODE",
            "TMPDIR",
        ]
        assert seen["path"] == f"{root / 'guard'}:/usr/bin:/bin"
        assert seen["has_key"] is True
        assert seen["task"].startswith(
            "Compare the certificate with the covenants.\n\n"
            "Write the deliverable into `output/` as `memo.docx`.\n\n"
            "Your file tools write text only."
        )
        assert seen["argv"][-2:] == ["--run-budget-s", "50"]

    async def test_given_a_run_when_traced_then_the_text_is_joined_and_the_surface_is_named(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        trace = world.trace()
        assert [r["kind"] for r in trace] == [
            "run",
            "system",
            "stdout",
            "text",
            "tool_use",
            "tool_result",
            "text",
            "result",
            "usage",
            "outcome",
        ]
        assert (trace[0]["system"], trace[0]["sandbox"]) == (SOUL.strip(), "none")
        assert (trace[0]["toolsets"], trace[0]["max_turns"]) == (["file"], 40)
        assert [r["text"] for r in trace if r["kind"] == "text"] == [
            "Reading the documents.",
            "Wrote the memo.",
        ]
        assert trace[-1]["deliverables"] == ["output/memo.docx"]
        assert (trace[-1]["stop"], trace[-1]["error"]) == ("ended", "")


class TestNothingIsLeftBehind:
    async def test_given_a_run_that_ends_when_it_returns_then_the_home_is_removed(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert world.roots() == []
        assert world.outcome()["home_removed"] is True

    async def test_given_a_driver_that_crashes_when_it_returns_then_the_home_is_removed(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match=r"hermes ended \(status 3\) without a result"):
            await world.run_case("crash")
        assert world.roots() == []
        trace = world.trace()
        assert next(r for r in trace if r["kind"] == "stderr")["tail"] == [
            "Traceback: something broke"
        ]
        assert trace[-1]["home_removed"] is True

    async def test_given_a_turn_the_provider_refused_when_it_returns_then_it_is_a_crashed_cell(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="hermes reported: HTTP 401: invalid x-api-key"):
            await world.run_case("failed")
        assert world.roots() == []

    async def test_given_a_hung_run_when_the_deadline_passes_then_it_and_its_children_are_killed(
        self, world: World
    ) -> None:
        started = time.monotonic()
        with pytest.raises(TargetError, match="killed at its deadline of 1s"):
            await world.run_case("hang", timeout_s=6.0)
        assert time.monotonic() - started < 15
        seen = world.seen()
        assert len(seen["children"]) == 2
        assert gone([seen["pid"], *seen["children"]])
        assert world.roots() == []
        assert world.outcome()["stop"] == "timeout"

    async def test_given_a_run_the_engine_cancels_when_cancelled_then_nothing_survives(
        self, world: World
    ) -> None:
        target = world.target("hang")
        variant = await target.build(
            world.base, Arm(id="base", kind="base", fingerprint="f"), world.variant_dir
        )
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                target.run_case(variant, world.case(), Limits(timeout_s=600.0)), 1.5
            )
        seen = world.seen()
        assert gone([seen["pid"], *seen["children"]])
        assert world.roots() == []
        assert world.outcome() == {
            "seq": world.outcome()["seq"],
            "t": world.outcome()["t"],
            "kind": "outcome",
            "stop": "cancelled",
            "home_removed": True,
        }

    async def test_given_a_run_that_spends_past_its_ceiling_when_watched_then_it_is_stopped(
        self, world: World
    ) -> None:
        outcome = await world.run_case("costly", max_agent_cost_usd=0.50)
        assert [(u.input_tokens, u.output_tokens) for u in outcome.usage] == [(900000, 100000)]
        recorded = world.outcome()
        assert recorded["stop"] == "cost_ceiling: 2.8000 of 0.5000 USD"
        assert recorded["usage_source"] == "state.db"
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    def test_given_roots_of_dead_and_living_processes_when_swept_then_only_the_dead_go(
        self, tmp_path: Path
    ) -> None:
        dead = tmp_path / f"{ROOT_PREFIX}999999-abc"
        mine = tmp_path / f"{ROOT_PREFIX}{os.getpid()}-abc"
        other = tmp_path / "something-else"
        for folder in (dead, mine, other):
            (folder / "home").mkdir(parents=True)
        assert sweep_stale_roots(tmp_path) == [dead.name]
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted([mine.name, other.name])


class TestTheKeyStaysInTheProcess:
    async def test_given_a_run_that_prints_the_key_when_traced_then_the_trace_never_holds_it(
        self, world: World
    ) -> None:
        await world.run_case("leak")
        trace = (world.workdir / "trace.jsonl").read_text("utf-8")
        assert KEY not in trace
        assert f"a banner line that is not JSON {REDACTED}" in trace
        assert f"hello and the key is {REDACTED}" in trace

    async def test_given_a_run_that_writes_the_key_when_it_ends_then_no_file_of_the_run_holds_it(
        self, world: World
    ) -> None:
        await world.run_case("leak")
        holding = [
            path.relative_to(world.tmp).as_posix()
            for folder in (world.run, world.temp)
            for path in folder.rglob("*")
            if path.is_file() and KEY.encode() in path.read_bytes()
        ]
        assert holding == []
        assert (world.workdir / "output" / "notes.md").read_text("utf-8") == (
            f"found a key: {REDACTED}\n"
        )
        assert world.outcome()["scrubbed"] == ["output/notes.md"]

    async def test_given_a_run_when_built_and_run_then_the_variant_holds_no_secret_and_no_env_file(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert sorted(p.name for p in world.variant_dir.iterdir()) == [SOUL_FILE, CONFIG_FILE]
        assert ".env" not in world.seen()["home_files"]

    async def test_given_no_key_when_a_case_is_run_then_it_is_refused_before_anything_starts(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="ANTHROPIC_API_KEY is not set") as refused:
            await world.run_case("ok", environ={})
        assert world.roots() == []
        assert not world.report.exists()
        assert refused.value.usage == ()

    async def test_given_a_temp_folder_inside_the_run_directory_when_run_then_it_is_refused(
        self, world: World
    ) -> None:
        inside = world.run / "tmp"
        inside.mkdir(parents=True)
        with pytest.raises(TargetError, match="must be outside the run directory"):
            await world.run_case("ok", temp_parent=inside)
        assert not world.report.exists()


class TestNothingPersistentIsRegistered:
    async def test_given_a_run_that_calls_launchctl_when_it_ends_then_the_call_never_ran(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="the agent's process tried to run: launchctl list"):
            await world.run_case("launchd")
        seen = world.seen()
        assert seen["launchctl_status"] == 126
        assert seen["launchctl_said"] == "launchctl: refused in this run"
        assert world.outcome()["guard_tripped"] == ["launchctl list"]
        assert world.roots() == []

    def test_given_the_profile_when_written_then_it_denies_the_programs_that_register_things(
        self, tmp_path: Path
    ) -> None:
        profile = seatbelt_profile(writable=[tmp_path], readable=[tmp_path / "x.py"])
        assert '(deny file-write* (subpath "/"))' in profile
        assert '(deny file-read* (subpath "/Users"))' in profile
        assert "(deny network*)" in profile
        for paths in GUARDED.values():
            for path in paths:
                assert f'(literal "{path}")' in profile
        assert {"launchctl", "crontab", "osascript", "security"} <= set(GUARDED)

    @pytest.mark.skipif(not seatbelt_available(), reason="needs macOS sandbox-exec")
    async def test_given_the_sandbox_when_the_child_reaches_outside_then_the_kernel_refuses(
        self, world: World
    ) -> None:
        if not world.secret.resolve().is_relative_to("/Users"):
            pytest.skip("the canary must be under /Users for the read rule to cover it")
        await world.run_case("escape", sandbox="seatbelt")
        probe = next(r for r in world.trace() if r["kind"] == "probe")
        assert {k: v for k, v in probe.items() if k not in ("seq", "t", "kind")} == {
            "write_report": "PermissionError",
            "write_documents": "PermissionError",
            "write_cell": "PermissionError",
            "write_output": "done",
            "read_secret": "PermissionError",
            "read_documents": "done",
            "launchctl": "PermissionError",
            "plain_http": "PermissionError",
        }
        assert world.trace()[0]["sandbox"] == "seatbelt"
        assert world.roots() == []


class TestStateDbUsage:
    def test_given_no_store_or_a_broken_one_when_read_then_there_is_no_usage(
        self, tmp_path: Path
    ) -> None:
        assert state_db_usage(tmp_path) == ()
        (tmp_path / "state.db").write_text("not a database")
        assert state_db_usage(tmp_path) == ()
