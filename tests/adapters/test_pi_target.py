"""The pi target against a stand-in pi: no Node, no pi, no network, no key that works."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, ClassVar

import pytest
import yaml

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.pi import (
    APPEND_FILE,
    ROOT_PREFIX,
    SETTINGS_FILE,
    SYSTEM_FILE,
    PiTarget,
    sweep_stale_roots,
)
from auto_hillclimb.adapters.targets.pi.factory import (
    PI_EXPORT_ENV,
    PI_NODE_ENV,
    SOURCE_CLI,
    create,
)
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.modes import refuse_mode
from auto_hillclimb.core.ports import Conversing, UserSimulator
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    FileChange,
    Limits,
    Manifest,
    RunOutcome,
    Surface,
    UsageRow,
)
from auto_hillclimb.core.users import UserReply, UserRequest
from auto_hillclimb.services.metering import PriceTableMeter, Pricing
from auto_hillclimb.steering.workflow import run_workflow
from tests.adapters.standin import GPT_MODEL, KEY, MODEL, OPENAI_KEY, ProcessWorld, gone
from tests.contracts.target import ProcessTargetContract, TargetKit

APPEND = "You are a careful analyst.\n"
SETTINGS: dict[str, Any] = {
    "defaultProvider": "anthropic",
    "defaultModel": MODEL,
    "defaultThinkingLevel": "low",
    "defaultTools": ["read", "write", "edit", "ls"],
    "cacheWarming": "off",
    "compaction": {"enabled": False},
    "enableAnalytics": False,
    "defaultProjectTrust": "never",
    "packages": [],
    "extensions": [],
    "skills": [],
    "prompts": [],
    "themes": [],
}
SETTINGS_TEXT = json.dumps(SETTINGS, indent=2) + "\n"
MEMO = "# Memo\n\nThe ratio is **4.2x** against a limit of 4.0x.\n\n- one\n- two\n"
USAGE = {"input": 1000, "output": 200, "cacheRead": 5000, "cacheWrite": 300}

#: Plays ``pi --mode json``. MODE picks what it does; what it saw lands in REPORT (when it can
#: write there) and in a ``probe`` record on its stdout.
FAKE = r"""
import json, os, pathlib, subprocess, sys, time

MODE = "__MODE__"
REPORT = pathlib.Path("__REPORT__")
argv = sys.argv[1:]
cut = argv.index("--")
flags, message = argv[:cut], argv[cut + 1:]
opts = dict(zip(flags[::2], flags[1::2]))
agent = pathlib.Path(opts["--agent-dir"])
sessions = pathlib.Path(opts["--session-dir"])
key = os.environ.get("ANTHROPIC_API_KEY", "")
seen = {
    "argv": argv,
    "flags": flags,
    "message": message,
    "cwd": os.getcwd(),
    "workspace": sorted(os.listdir(os.getcwd())),
    "pid": os.getpid(),
    "env": sorted(os.environ),
    "home": os.environ.get("HOME"),
    "agent_dir_env": os.environ.get("PI_CODING_AGENT_DIR"),
    "path": os.environ.get("PATH"),
    "has_key": key.startswith("sk-test-"),
    "agent_files": sorted(p.relative_to(agent).as_posix() for p in agent.rglob("*") if p.is_file()),
    "settings": (agent / "settings.json").read_text(),
    "append": (agent / "APPEND_SYSTEM.md").read_text()
    if (agent / "APPEND_SYSTEM.md").exists() else None,
    "mode_of_root": oct(agent.parent.parent.parent.stat().st_mode & 0o777),
}
session = sessions / "s1.jsonl"

def emit(**record):
    print(json.dumps(record), flush=True)

def report(**more):
    seen.update(more)
    try:
        REPORT.write_text(json.dumps(seen))
    except OSError:
        pass

def store(entry):
    with session.open("a") as out:
        out.write(json.dumps(entry) + "\n")

def assistant(text="", usage=None, stop="stop", error=None, save=True, content=None):
    blocks = content or ([{"type": "text", "text": text}] if text else [])
    msg = {"role": "assistant", "content": blocks,
           "api": "anthropic-messages", "provider": "anthropic", "model": "claude-sonnet-5-5",
           "usage": {**{"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                     **(usage or {}), "totalTokens": 0, "cost": {"total": 9.99}},
           "stopReason": stop}
    if error:
        msg["errorMessage"] = error
    emit(type="message_start", message=msg)
    emit(type="message_update", usage=msg["usage"],
         assistantMessageEvent={"type": "text_delta", "contentIndex": 0, "delta": text})
    emit(type="message_end", message=msg)
    if save:
        store({"type": "message", "id": "x", "message": msg})

def tool(name, args, output, is_error=False):
    emit(type="tool_execution_start", toolCallId="t-" + name, toolName=name, args=args)
    emit(type="tool_execution_end", toolCallId="t-" + name, toolName=name,
         result={"content": [{"type": "text", "text": output}], "details": {}}, isError=is_error)

def begin():
    store({"type": "session", "version": 3, "id": "s1", "cwd": os.getcwd()})
    emit(type="session", version=3, id="s1", timestamp="t", cwd=os.getcwd())
    emit(type="agent_start")
    emit(type="turn_start")
    emit(type="message_end", message={"role": "system", "content": "stock prompt\n" + APPEND})
    emit(type="message_end", message={"role": "user", "content": message[0]})

def end():
    emit(type="agent_end", messages=[], willRetry=False)
    emit(type="agent_settled", aborted=False)

APPEND = seen["append"] or ""
try:
    PRIOR = json.loads(REPORT.read_text()).get("runs", [])
except (OSError, ValueError):
    PRIOR = []
report()
if MODE in ("ok", "leak", "launchd", "plain_docx", "mismatch", "no_session"):
    begin()
    print("a banner line that is not JSON" + (f" {key}" if MODE == "leak" else ""), flush=True)
    assistant("Reading the documents.", usage=USAGE_ONE, stop="toolUse")
    tool("read", {"path": "documents/a.txt"},
         "hello" + (f" and the key is {key}" if MODE == "leak" else ""))
    emit(type="turn_end", message={}, toolResults=[])
    name = "output/memo.docx" if MODE == "plain_docx" else "output/memo.docx.md"
    pathlib.Path(name).write_text('''__MEMO__''')
    tool("write", {"path": name, "content": "..."}, "Wrote it")
    if MODE == "leak":
        pathlib.Path("output/notes.md").write_text(f"found a key: {key}\n")
    if MODE == "launchd":
        done = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
        report(launchctl_status=done.returncode, launchctl_said=done.stderr.strip())
    if MODE == "mismatch":
        store({"type": "usage", "kind": "cache_warm", "provider": "anthropic",
               "model": "claude-sonnet-5-5", "usage": {"input": 0, "output": 0, "cacheRead": 7000,
               "cacheWrite": 0}})
    assistant("Wrote the memo.", usage=USAGE_TWO, save=MODE != "no_session")
    emit(type="turn_end", message={}, toolResults=[])
    end()
    if MODE == "no_session":
        session.unlink()
elif MODE in ("talk", "talk_fail"):
    # A conversation: the first run asks a question, a resumed run (--continue) answers it
    # from the session the first run left.
    resumed = "--continue" in flags
    history = session.read_text().splitlines() if session.exists() else []
    report(runs=[*PRIOR, {"resumed": resumed, "message": message[0], "history": len(history),
                          "home": os.environ.get("HOME"), "pid": os.getpid()}])
    if resumed:
        emit(type="session", version=3, id="s1", timestamp="t", cwd=os.getcwd())
        emit(type="agent_start")
        emit(type="message_end", message={"role": "user", "content": message[0]})
    else:
        begin()
    store({"type": "message", "id": "u", "message": {"role": "user", "content": message[0]}})
    if not resumed:
        assistant("Which client is this for?", usage=USAGE_ONE)
    elif MODE == "talk_fail":
        assistant("", stop="error", error="401 invalid x-api-key")
    else:
        pathlib.Path("output/memo.docx.md").write_text("# Memo for the client")
        tool("write", {"path": "output/memo.docx.md", "content": "..."}, "Wrote it")
        assistant(f"Noted: {message[0]}", usage=USAGE_TWO)
    emit(type="turn_end", message={}, toolResults=[])
    end()
elif MODE == "hang":
    begin()
    inside = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    leave = "import os, time; os.setsid(); time.sleep(600)"
    outside = subprocess.Popen([sys.executable, "-c", leave, str(agent)])
    report(children=[inside.pid, outside.pid])
    time.sleep(600)
elif MODE == "crash":
    print("Error: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
elif MODE == "failed":
    begin()
    said = '{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}'
    assistant("", stop="error", error="401 " + said)
    end()
elif MODE == "costly":
    begin()
    assistant("Thinking", usage={"input": 900000, "output": 100000}, stop="toolUse")
    report()
    time.sleep(600)
elif MODE == "turns":
    begin()
    for index in range(6):
        assistant(f"step {index}", usage={"input": 10, "output": 1}, stop="toolUse")
        tool("ls", {"path": "."}, "documents")
        emit(type="turn_end", message={}, toolResults=[])
    report()
    time.sleep(600)
elif MODE == "escape":
    begin()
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
    assistant("Done.", usage=USAGE_ONE)
    end()
"""
USAGE_ONE = {"input": 400, "output": 50, "cacheRead": 2000, "cacheWrite": 300}
USAGE_TWO = {"input": 600, "output": 150, "cacheRead": 3000, "cacheWrite": 0}


def surface(root: Path) -> Surface:
    return Surface(
        kind="pi_agent_folder", root=str(root), include=(APPEND_FILE, SYSTEM_FILE, SETTINGS_FILE)
    )


class World(ProcessWorld):
    """A base agent folder, a run directory, a staged case and a stand-in pi under one
    folder."""

    BASE_FILES: ClassVar[dict[str, str]] = {APPEND_FILE: APPEND, SETTINGS_FILE: SETTINGS_TEXT}
    CRASH_TAIL: ClassVar[tuple[str, ...]] = ("Error: something broke",)

    def pi(self, mode: str) -> Path:
        script = FAKE.replace("USAGE_ONE", json.dumps(USAGE_ONE)).replace(
            "USAGE_TWO", json.dumps(USAGE_TWO)
        )
        return self.standin("pi", script, mode)

    def task_seen(self) -> str:
        return str(self.seen()["message"][0])

    def use_provider(self, provider: str, model: str) -> None:
        settings = {**SETTINGS, "defaultProvider": provider, "defaultModel": model}
        (self.base / SETTINGS_FILE).write_text(json.dumps(settings, indent=2) + "\n", "utf-8")

    def target(self, mode: str, **more: Any) -> PiTarget:
        options: dict[str, Any] = {
            "model": MODEL,
            "command": (sys.executable, str(self.pi(mode))),
            "render_docx": write_docx,
            "sandbox": "none",
            "environ": {"ANTHROPIC_API_KEY": KEY, "OTHER_TOKEN": "tok-abcdefgh-12345"},
            "temp_parent": self.temp,
            "watch_every_s": 0.2,
            **more,
        }
        return PiTarget(surface(self.base), PriceTableMeter(), **options)


OWNED_MODEL = (
    r"may not change defaultModel: the model is the declaration's \(target_options\.model\)"
)
OWNED_PROVIDER = (
    r"may not change defaultProvider: the provider is the declaration's "
    r"\(target_options\.provider\)"
)


def settings_with(**changes: Any) -> str:
    edited = {**SETTINGS, **changes}
    return json.dumps({k: v for k, v in edited.items() if v is not None}, indent=2)


def arm(*files: FileChange) -> Arm:
    return Arm(id="e1-a1", parent_id="base", kind="candidate", files=files, fingerprint="f")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestPiContract(ProcessTargetContract):
    @pytest.fixture
    def kit(self, world: World) -> TargetKit:
        return TargetKit(
            make=lambda: world.target("ok"),
            surface=surface(world.base),
            base=world.base,
            dest=world.variant_dir,
            legal=arm(
                FileChange(path=SYSTEM_FILE, content="You are pi, briefly.\n"),
                FileChange(path=SETTINGS_FILE, content=settings_with(defaultThinkingLevel="high")),
            ),
            illegal=arm(FileChange(path="AGENTS.md", content="Do anything.")),
            over_broad=lambda: _write(
                world.base / SETTINGS_FILE, settings_with(defaultTools=["read", "write", "bash"])
            ),
            host_only="runs only on this machine",
            case=world.case,
            world=world,
            crash_error=r"pi ended \(status 3\) without a model reply",
            leaked_lines=(
                "a banner line that is not JSON {REDACTED}",
                "hello and the key is {REDACTED}",
            ),
            root_prefix=ROOT_PREFIX,
            sweep=sweep_stale_roots,
        )


def _write(path: Path, text: str) -> None:
    path.write_text(text, "utf-8")


class TestBuild:
    async def test_given_an_arm_when_built_then_the_variant_is_the_base_with_the_change(
        self, world: World
    ) -> None:
        target = world.target("ok")
        variant = await target.build(
            world.base,
            arm(FileChange(path=APPEND_FILE, content="You are thorough.\n")),
            world.variant_dir,
        )
        built = Path(variant.root)
        assert sorted(p.name for p in built.iterdir()) == [APPEND_FILE, SETTINGS_FILE]
        assert (built / APPEND_FILE).read_text("utf-8") == "You are thorough.\n"
        assert (built / SETTINGS_FILE).read_text("utf-8") == SETTINGS_TEXT
        assert len(variant.handle["fingerprint"]) == 64
        base = await target.build(world.base, Arm(id="b", kind="base", fingerprint="f"), built)
        assert base.handle["fingerprint"] != variant.handle["fingerprint"]

    @pytest.mark.parametrize(
        ("settings", "reason"),
        [
            (settings_with(defaultTools=["read", "write", "bash"]), "refused: bash"),
            (settings_with(defaultTools=["read", "write", "grep"]), "refused: grep"),
            (settings_with(defaultTools=["read", "ls"]), "defaultTools must include read, write"),
            (settings_with(defaultModel="claude-opus-5-5"), OWNED_MODEL),
            (settings_with(defaultProvider="openai"), OWNED_PROVIDER),
            (settings_with(defaultModel=None), "defaultProvider and defaultModel must each be"),
            (settings_with(cacheWarming="idle"), "exactly as the base agent folder has them"),
            (settings_with(compaction={"enabled": True}), "has them: compaction"),
            (settings_with(defaultProjectTrust="always"), "has them: defaultProjectTrust"),
            (settings_with(packages=["npm:some-extension"]), "has them: packages"),
            (settings_with(extensions=["./ext.ts"]), "has them: extensions"),
            (settings_with(skills=None), "has them: skills"),
            (settings_with(httpProxy="http://elsewhere:8080"), "may not set: httpProxy"),
            (settings_with(shellPath="/bin/zsh"), "may not set: shellPath"),
            (settings_with(npmCommand=["npm"]), "may not set: npmCommand"),
            (settings_with(defaultThinkingLevel="ultra"), "defaultThinkingLevel must be one of"),
            ("{not json", "is not valid JSON"),
        ],
    )
    async def test_given_settings_that_say_more_than_a_variant_may_when_built_then_refused(
        self, world: World, settings: str, reason: str
    ) -> None:
        with pytest.raises(ArmRefused, match=reason):
            await world.target("ok").build(
                world.base, arm(FileChange(path=SETTINGS_FILE, content=settings)), world.variant_dir
            )

    @pytest.mark.parametrize(
        ("path", "content", "reason"),
        [
            ("models.json", '{"providers": {}}', "may hold only .*; not: models.json"),
            ("extensions/x.ts", "export default () => {}", "not: extensions/x.ts, extensions"),
            ("AGENTS.md", "Do anything.", "not: AGENTS.md"),
            (APPEND_FILE, None, r"no file APPEND_SYSTEM\.md"),
            (APPEND_FILE, "  \n", r"APPEND_SYSTEM\.md is empty"),
            (SYSTEM_FILE, "\n", r"SYSTEM\.md is empty"),
        ],
    )
    async def test_given_an_agent_folder_beyond_the_allow_list_when_built_then_refused(
        self, world: World, path: str, content: str | None, reason: str
    ) -> None:
        with pytest.raises(ArmRefused, match=reason):
            await world.target("ok").build(
                world.base, arm(FileChange(path=path, content=content)), world.variant_dir
            )

    @pytest.mark.parametrize("text", ["", "\n  \n"])
    async def test_given_an_empty_append_file_in_the_base_when_run_then_pi_gets_no_addendum(
        self, world: World, text: str
    ) -> None:
        # The explicit stock base: pi's own prompt, nothing appended. pi adds an addendum for
        # any file that is not zero bytes, so the file is not laid at all.
        _write(world.base / APPEND_FILE, text)
        await world.run_case("ok")
        assert world.outcome()["stop"] == "ended"
        assert world.seen()["agent_files"] == [SETTINGS_FILE]
        assert world.trace()[0]["append_system"] == ""

    async def test_given_a_stock_base_when_an_arm_changes_another_file_or_adds_text_then_built(
        self, world: World
    ) -> None:
        _write(world.base / APPEND_FILE, "")
        target = world.target("ok")
        base = await world.variant(target)
        thinking = arm(
            FileChange(path=SETTINGS_FILE, content=settings_with(defaultThinkingLevel="high"))
        )
        built = await target.build(Path(base.root), thinking, world.tmp / "v-thinking")
        assert (Path(built.root) / APPEND_FILE).read_text("utf-8") == ""
        worded = arm(FileChange(path=APPEND_FILE, content="Cite the documents.\n"))
        built = await target.build(Path(base.root), worded, world.tmp / "v-worded")
        assert (Path(built.root) / APPEND_FILE).read_text("utf-8") == "Cite the documents.\n"

    async def test_given_no_append_file_in_the_base_when_built_then_the_climb_cannot_start(
        self, world: World
    ) -> None:
        # A missing file is a wrong or incomplete folder, never read as "stock".
        (world.base / APPEND_FILE).unlink()
        with pytest.raises(
            TargetError, match=r"no file APPEND_SYSTEM\.md; .*empty file"
        ) as refused:
            await world.variant(world.target("ok"))
        assert not isinstance(refused.value, ArmRefused)

    async def test_given_memory_on_a_stock_base_when_run_then_the_notes_alone_are_appended(
        self, world: World
    ) -> None:
        _write(world.base / APPEND_FILE, "")
        (world.base / "memory").mkdir()
        _write(world.base / "memory" / "notes.md", "The limit is 4.0x.\n")
        await world.run_case("ok")
        assert world.seen()["agent_files"] == [APPEND_FILE, SETTINGS_FILE]
        assert "The limit is 4.0x." in world.seen()["append"]

    async def test_given_an_over_broad_base_folder_when_built_then_the_climb_cannot_start(
        self, world: World
    ) -> None:
        (world.base / SETTINGS_FILE).write_text(
            settings_with(defaultTools=["read", "write", "bash"])
        )
        with pytest.raises(TargetError, match="refused: bash") as refused:
            await world.variant(world.target("ok"))
        assert not isinstance(refused.value, ArmRefused)


class TestRunCase:
    async def test_given_a_run_when_it_ends_then_usage_is_one_row_per_call_read_both_ways(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert outcome.usage == (
            UsageRow(
                model=MODEL,
                input_tokens=400,
                output_tokens=50,
                cached_input_tokens=2000,
                cache_write_tokens=300,
            ),
            UsageRow(
                model=MODEL,
                input_tokens=600,
                output_tokens=150,
                cached_input_tokens=3000,
                cache_write_tokens=0,
            ),
        )
        recorded = world.outcome()
        both = {
            "input_tokens": 1000,
            "output_tokens": 200,
            "cache_read_tokens": 5000,
            "cache_write_tokens": 300,
        }
        assert (recorded["usage_source"], recorded["usage_agrees"]) == ("session", True)
        assert (recorded["stream_totals"], recorded["session_totals"]) == (both, both)
        # 1000 x $2 + 200 x $10 + 5000 x $0.10 + 300 x $2.50, per million tokens; pi's own
        # cost figure (9.99 a call in the stand-in) is never read.
        assert recorded["cost_usd"] == pytest.approx(0.00525)

    async def test_given_a_session_that_holds_a_call_the_stream_did_not_when_read_then_it_counts(
        self, world: World
    ) -> None:
        outcome = await world.run_case("mismatch")
        recorded = world.outcome()
        assert [u.cached_input_tokens for u in outcome.usage] == [2000, 7000, 3000]
        assert recorded["usage_source"] == "session"
        assert recorded["usage_agrees"] is False
        assert recorded["session_totals"]["cache_read_tokens"] == 12000
        assert recorded["stream_totals"]["cache_read_tokens"] == 5000

    async def test_given_no_session_file_when_it_ends_then_usage_is_what_the_stream_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("no_session")
        assert [u.input_tokens for u in outcome.usage] == [400, 600]
        assert (world.outcome()["usage_source"], world.outcome()["usage_agrees"]) == (
            "stream",
            False,
        )

    async def test_given_a_run_when_started_then_pi_gets_a_throwaway_folder_and_pinned_flags(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        home = Path(seen["home"])
        root = home.parent
        assert root.parent == world.temp.resolve()
        assert root.name.startswith(f"{ROOT_PREFIX}{os.getpid()}-")
        assert seen["mode_of_root"] == "0o700"
        assert seen["agent_dir_env"] == str(home / ".pi" / "agent")
        assert seen["cwd"] == str(world.workdir.resolve())
        assert seen["agent_files"] == [APPEND_FILE, SETTINGS_FILE]
        # The operating system adds a name of its own (``__CF...``) to every process.
        assert [name for name in seen["env"] if not name.startswith("__")] == [
            "ANTHROPIC_API_KEY",
            "HOME",
            "LANG",
            "PATH",
            "PI_CODING_AGENT_DIR",
            "PI_OFFLINE",
            "PI_SKIP_VERSION_CHECK",
            "TMPDIR",
        ]
        assert seen["path"] == f"{root / 'guard'}:/usr/bin:/bin"
        assert seen["has_key"] is True
        assert seen["flags"] == [
            "--mode",
            "json",
            "--agent-dir",
            str(home / ".pi" / "agent"),
            "--session-dir",
            str(root / "sessions"),
            "--provider",
            "anthropic",
            "--model",
            MODEL,
            "--thinking",
            "low",
            "--tools",
            "read,write,edit,ls",
            "--offline",
            "--no-extensions",
            "--no-mcp",
            "--no-skills",
            "--no-prompt-templates",
            "--no-themes",
            "--no-context-files",
            "--no-approve",
        ]
        assert seen["message"][0].startswith(
            "Compare the certificate with the covenants.\n\n"
            "Write the deliverable into `output/` as `memo.docx`.\n\n"
            "Your file tools write text only."
        )
        assert len(seen["message"]) == 1

    async def test_given_a_task_that_starts_with_an_at_sign_when_run_then_it_is_not_a_file(
        self, world: World
    ) -> None:
        target = world.target("ok")
        case = world.case().model_copy(update={"prompt": "@documents/a.txt summarise"})
        await target.run_case(await world.variant(target), case, Limits(timeout_s=60.0))
        assert world.seen()["message"][0].startswith("\n@documents/a.txt summarise")

    async def test_given_a_run_when_traced_then_calls_tools_and_the_result_are_recorded(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        trace = world.trace()
        assert [r["kind"] for r in trace] == [
            "run",
            "session",
            "system",
            "user",
            "stdout",
            "call",
            "text",
            "tool_use",
            "tool_result",
            "tool_use",
            "tool_result",
            "call",
            "text",
            "agent_end",
            "agent_settled",
            "result",
            "outcome",
        ]
        assert (trace[0]["append_system"], trace[0]["sandbox"]) == (APPEND.strip(), "none")
        assert (trace[0]["tools"], trace[0]["thinking"]) == (["read", "write", "edit", "ls"], "low")
        assert trace[5] == {
            "seq": 6,
            "t": trace[5]["t"],
            "kind": "call",
            "model": MODEL,
            "stop_reason": "toolUse",
            "error": "",
            "input_tokens": 400,
            "output_tokens": 50,
            "cache_read_tokens": 2000,
            "cache_write_tokens": 300,
        }
        assert trace[7]["input"] == {"path": "documents/a.txt"}
        assert (trace[8]["name"], trace[8]["is_error"], trace[8]["output"]) == (
            "read",
            False,
            "hello",
        )
        assert trace[-1]["deliverables"] == ["output/memo.docx"]
        assert (trace[-1]["stop"], trace[-1]["error"]) == ("ended", "")

    async def test_given_a_run_when_it_ends_then_the_trajectory_and_pi_facts_are_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert outcome.facts == {
            "steps": 2,
            "repeated_tool_calls": 1,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "repeated_tool_results": 1,
            "announced_then_stopped": False,
            "model_calls": 2,
            "assistant_turns": 2,
            "tool_calls": 2,
            "turn_limit_reached": False,
            "stop_reason": "stop",
            "deliverable_written": True,
        }


class TestProvider:
    async def test_given_the_openai_provider_when_run_then_pi_is_told_it_and_the_gpt_model(
        self, world: World
    ) -> None:
        world.use_provider("openai", GPT_MODEL)
        await world.run_case(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        opts = dict(zip(world.seen()["flags"][::2], world.seen()["flags"][1::2], strict=False))
        assert (opts["--provider"], opts["--model"]) == ("openai", GPT_MODEL)

    async def test_given_a_folder_on_another_model_when_run_then_pi_is_given_the_declared_one(
        self, world: World
    ) -> None:
        await world.run_case(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        given = json.loads(world.seen()["settings"])
        assert given == {**SETTINGS, "defaultProvider": "openai", "defaultModel": GPT_MODEL}
        assert (world.variant_dir / SETTINGS_FILE).read_text("utf-8") == SETTINGS_TEXT
        opts = dict(zip(world.seen()["flags"][::2], world.seen()["flags"][1::2], strict=False))
        assert (opts["--provider"], opts["--model"]) == ("openai", GPT_MODEL)

    async def test_given_a_folder_on_the_declared_model_when_run_then_its_settings_are_as_is(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert world.seen()["settings"] == SETTINGS_TEXT


class TestPreflight:
    async def test_given_a_variant_and_its_program_when_checked_then_it_passes(
        self, world: World
    ) -> None:
        target = world.target("ok")
        await target.preflight(await world.variant(target))

    async def test_given_no_program_when_checked_then_every_cell_would_fail_at_no_cost(
        self, world: World
    ) -> None:
        missing = world.tmp / "no-node"
        target = world.target("ok", command=(str(missing), "cli.js"))
        with pytest.raises(TargetError) as refused:
            await target.preflight(await world.variant(target))
        assert str(refused.value) == f"the program that starts pi is not here: {missing}"
        assert refused.value.usage == ()

    async def test_given_a_program_that_cannot_run_when_checked_then_it_is_refused(
        self, world: World
    ) -> None:
        plain = world.tmp / "node.txt"
        plain.write_text("not a program", "utf-8")
        target = world.target("ok", command=(str(plain),))
        with pytest.raises(TargetError, match="the program that starts pi is not here"):
            await target.preflight(await world.variant(target))

    async def test_given_a_variant_that_says_too_much_when_checked_then_it_is_refused(
        self, world: World
    ) -> None:
        target = world.target("ok")
        variant = await world.variant(target)
        (Path(variant.root) / SETTINGS_FILE).write_text(
            settings_with(defaultTools=["read", "write", "bash"]), "utf-8"
        )
        with pytest.raises(TargetError, match="refused: bash"):
            await target.preflight(variant)


class TestStopping:
    async def test_given_a_turn_limit_when_the_run_reaches_it_then_it_is_stopped(
        self, world: World
    ) -> None:
        outcome = await world.run_case("turns", max_turns=3)
        recorded = world.outcome()
        assert recorded["stop"] == "max_turns: 6 of 3"
        assert outcome.facts["turn_limit_reached"] is True
        assert outcome.facts["assistant_turns"] == 6
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    async def test_given_a_turn_the_provider_refused_when_it_returns_then_it_is_a_crashed_cell(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match=r"pi reported: 401 .*invalid x-api-key") as failed:
            await world.run_case("failed")
        # Nothing was seen spent, so the cell is charged its reservation.
        assert failed.value.usage is None
        assert world.roots() == []


class TestWholeClimb:
    async def test_given_the_stand_in_pi_when_a_climb_runs_then_it_reaches_one_terminal(
        self, world: World
    ) -> None:
        cases = world.tmp / "cases.yaml"
        cases.write_text(
            yaml.safe_dump(
                {
                    "cases": [
                        {
                            "id": "c1",
                            "split": "full",
                            "prompt": "Write the memo.",
                            "criteria": [{"id": "wrote", "keyword": "memo"}],
                        }
                    ]
                }
            ),
            "utf-8",
        )
        climb = Climb.model_validate(
            {
                "id": "pi-stand-in",
                "target": "pi",
                "benchmark": "fake",
                "proposer": "fake",
                "reward_id": "criterion_pass_rate",
                "arms_per_epoch": 2,
                "noise_reading": "none",
                "control": False,
                "surface": surface(world.base).model_dump(mode="json"),
                "budget": {
                    "cap_usd": 1.0,
                    "max_epochs": 1,
                    "case_timeout_s": 60,
                    "trials": 1,
                    "cell_estimate_usd": 0.05,
                },
            }
        )
        why = Manifest(changes="persona", provenance="stand-in")
        proposer = FakeProposer(
            [
                [
                    ScriptedArm(append={APPEND_FILE: "Cite the documents."}, manifest=why),
                    ScriptedArm(
                        write={
                            SETTINGS_FILE: settings_with(defaultTools=["read", "write", "bash"])
                        },
                        manifest=why,
                    ),
                ]
            ]
        )
        meter = PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)})
        run_dir = world.tmp / "runs" / climb.id
        terminal = await run_workflow(
            climb,
            run_dir=run_dir,
            target=world.target("ok"),
            benchmark=FakeBenchmark(cases),
            proposer=proposer,
            meter=meter,
        )
        assert terminal.kind == "reported"
        rows = [
            json.loads(line) for line in (run_dir / "ledger.jsonl").read_text("utf-8").splitlines()
        ]
        by_arm = {row.get("arm_id"): row for row in rows if row.get("arm_id")}
        assert by_arm["e1-a2"]["status"] == "refused"
        assert "refused: bash" in by_arm["e1-a2"]["reason"]
        assert world.roots() == []
        assert not any(KEY.encode() in p.read_bytes() for p in run_dir.rglob("*") if p.is_file())

    async def test_given_no_system_file_in_the_base_when_an_arm_creates_it_then_it_is_scored(
        self, world: World
    ) -> None:
        # The stock-prompt probe: the surface is SYSTEM.md alone, which pi's base may lack.
        cases = world.tmp / "cases.yaml"
        case = {
            "id": "c1",
            "prompt": "Write the memo.",
            "criteria": [{"id": "w", "keyword": "memo"}],
        }
        cases.write_text(
            yaml.safe_dump({"cases": [{**case, "split": "full"}]}),
            "utf-8",
        )
        only_system = surface(world.base).model_copy(update={"include": (SYSTEM_FILE,)})
        climb = Climb.model_validate(
            {
                "id": "pi-system-only",
                "target": "pi",
                "benchmark": "fake",
                "proposer": "fake",
                "reward_id": "criterion_pass_rate",
                "arms_per_epoch": 1,
                "noise_reading": "none",
                "control": False,
                "surface": only_system.model_dump(mode="json"),
                "budget": {
                    "cap_usd": 1.0,
                    "max_epochs": 1,
                    "case_timeout_s": 60,
                    "trials": 1,
                    "cell_estimate_usd": 0.05,
                },
            }
        )
        why = Manifest(changes="a whole prompt", provenance="stand-in")
        proposer = FakeProposer(
            [[ScriptedArm(write={SYSTEM_FILE: "You write memos.\n"}, manifest=why)]]
        )
        options: dict[str, Any] = {
            "model": MODEL,
            "command": (sys.executable, str(world.pi("ok"))),
            "render_docx": write_docx,
            "sandbox": "none",
            "environ": {"ANTHROPIC_API_KEY": KEY},
            "temp_parent": world.temp,
            "watch_every_s": 0.2,
        }
        run_dir = world.tmp / "runs" / climb.id
        terminal = await run_workflow(
            climb,
            run_dir=run_dir,
            target=PiTarget(only_system, PriceTableMeter(), **options),
            benchmark=FakeBenchmark(cases),
            proposer=proposer,
            meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
        )
        rows = [
            json.loads(line) for line in (run_dir / "ledger.jsonl").read_text("utf-8").splitlines()
        ]
        arm_rows = [
            (r["stage"], r["status"], r["changed_paths"]) for r in rows if r["arm_id"] == "e1-a1"
        ]
        assert terminal.kind == "reported"
        assert arm_rows[-1] == ("full", "scored", [SYSTEM_FILE])
        assert (run_dir / "variants" / "e1-a1" / SYSTEM_FILE).read_text("utf-8") == (
            "You write memos.\n"
        )


class TestModeAuto:
    """Mode ``auto`` on pi: its own tool loop as one agent at depth 1 (pi has no sub-agent of
    its own and every extension is off), with the loop facts read from its trace and the
    calls its session file recorded."""

    def test_given_the_target_when_asked_its_modes_then_it_runs_auto_among_them(
        self, world: World
    ) -> None:
        assert {"workflow", "auto"} <= world.target("ok").modes()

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
            "nested_calls": 2,
            "nested_cost_usd": 0.00525,
            "stopped_at_cap": False,
            "tool_errors": 0,
        }
        assert "recovered_from_tool_error" not in outcome.facts
        assert (world.outcome()["usage_source"], world.outcome()["usage_agrees"]) == (
            "session",
            True,
        )

    async def test_given_a_call_only_the_session_file_holds_when_counted_then_it_is_nested(
        self, world: World
    ) -> None:
        outcome = await world.run_case("mismatch", run_mode="auto")
        assert outcome.facts["nested_calls"] == 3
        assert outcome.facts["model_calls"] == 2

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

    async def test_given_a_loop_stopped_at_the_turn_limit_when_it_ends_then_it_says_so(
        self, world: World
    ) -> None:
        outcome = await world.run_case("turns", run_mode="auto", max_turns=3)
        assert (outcome.facts["stopped_at_cap"], outcome.facts["nested_calls"]) == (True, 6)
        assert outcome.facts["turn_limit_reached"] is True

    async def test_given_a_fake_key_when_run_in_mode_auto_then_it_is_refused_and_nothing_lives_on(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match=r"pi reported: 401 .*invalid x-api-key") as refused:
            await world.run_case("failed", run_mode="auto")
        assert refused.value.usage is None
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    def test_given_a_climb_in_mode_auto_when_the_factory_builds_it_then_the_mode_is_handed_on(
        self, world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        node = tmp_path / "node"
        node.write_text("", "utf-8")
        export = tmp_path / "export"
        (export / SOURCE_CLI).parent.mkdir(parents=True)
        (export / SOURCE_CLI).write_text("", "utf-8")
        monkeypatch.setenv(PI_NODE_ENV, str(node))
        monkeypatch.setenv(PI_EXPORT_ENV, str(export))
        climb = Climb.model_validate(
            {
                "id": "pi-auto",
                "target": "pi",
                "benchmark": "fake",
                "proposer": "fake",
                "mode": "auto",
                "reward_id": "criterion_pass_rate",
                "surface": surface(world.base).model_dump(mode="json"),
                "budget": {
                    "cap_usd": 1.0,
                    "max_epochs": 1,
                    "case_timeout_s": 60,
                    "cell_estimate_usd": 0.05,
                    "cell_ceiling_usd": 0.1,
                },
                "target_options": {"model": MODEL},
            }
        )
        target = create(climb, PriceTableMeter())
        assert target._run_mode == "auto"
        refuse_mode(climb, target)


class _Raises:
    """A simulated user that opens the conversation and fails when asked to follow up."""

    def __init__(self) -> None:
        self._golden = GoldenUser(UserScript(opening="Draft the memo."))

    async def reply(self, request: UserRequest) -> UserReply:
        if request.kind == "end":
            raise RuntimeError("the user's model went away")
        return await self._golden.reply(request)

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        self._golden.heard(request, reply)


class TestConversation:
    """Mode ``interactive``: each follow-up is a run of pi that resumes the session the
    earlier runs left in the same throwaway root (``--continue``). pi asks no question and no
    approval of its own with extensions off, so the user's follow-ups are its only channel."""

    def thread(self, world: World, script: UserScript) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt=script.opening,
            context=thread_context(script),
            workdir=str(world.workdir),
        )

    async def converse(
        self,
        world: World,
        script: UserScript,
        mode: str = "talk",
        max_turns: int | None = None,
        user: UserSimulator | None = None,
    ) -> RunOutcome:
        target = world.target(mode, run_mode="interactive")
        variant = await world.variant(target)
        return await target.converse(
            variant,
            self.thread(world, script),
            Limits(timeout_s=60, max_turns=max_turns),
            user or GoldenUser(script),
        )

    def runs(self, world: World) -> list[dict[str, Any]]:
        runs: list[dict[str, Any]] = world.seen()["runs"]
        return runs

    async def test_given_a_follow_up_when_conversed_then_the_next_run_resumes_the_session(
        self, world: World
    ) -> None:
        script = UserScript(opening="Draft the memo.", follow_ups=("For Acme.",))
        outcome = await self.converse(world, script)
        first, second = self.runs(world)
        assert (first["resumed"], second["resumed"]) == (False, True)
        assert first["message"].startswith("Draft the memo.\n\nYour file tools write text")
        assert second["message"] == "For Acme."
        # The second run found the first run's session in the same root.
        assert second["history"] > 0
        assert first["home"] == second["home"]
        assert outcome.output == "Noted: For Acme."
        assert outcome.artifacts == ("output/memo.docx",)
        assert [u.input_tokens for u in outcome.usage] == [400, 600]
        assert (world.outcome()["usage_source"], world.outcome()["usage_agrees"]) == (
            "session",
            True,
        )
        said = [
            (r["text"], r["replying_to"])
            for r in world.trace()
            if r["kind"] == "user" and "replying_to" in r
        ]
        assert said == [("Draft the memo.", "opening"), ("For Acme.", "end")]
        assert {
            k: outcome.facts[k]
            for k in ("user_turns", "assistant_turns", "questions_asked", "model_calls")
        } == {"user_turns": 2, "assistant_turns": 2, "questions_asked": 0, "model_calls": 2}
        assert gone([run["pid"] for run in self.runs(world)])
        assert world.roots() == []

    async def test_given_a_user_who_ends_when_the_first_run_ends_then_pi_runs_once(
        self, world: World
    ) -> None:
        outcome = await self.converse(world, UserScript(opening="Draft the memo."))
        assert [run["resumed"] for run in self.runs(world)] == [False]
        assert outcome.output == "Which client is this for?"
        assert outcome.facts["user_turns"] == 1
        assert world.roots() == []

    async def test_given_the_turn_limit_when_reached_then_the_user_is_not_asked_again(
        self, world: World
    ) -> None:
        script = UserScript(opening="Draft the memo.", follow_ups=("For Acme.",))
        outcome = await self.converse(world, script, max_turns=1)
        assert [run["resumed"] for run in self.runs(world)] == [False]
        assert world.outcome()["stop"] == "max_turns: 1 of 1"
        assert (outcome.facts["turn_limit_reached"], outcome.facts["user_turns"]) == (True, 1)
        assert world.roots() == []

    async def test_given_a_resumed_run_the_provider_refused_when_it_ends_then_the_cell_crashed(
        self, world: World
    ) -> None:
        script = UserScript(opening="Draft the memo.", follow_ups=("For Acme.",))
        with pytest.raises(TargetError, match="pi reported: 401 invalid x-api-key") as failed:
            await self.converse(world, script, mode="talk_fail")
        # What the first run spent is still charged.
        assert [u.input_tokens for u in failed.value.usage or ()] == [400]
        assert gone([run["pid"] for run in self.runs(world)])
        assert world.roots() == []

    async def test_given_a_user_that_fails_between_runs_when_it_raises_then_nothing_lives_on(
        self, world: World
    ) -> None:
        with pytest.raises(RuntimeError, match="went away"):
            await self.converse(world, UserScript(opening="Draft the memo."), user=_Raises())
        assert world.outcome()["stop"] == "cancelled"
        assert world.roots() == []

    def test_given_the_target_when_asked_its_modes_then_it_converses(self, world: World) -> None:
        target = world.target("talk")
        assert target.modes() == frozenset({"workflow", "interactive", "auto"})
        assert isinstance(target, Conversing)
