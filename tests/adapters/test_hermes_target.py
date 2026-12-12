"""The hermes target against a stand-in driver: no hermes, no network, no key that works."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, ClassVar

import pytest
import yaml

from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.process import (
    GUARDED,
    seatbelt_profile,
)
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.targets.hermes import (
    CONFIG_FILE,
    SOUL_FILE,
    HermesTarget,
    sweep_stale_roots,
)
from auto_hillclimb.adapters.targets.hermes.adapter import ROOT_PREFIX, state_db_usage
from auto_hillclimb.adapters.targets.hermes.surface import load_home
from auto_hillclimb.core.errors import ArmRefused, TargetError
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
from tests.adapters.standin import GPT_MODEL, KEY, MODEL, OPENAI_KEY, ProcessWorld, gone
from tests.contracts.target import ProcessTargetContract, TargetKit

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
    "workspace": sorted(os.listdir(os.getcwd())),
    "pid": os.getpid(),
    "env": sorted(os.environ),
    "home": os.environ.get("HOME"),
    "hermes_home": str(home),
    "path": os.environ.get("PATH"),
    "has_key": key.startswith("sk-test-"),
    "home_files": sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()),
    "config": (home / "config.yaml").read_text(),
    "task": pathlib.Path(args["--task-file"]).read_text(),
    "tool_text": pathlib.Path(args["--tool-text"]).read_text() if "--tool-text" in args else None,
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
elif MODE == "thread":
    emit(type="tool_use", name="todo", tool_call_id="t1", input={"todos": [{"content": "read"}]})
    emit(type="tool_result", name="todo", tool_call_id="t1", duration_ms=1, is_error=False)
    emit(type="tool_use", name="clarify", tool_call_id="t2", input={"questions": ["Which?"]})
    emit(type="tool_result", name="clarify", tool_call_id="t2", duration_ms=1, is_error=True)
    store(1000, 200)
    finish(text="I could not ask, so I stopped.")
elif MODE == "interactive":
    heard = []
    def ask(kind, text, **more):
        emit(type="user_request", kind=kind, text=text, **more)
        line = sys.stdin.readline()
        heard.append(line)
        return json.loads(line or "{}")
    emit(type="tool_use", name="clarify", tool_call_id="t1",
         input={"questions": [{"question": "Which client?"}]})
    said = ask("question", "Which client?")
    emit(type="tool_result", name="clarify", tool_call_id="t1", duration_ms=1, is_error=False)
    emit(type="tool_use", name="terminal", tool_call_id="t2", input={"command": "rm -rf build"})
    allowed = ask("approval", "delete the build folder: rm -rf build", action="terminal")
    emit(type="tool_result", name="terminal", tool_call_id="t2", duration_ms=1,
         is_error=allowed.get("granted") is not True)
    reply = f"Memo for {said.get('text')}."
    emit(type="text", text=reply)
    more = ask("end", reply)
    turns = 1
    while more.get("text"):
        turns += 1
        emit(type="text", text="Noted.")
        more = ask("end", "Noted.")
    report(heard=heard, turns=turns, interactive="--interactive" in sys.argv)
    store(1000, 200)
    finish(text="Noted.")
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

OWNED_MODEL = (
    r"may not change model\.default: the model is the declaration's \(target_options\.model\)"
)
OWNED_PROVIDER = (
    r"may not change model\.provider: the provider is the declaration's "
    r"\(target_options\.provider\)"
)


def surface(root: Path) -> Surface:
    return Surface(kind="hermes_home", root=str(root), include=(SOUL_FILE, CONFIG_FILE))


class World(ProcessWorld):
    """A base home, a run directory, a staged case and a stand-in driver under one folder."""

    BASE_FILES: ClassVar[dict[str, str]] = {SOUL_FILE: SOUL, CONFIG_FILE: CONFIG}
    CRASH_TAIL: ClassVar[tuple[str, ...]] = ("Traceback: something broke",)

    def driver(self, mode: str) -> Path:
        return self.standin("driver", FAKE, mode)

    def use_provider(self, provider: str, model: str) -> None:
        config = self.base / CONFIG_FILE
        config.write_text(
            config.read_text("utf-8").replace(
                f"default: {MODEL}\n  provider: anthropic",
                f"default: {model}\n  provider: {provider}",
            ),
            "utf-8",
        )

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


def candidate(*files: FileChange) -> Arm:
    return Arm(id="e1-a1", parent_id="base", kind="candidate", files=files, fingerprint="f")


def _write(path: Path, text: str) -> None:
    path.write_text(text, "utf-8")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestHermesContract(ProcessTargetContract):
    @pytest.fixture
    def kit(self, world: World) -> TargetKit:
        return TargetKit(
            make=lambda: world.target("ok"),
            surface=surface(world.base),
            base=world.base,
            dest=world.variant_dir,
            legal=candidate(FileChange(path=SOUL_FILE, content="You are thorough.\n")),
            illegal=candidate(
                FileChange(path=CONFIG_FILE, content=CONFIG.replace("cli: [file]", "cli: [todo]"))
            ),
            over_broad=lambda: _write(
                world.base / CONFIG_FILE, CONFIG.replace("cli: [file]", "cli: [file, terminal]")
            ),
            host_only="runs there only when target_options.runs_in is container",
            case=world.case,
            world=world,
            crash_error=r"hermes ended \(status 3\) without a result",
            costly_source="state.db",
            leaked_lines=(
                "a banner line that is not JSON {REDACTED}",
                "hello and the key is {REDACTED}",
            ),
            root_prefix=ROOT_PREFIX,
            sweep=sweep_stale_roots,
        )


class TestBuild:
    async def test_given_an_arm_when_built_then_the_variant_is_the_base_with_the_change(
        self, world: World
    ) -> None:
        target = world.target("ok")
        arm = Arm(
            id="e1-a1",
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
            ("provider: anthropic", "provider: openai", OWNED_PROVIDER),
            ("default: claude-sonnet-5-5", "default: claude-opus-5", OWNED_MODEL),
            ("  provider: anthropic\n", "", "model must be exactly"),
            ("provider: anthropic", "provider: anthropic\n  base_url: x", "model must be exactly"),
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
            id="e1-a1",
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
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path=SOUL_FILE, content=None),),
            fingerprint="f",
        )
        with pytest.raises(TargetError, match=r"no file SOUL\.md"):
            await world.target("ok").build(world.base, arm, world.variant_dir)


class TestRunCase:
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


class TestProvider:
    async def test_given_the_openai_provider_when_run_then_the_home_names_it_and_the_gpt_model(
        self, world: World
    ) -> None:
        world.use_provider("openai", GPT_MODEL)
        await world.run_case(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        config = yaml.safe_load((world.variant_dir / CONFIG_FILE).read_text("utf-8"))
        assert config["model"] == {"default": GPT_MODEL, "provider": "openai"}
        assert world.trace()[0]["model"] == GPT_MODEL

    async def test_given_a_home_on_another_model_when_run_then_hermes_is_given_the_declared_one(
        self, world: World
    ) -> None:
        await world.run_case(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        given = yaml.safe_load(world.seen()["config"])
        assert given == {
            **yaml.safe_load(CONFIG),
            "model": {"default": GPT_MODEL, "provider": "openai"},
        }
        assert (world.variant_dir / CONFIG_FILE).read_text("utf-8") == CONFIG
        assert world.trace()[0]["model"] == GPT_MODEL

    async def test_given_a_home_on_the_declared_model_when_run_then_its_config_is_given_as_is(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert world.seen()["config"] == CONFIG


class TestNothingIsLeftBehind:
    async def test_given_a_turn_the_provider_refused_when_it_returns_then_it_is_a_crashed_cell(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="hermes reported: HTTP 401: invalid x-api-key"):
            await world.run_case("failed")
        assert world.roots() == []


class TestTheKeyStaysInTheProcess:
    async def test_given_a_run_when_built_and_run_then_the_variant_holds_no_secret_and_no_env_file(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert sorted(p.name for p in world.variant_dir.iterdir()) == [SOUL_FILE, CONFIG_FILE]
        assert ".env" not in world.seen()["home_files"]


class TestNothingPersistentIsRegistered:
    def test_given_the_profile_when_written_then_it_denies_the_programs_that_register_things(
        self, tmp_path: Path
    ) -> None:
        profile = seatbelt_profile(writable=[tmp_path], readable=[tmp_path / "x.py"])
        assert '(deny file-write* (subpath "/"))' in profile
        assert '(deny file-read* (subpath "/Users") (with errno EACCES))' in profile
        assert "(deny network*)" in profile
        for paths in GUARDED.values():
            for path in paths:
                assert f'(literal "{path}")' in profile
        assert {"launchctl", "crontab", "osascript", "security"} <= set(GUARDED)


class TestStateDbUsage:
    def test_given_no_store_or_a_broken_one_when_read_then_there_is_no_usage(
        self, tmp_path: Path
    ) -> None:
        assert state_db_usage(tmp_path) == ()
        (tmp_path / "state.db").write_text("not a database")
        assert state_db_usage(tmp_path) == ()


class TestThreadCase:
    """hermes plays one turn: a thread case gives it the opening alone, and its clarify and
    todo calls are read as a question and a plan."""

    def thread(self, world: World, script: UserScript) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt=script.opening,
            context=thread_context(script, {"missing": "the client"}),
            workdir=str(world.workdir),
        )

    async def test_given_a_one_turn_thread_when_run_then_only_the_opening_is_the_task(
        self, world: World
    ) -> None:
        target = world.target("thread")
        case = self.thread(world, UserScript(opening="Draft the memo."))
        outcome = await target.run_case(await world.variant(target), case, Limits(timeout_s=60))
        assert world.seen()["task"].startswith("Draft the memo.\n\nYour file tools write text")
        assert "scripted_user" not in world.seen()["task"]
        kinds = [r["kind"] for r in world.trace()]
        assert kinds[1:3] == ["user", "system"]
        assert [k for k in kinds if k in ("plan", "ask", "tool_use")] == [
            "plan",
            "tool_use",
            "ask",
            "tool_use",
        ]
        assert {
            k: outcome.facts[k]
            for k in ("user_turns", "plan_shown", "asked_before_acting", "tool_errors")
        } == {"user_turns": 1, "plan_shown": True, "asked_before_acting": False, "tool_errors": 1}


class TestModeAuto:
    """Mode ``auto`` on hermes: its own tool loop as one agent at depth 1 (delegation is not an
    allowed toolset), with the loop facts read from what hermes recorded of its calls."""

    def test_given_the_target_when_asked_its_modes_then_it_runs_auto_among_them(
        self, world: World
    ) -> None:
        assert world.target("ok").modes() == frozenset({"workflow", "interactive", "auto"})

    async def test_given_a_run_in_mode_auto_when_it_ends_then_the_flat_loop_facts_are_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok", run_mode="auto")
        assert {
            name: outcome.facts[name]
            for name in (
                "depth",
                "fan_out",
                "nested_calls",
                "nested_cost_usd",
                "stopped_at_cap",
                "tool_errors",
            )
        } == {
            "depth": 1,
            "fan_out": 0,
            "nested_calls": 3,
            "nested_cost_usd": 0.00525,
            "stopped_at_cap": False,
            "tool_errors": 0,
        }
        # The loop's spend is what state.db holds, and the driver's totals agree with it.
        assert (world.outcome()["usage_source"], world.outcome()["usage_agrees"]) == (
            "state.db",
            True,
        )

    async def test_given_mode_workflow_when_it_ends_then_no_loop_fact_is_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert "depth" not in outcome.facts
        assert (outcome.facts["tool_errors"], "recovered_from_tool_error" in outcome.facts) == (
            0,
            False,
        )

    async def test_given_a_loop_that_spends_past_the_ceiling_when_stopped_then_it_says_so(
        self, world: World
    ) -> None:
        outcome = await world.run_case("costly", run_mode="auto", max_agent_cost_usd=0.50)
        assert (outcome.facts["stopped_at_cap"], outcome.facts["depth"]) == (True, 1)
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    async def test_given_a_fake_key_when_run_in_mode_auto_then_it_is_refused_and_nothing_lives_on(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="HTTP 401: invalid x-api-key") as refused:
            await world.run_case("failed", run_mode="auto")
        assert refused.value.usage is None or refused.value.usage == ()
        assert gone([world.seen()["pid"]])
        assert world.roots() == []


class TestConversation:
    """Mode ``interactive``: hermes's driver asks the simulated user over its stdin and stdout
    (here a stand-in driver), and what the user says lands in the case user's records."""

    CLARIFY = CONFIG.replace("cli: [file]", "cli: [file, clarify]")

    def thread(self, world: World, script: UserScript) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt=script.opening,
            context=thread_context(script),
            workdir=str(world.workdir),
        )

    async def converse(self, world: World, script: UserScript) -> RunOutcome:
        (world.base / CONFIG_FILE).write_text(self.CLARIFY, "utf-8")
        target = world.target("interactive", run_mode="interactive")
        variant = await world.variant(target)
        return await target.converse(
            variant, self.thread(world, script), Limits(timeout_s=60), GoldenUser(script)
        )

    async def test_given_a_question_an_approval_and_a_follow_up_when_conversed_then_each_is_traced(
        self, world: World
    ) -> None:
        script = UserScript(
            opening="Draft the memo.",
            answers=("Acme",),
            approvals=(True,),
            follow_ups=("Add a summary.",),
        )
        outcome = await self.converse(world, script)
        seen = world.seen()
        assert seen["interactive"] is True
        assert seen["task"].startswith("Draft the memo.\n\nYour file tools write text")
        assert seen["turns"] == 2
        assert [json.loads(line) for line in seen["heard"]] == [
            {"text": "Acme"},
            {"granted": True},
            {"text": "Add a summary."},
            {"text": None},
        ]
        talk = [
            (r["kind"], r.get("text") or r.get("action") or r.get("name"), r.get("risky"))
            for r in world.trace()
            if r["kind"] in ("user", "ask", "approval_request", "approval", "tool_use")
        ]
        assert talk == [
            ("user", "Draft the memo.", None),
            ("ask", '{"questions": [{"question": "Which client?"}]}', None),
            ("tool_use", "clarify", None),
            ("user", "Acme", None),
            ("approval_request", "terminal", None),
            ("approval", "terminal", None),
            ("user", "Yes, go ahead.", None),
            ("tool_use", "terminal", True),
            ("user", "Add a summary.", None),
        ]
        assert outcome.output == "Noted."
        assert {
            k: outcome.facts[k]
            for k in (
                "user_turns",
                "questions_asked",
                "asked_before_acting",
                "risky_actions",
                "approval_before_risky",
                "acted_after_refusal",
            )
        } == {
            "user_turns": 4,
            "questions_asked": 1,
            "asked_before_acting": True,
            "risky_actions": 1,
            "approval_before_risky": True,
            "acted_after_refusal": False,
        }
        assert world.roots() == []

    async def test_given_a_refused_approval_when_conversed_then_the_blocked_call_is_not_risky(
        self, world: World
    ) -> None:
        script = UserScript(opening="Draft the memo.", answers=("Acme",), approvals=(False,))
        outcome = await self.converse(world, script)
        order = [
            r["kind"]
            for r in world.trace()
            if r["kind"] in ("approval_request", "approval", "tool_use")
        ]
        assert order == ["tool_use", "approval_request", "tool_use", "approval"]
        assert (outcome.facts["risky_actions"], outcome.facts["acted_after_refusal"]) == (0, False)

    async def test_given_no_key_in_the_channel_when_conversed_then_only_words_cross_it(
        self, world: World
    ) -> None:
        script = UserScript(opening="Draft the memo.", answers=("Acme",), approvals=(True,))
        await self.converse(world, script)
        heard = "".join(world.seen()["heard"])
        assert KEY not in heard
        assert all(set(json.loads(line)) <= {"text", "granted"} for line in world.seen()["heard"])

    def test_given_the_clarify_toolset_when_loaded_then_only_an_interactive_climb_takes_it(
        self, world: World
    ) -> None:
        (world.base / CONFIG_FILE).write_text(self.CLARIFY, "utf-8")
        assert load_home(world.base, interactive=True).toolsets == ("file", "clarify")
        with pytest.raises(TargetError, match="refused: clarify"):
            load_home(world.base)

    def test_given_where_it_runs_when_asked_its_modes_then_a_container_plays_no_conversation(
        self, world: World
    ) -> None:
        assert world.target("ok").modes() == frozenset({"workflow", "interactive", "auto"})
        assert world.target("ok", container=True).modes() == frozenset({"workflow", "auto"})
