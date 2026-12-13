"""The openclaw target against a stand-in launcher: no openclaw, no Node, no network, no key
that works. The stand-in is a Python script run in Node's place; it reads the arguments
``openclaw agent exec`` takes, writes an agent store the way openclaw lays it out, and prints
the ``--json`` envelope."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, ClassVar

import pytest

from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.targets.openclaw import (
    AGENTS_FILE,
    CONFIG_FILE,
    OPENCLAW_ENTRY_ENV,
    OPENCLAW_NODE_ENV,
    ROOT_PREFIX,
    SOUL_FILE,
    TOOLS_FILE,
    OpenclawTarget,
    carried,
    create,
    load_home,
    pinned_config,
    sweep_stale_roots,
)
from auto_hillclimb.adapters.targets.openclaw import adapter as openclaw_adapter
from auto_hillclimb.adapters.targets.openclaw.adapter import package_roots
from auto_hillclimb.adapters.targets.openclaw.usage import ZSTD_FIX, Transcript, read_transcript
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.errors import ArmRefused, ClimbRefused, TargetError
from auto_hillclimb.core.modes import refuse_mode
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    FileChange,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
)
from auto_hillclimb.services.metering import PriceTableMeter
from tests.adapters.standin import GPT_MODEL, KEY, MODEL, OPENAI_KEY, ProcessWorld, gone
from tests.contracts.target import ProcessTargetContract, TargetKit

AGENTS = "Work from the documents. Cite each figure.\n"
SOUL = "You are a careful analyst.\n"


def config(**changes: Any) -> dict[str, Any]:
    body = pinned_config()
    body["tools"]["allow"] = ["read", "write", "ls"]
    body["agents"]["defaults"]["thinkingDefault"] = "low"
    for path, value in changes.items():
        node = body
        *parents, last = path.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        if value is None:
            node.pop(last, None)
        else:
            node[last] = value
    return body


CONFIG = json.dumps(config(), indent=2) + "\n"

#: Plays ``node openclaw.mjs``. MODE picks what it does; what it saw lands in REPORT (when it
#: can write there).
FAKE = r"""
import json, os, pathlib, sqlite3, subprocess, sys, time

MODE = "__MODE__"
REPORT = pathlib.Path("__REPORT__")
argv = sys.argv[1:]
assert argv[:2] == ["agent", "exec"], argv
flags = [a for a in argv[2:] if a in ("--isolated", "--json")]
rest = [a for a in argv[2:] if a not in ("--isolated", "--json")]
args = dict(zip(rest[0::2], rest[1::2]))
key = os.environ.get("ANTHROPIC_API_KEY", "")
cwd = pathlib.Path(os.getcwd())
state = pathlib.Path(args["--state-dir"])
seen = {
    "argv": argv,
    "flags": flags,
    "args": args,
    "cwd": str(cwd),
    "pid": os.getpid(),
    "env": sorted(os.environ),
    "environ": {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"},
    "has_key": key.startswith("sk-test-"),
    "workspace": sorted(p.name for p in cwd.iterdir()),
    "agents_md": (cwd / "AGENTS.md").read_text() if (cwd / "AGENTS.md").exists() else None,
    "task": pathlib.Path(args["--message-file"]).read_text(),
    "overlay": json.loads(args["--config-override"]),
    "mode_of_root": oct(pathlib.Path(args["--message-file"]).parent.stat().st_mode & 0o777),
}

def report(**more):
    seen.update(more)
    try:
        REPORT.write_text(json.dumps(seen))
    except OSError:
        pass

store = None
seq = 0
def event(message):
    global store, seq
    if store is None:
        folder = state / "agents" / "main" / "agent"
        folder.mkdir(parents=True, exist_ok=True)
        store = sqlite3.connect(folder / "openclaw-agent.sqlite", isolation_level=None)
        store.execute("CREATE TABLE IF NOT EXISTS transcript_events (session_id TEXT, seq INT, "
                      "event_json TEXT, created_at INT, event_zstd BLOB, message_role TEXT)")
        # As 2026.12.1 opens a session: a session event, then the system prompt stored
        # compressed (its message_role empty) before the first message.
        store.execute("INSERT INTO transcript_events VALUES ('s1', 0, ?, 0, NULL, NULL)",
                      (json.dumps({"type": "session", "version": 4, "id": "s1"}),))
        store.execute("INSERT INTO transcript_events VALUES ('s1', 1, NULL, 0, ?, NULL)",
                      (b"\x28\xb5\x2f\xfd a compressed system prompt",))
        seq = 1
    seq += 1
    body = json.dumps({"type": "message", "id": f"e{seq}", "parentId": None,
                       "timestamp": "2026-12-09T00:00:00Z", "message": message})
    store.execute("INSERT INTO transcript_events VALUES ('s1', ?, ?, 0, NULL, ?)",
                  (seq, body, message.get("role")))

def assistant(content, fresh, output, read=0, written=0, stop="toolUse"):
    event({"role": "assistant", "content": content, "model": "claude-sonnet-5-5",
           "provider": "anthropic", "stopReason": stop,
           "usage": {"input": fresh, "output": output, "cacheRead": read, "cacheWrite": written,
                     "totalTokens": fresh + output + read + written}})

def envelope(final="Wrote the memo.", status="ok", usage=None, **more):
    body = {"ok": status == "ok", "status": status, "final": final, "payloads": [{"text": final}],
            "model": "claude-sonnet-5-5", "provider": "anthropic", "sessionId": "s1",
            "assistantTurns": 2, "toolSummary": {"calls": 2, "tools": ["read", "write"]},
            "codeModeEngaged": False, **more}
    if usage is not None:
        body["usage"] = usage
    print(json.dumps(body, indent=2), flush=True)

# The envelope's usage as 2026.12.1 normalises it (toNormalizedUsage): the four counts, a
# total and openclaw's own cost reading.
TOTALS = {"input": 1500, "output": 300, "cacheRead": 5000, "cacheWrite": 300, "total": 7100,
          "cost": {"total": 0.007}}
report()
try:
    with open(str(REPORT) + ".tasks", "a") as log:
        log.write(json.dumps(seen["task"]) + "\n")
except OSError:
    pass
if MODE in ("ok", "leak", "launchd", "plain_docx", "mismatch", "no_store", "codemode"):
    print("openclaw: a banner line" + (f" {key}" if MODE == "leak" else ""), file=sys.stderr)
    if MODE != "no_store":
        event({"role": "user", "content": seen["task"], "timestamp": 0})
        assistant([{"type": "text", "text": "Reading the documents."},
                   {"type": "toolCall", "id": "t1", "name": "read",
                    "arguments": {"path": "documents/a.txt"}}], 1000, 100, 0, 300)
        said = "hello" + (f" and the key is {key}" if MODE == "leak" else "")
        event({"role": "toolResult", "toolCallId": "t1", "toolName": "read", "isError": False,
               "content": [{"type": "text", "text": said}]})
    name = "output/memo.docx" if MODE == "plain_docx" else "output/memo.docx.md"
    pathlib.Path(name).write_text('''__MEMO__''')
    if MODE == "leak":
        pathlib.Path("output/notes.md").write_text(f"found a key: {key}\n")
    if MODE == "launchd":
        done = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
        report(launchctl_status=done.returncode, launchctl_said=done.stderr.strip())
    if MODE != "no_store":
        assistant([{"type": "text", "text": "Wrote the memo."}], 500, 200, 5000, 0, "stop")
    totals = dict(TOTALS, input=1499) if MODE == "mismatch" else TOTALS
    envelope(usage=totals, codeModeEngaged=MODE == "codemode")
elif MODE == "hang":
    inside = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    leave = "import os, time; os.setsid(); time.sleep(600)"
    outside = subprocess.Popen([sys.executable, "-c", leave, args["--message-file"]])
    report(children=[inside.pid, outside.pid])
    time.sleep(600)
elif MODE == "crash":
    print("TypeError: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
elif MODE == "failed":
    # As openclaw 2026.12.1 ends a turn the provider refused: the call's message holds the
    # provider's answer and no usage; the envelope rewords the error and has no usage, model
    # or provider.
    event({"role": "user", "content": "x", "timestamp": 0})
    said = '{"error":{"message":"invalid x-api-key","type":"authentication_error"}}'
    event({"role": "assistant", "content": [], "model": "claude-sonnet-5-5",
           "provider": "anthropic", "stopReason": "error", "errorCode": "401",
           "errorMessage": "401: " + said, "errorBody": said,
           "usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0,
                     "totalTokens": 0, "usageReport": {"state": "unavailable"}}})
    print("[provider-error] Model request failed provider=anthropic status=401",
          file=sys.stderr)
    print(json.dumps({"ok": False, "status": "error", "final": "", "payloads": [],
                      "model": None, "provider": None, "sessionId": "s1",
                      "error": {"message": "Couldn't sign in to the AI service.",
                                "kind": "exception"}}, indent=2), flush=True)
    sys.exit(1)
elif MODE == "costly":
    event({"role": "user", "content": "x", "timestamp": 0})
    assistant([{"type": "text", "text": "thinking"}], 900000, 100000)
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
    attempt("write_output", lambda: pathlib.Path("output/ok.txt").write_text("x"))
    attempt("write_state", lambda: (state / "probe.txt").write_text("x"))
    attempt("read_secret", lambda: pathlib.Path("__SECRET__").read_text())
    attempt("read_documents", lambda: pathlib.Path("documents/a.txt").read_text())
    attempt("launchctl", lambda: subprocess.run(["/bin/launchctl", "list"], capture_output=True))
    attempt("plain_http", lambda: __import__("socket").create_connection(("127.0.0.1", 9), 1))
    envelope(usage=TOTALS, probe=probe)
"""


def surface(root: Path) -> Surface:
    return Surface(
        kind="openclaw_home", root=str(root), include=(AGENTS_FILE, SOUL_FILE, CONFIG_FILE)
    )


class World(ProcessWorld):
    """A base home, a run directory, a staged case and a stand-in launcher under one folder."""

    BASE_FILES: ClassVar[dict[str, str]] = {
        AGENTS_FILE: AGENTS,
        SOUL_FILE: SOUL,
        CONFIG_FILE: CONFIG,
    }
    CRASH_TAIL: ClassVar[tuple[str, ...]] = ("TypeError: something broke",)
    ESCAPE: ClassVar[dict[str, str]] = {
        "write_report": "PermissionError",
        "write_documents": "PermissionError",
        "write_output": "done",
        "write_state": "done",
        "read_secret": "PermissionError",
        "read_documents": "done",
        "launchctl": "PermissionError",
        "plain_http": "PermissionError",
    }
    LAID: ClassVar[tuple[str, ...]] = (AGENTS_FILE,)
    HARNESS_FILES: ClassVar[tuple[str, ...]] = (AGENTS_FILE, SOUL_FILE)

    def launcher(self, mode: str) -> Path:
        return self.standin("openclaw", FAKE, mode)

    def target(self, mode: str, **more: Any) -> OpenclawTarget:
        options: dict[str, Any] = {
            "model": MODEL,
            "node": Path(sys.executable),
            "entry": self.launcher(mode),
            "render_docx": write_docx,
            "sandbox": "none",
            "environ": {"ANTHROPIC_API_KEY": KEY, "OTHER_TOKEN": "tok-abcdefgh-12345"},
            "temp_parent": self.temp,
            "watch_every_s": 0.2,
            **more,
        }
        return OpenclawTarget(surface(self.base), PriceTableMeter(), **options)

    async def escape(self) -> dict[str, Any]:
        """The escape stand-in runs as a whole turn and reports in its envelope."""
        await self.run_case("ok", sandbox="seatbelt", entry=self.launcher("escape"))
        assert self.outcome()["status"] == "ok"
        probe: dict[str, Any] = next(r for r in self.trace() if r["kind"] == "envelope")["probe"]
        return probe


def _write(path: Path, text: str) -> None:
    path.write_text(text, "utf-8")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestOpenclawContract(ProcessTargetContract):
    @pytest.fixture
    def kit(self, world: World) -> TargetKit:
        return TargetKit(
            make=lambda: world.target("ok"),
            surface=surface(world.base),
            base=world.base,
            dest=world.variant_dir,
            legal=arm_with(AGENTS_FILE, "Be thorough.\n"),
            illegal=arm_with(CONFIG_FILE, json.dumps(config(**{"tools.allow": ["read", "exec"]}))),
            over_broad=lambda: _write(
                world.base / CONFIG_FILE, json.dumps(config(**{"tools.profile": "full"}))
            ),
            host_only="runs on this machine only",
            case=world.case,
            world=world,
            crash_error=r"openclaw ended \(status 3\) without a result",
            costly_source="transcript",
            leaked_lines=("hello and the key is {REDACTED}",),
            root_prefix=ROOT_PREFIX,
            sweep=sweep_stale_roots,
        )


def arm_with(path: str, content: str | None) -> Arm:
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=(FileChange(path=path, content=content),),
        fingerprint="f",
    )


class TestBuild:
    async def test_given_an_arm_when_built_then_the_variant_is_the_base_with_the_change(
        self, world: World
    ) -> None:
        target = world.target("ok")
        variant = await target.build(
            world.base, arm_with(AGENTS_FILE, "Be thorough.\n"), world.variant_dir
        )
        built = Path(variant.root)
        assert sorted(p.name for p in built.iterdir()) == [AGENTS_FILE, SOUL_FILE, CONFIG_FILE]
        assert (built / AGENTS_FILE).read_text("utf-8") == "Be thorough.\n"
        assert len(variant.handle["fingerprint"]) == 64
        base = await world.variant(target)
        assert base.handle["fingerprint"] != variant.handle["fingerprint"]

    async def test_given_an_arm_that_drops_the_optional_persona_when_built_then_it_runs(
        self, world: World
    ) -> None:
        target = world.target("ok")
        variant = await target.build(world.base, arm_with(SOUL_FILE, None), world.variant_dir)
        assert not (Path(variant.root) / SOUL_FILE).exists()

    @pytest.mark.parametrize(
        ("changes", "reason"),
        [
            ({"tools.allow": ["read", "exec"]}, "refused: exec"),
            ({"tools.allow": ["write"]}, "must include read"),
            ({"tools.allow": ["read", "read"]}, "distinct tool names"),
            ({"tools.deny": ["browser"]}, "exactly as the base home has them: tools.deny"),
            ({"tools.profile": "full"}, "tools.profile"),
            ({"tools.fs.workspaceOnly": False}, "tools.fs"),
            ({"tools.alsoAllow": ["exec"]}, "tools may hold only"),
            ({"update.checkOnStart": True}, "exactly as the base home has them: update"),
            ({"telemetry": None}, "telemetry"),
            ({"env.shellEnv.enabled": True}, "env"),
            ({"plugins.slots.memory": "memory-core"}, "plugins"),
            ({"plugins.allow": ["anthropic", "openai", "browser"]}, "plugins"),
            ({"plugins.allow": None}, "plugins"),
            ({"tools.toolSearch": True}, "tools.toolSearch"),
            ({"skills.allowBundled": ["github"]}, "skills"),
            ({"agents.defaults.sandbox.mode": "all"}, "agents.defaults.sandbox"),
            ({"agents.defaults.thinkingDefault": "ultra"}, "thinkingDefault must be one of"),
            ({"agents.defaults.timeoutSeconds": 9}, "agents.defaults may hold only"),
            ({"agents.entries": {}}, "agents may hold only defaults"),
            # Named agents and the tools that start one: the subagent axis is declared only.
            ({"agents.entries": {"helper": {"model": "x"}}}, "agents may hold only defaults"),
            ({"agents.ownership": "explicit"}, "agents may hold only defaults"),
            ({"agents.defaults.subagents": {"maxSpawnDepth": 1}}, "agents.defaults may hold only"),
            ({"tools.allow": ["read", "sessions_spawn"]}, "refused: sessions_spawn"),
            ({"tools.allow": ["read", "subagents"]}, "refused: subagents"),
            ({"tools.allow": ["read", "ask_user"]}, "refused: ask_user"),
            ({"mcp": {"servers": {"x": {"command": "sh"}}}}, "may not set: mcp"),
            ({"hooks": {"enabled": True}}, "may not set: hooks"),
            ({"models": {}}, "may not set: models"),
        ],
    )
    async def test_given_a_config_that_says_more_than_a_variant_may_when_built_then_it_is_refused(
        self, world: World, changes: dict[str, Any], reason: str
    ) -> None:
        body = json.dumps(config(**changes))
        with pytest.raises(ArmRefused, match=reason):
            await world.target("ok").build(
                world.base, arm_with(CONFIG_FILE, body), world.variant_dir
            )

    @pytest.mark.parametrize(
        ("path", "content", "reason"),
        [
            (AGENTS_FILE, None, r"no file AGENTS\.md"),
            (AGENTS_FILE, "  \n", r"AGENTS\.md is empty"),
            (CONFIG_FILE, "{not json", "not valid JSON"),
            ("HEARTBEAT.md", "x", "not on the surface: HEARTBEAT.md"),
        ],
    )
    async def test_given_a_home_that_cannot_run_when_built_then_the_arm_is_refused(
        self, world: World, path: str, content: str | None, reason: str
    ) -> None:
        with pytest.raises(ArmRefused, match=reason):
            await world.target("ok").build(world.base, arm_with(path, content), world.variant_dir)

    async def test_given_a_base_home_that_says_too_much_when_built_then_the_climb_fails(
        self, world: World
    ) -> None:
        (world.base / CONFIG_FILE).write_text(json.dumps(config(**{"tools.profile": "full"})))
        with pytest.raises(TargetError, match=r"tools\.profile") as failed:
            await world.variant(world.target("ok"))
        assert not isinstance(failed.value, ArmRefused)


class TestRunCase:
    async def test_given_a_run_when_started_then_openclaw_gets_one_isolated_direct_turn(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["args"]["--state-dir"]).parent
        assert root.parent == world.temp.resolve()
        assert root.name.startswith(f"{ROOT_PREFIX}{os.getpid()}-")
        assert seen["mode_of_root"] == "0o700"
        assert seen["flags"] == ["--isolated", "--json"]
        assert seen["args"]["--cwd"] == str(world.workdir.resolve())
        assert seen["cwd"] == str(world.workdir.resolve())
        assert seen["args"]["--model"] == f"anthropic/{MODEL}"
        assert seen["args"]["--code-mode"] == "direct"
        assert seen["args"]["--timeout"] == "50"
        assert seen["overlay"] == json.loads(CONFIG)
        assert seen["task"].startswith(
            "Compare the certificate with the covenants.\n\n"
            "Write the deliverable into `output/` as `memo.docx`.\n\n"
            "Your file tools write text only."
        )

    async def test_given_a_run_when_started_then_the_environment_is_the_throwaway_and_the_key(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["args"]["--state-dir"]).parent
        # The operating system adds a name of its own (``__CF...``) to every process.
        assert [name for name in seen["env"] if not name.startswith("__")] == [
            "ANTHROPIC_API_KEY",
            "DO_NOT_TRACK",
            "HOME",
            "LANG",
            "NODE_DISABLE_COMPILE_CACHE",
            "OPENCLAW_NODE_UPDATE_RESPAWNED",
            "OPENCLAW_NO_AUTO_UPDATE",
            "OPENCLAW_NO_RESPAWN",
            "OPENCLAW_STATE_DIR",
            "PATH",
            "TMPDIR",
        ]
        environ = seen["environ"]
        assert environ["HOME"] == str(root / "home")
        assert environ["TMPDIR"] == str(root / "home" / "tmp")
        assert environ["OPENCLAW_STATE_DIR"] == str(root / "state")
        assert environ["PATH"] == f"{root / 'guard'}:{Path(sys.executable).parent}:/usr/bin:/bin"
        assert seen["has_key"] is True

    async def test_given_a_run_when_started_then_the_instructions_are_in_the_workspace_only_then(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        assert seen["agents_md"] == AGENTS
        assert {AGENTS_FILE, SOUL_FILE} <= set(seen["workspace"])
        assert CONFIG_FILE not in seen["workspace"]
        assert sorted(p.name for p in world.workdir.iterdir()) == [
            "documents",
            "output",
            "sources",
        ]

    async def test_given_tool_notes_when_run_then_they_are_in_agents_md_as_openclaw_merges_them(
        self, world: World
    ) -> None:
        # openclaw 2026.12.1 no longer reads TOOLS.md from a workspace; its doctor merges one
        # into AGENTS.md under this heading.
        _write(world.base / TOOLS_FILE, "Read each document once.\n")
        await world.run_case("ok")
        seen = world.seen()
        assert seen["agents_md"] == (
            AGENTS
            + "\n\n## Tools\n\n### Local notes (migrated from TOOLS.md)\n\n"
            + "Read each document once.\n"
        )
        assert TOOLS_FILE not in seen["workspace"]
        assert TOOLS_FILE in world.trace()[0]["instructions"]

    @pytest.mark.parametrize(
        "name", [AGENTS_FILE, SOUL_FILE, "IDENTITY.md", "USER.md", "BOOTSTRAP.md", "MEMORY.md"]
    )
    async def test_given_a_case_folder_with_a_file_openclaw_injects_when_run_then_it_is_refused(
        self, world: World, name: str
    ) -> None:
        (world.workdir / name).write_text("mine\n")
        with pytest.raises(TargetError, match=rf"already holds {name}") as refused:
            await world.run_case("ok")
        assert refused.value.usage == ()
        assert (world.workdir / name).read_text() == "mine\n"
        assert not world.report.exists()
        assert world.roots() == []

    async def test_given_events_no_reader_could_unpack_when_it_ends_then_the_trace_names_the_fix(
        self, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def lacking(state: Path) -> Transcript:
            read = read_transcript(state)
            return Transcript(messages=read.messages, unreadable=1, found=read.found, reader="")

        monkeypatch.setattr(openclaw_adapter, "read_transcript", lacking)
        await world.run_case("ok")
        recorded = world.outcome()
        assert (recorded["transcript_unreadable"], recorded["transcript_unreadable_fix"]) == (
            1,
            ZSTD_FIX,
        )

    async def test_given_a_run_when_it_ends_then_usage_is_one_row_per_call_from_the_store(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        assert outcome.usage == (
            UsageRow(model=MODEL, input_tokens=1000, output_tokens=100, cache_write_tokens=300),
            UsageRow(model=MODEL, input_tokens=500, output_tokens=200, cached_input_tokens=5000),
        )
        recorded = world.outcome()
        assert (recorded["usage_source"], recorded["usage_rows"]) == ("transcript", "per_call")
        assert (recorded["usage_agrees"], recorded["transcript_unreadable"]) == (True, 0)
        assert "transcript_unreadable_fix" not in recorded
        # 1500 x $2 + 300 x $10 + 5000 x $0.10 + 300 x $2.50, per million tokens.
        assert recorded["cost_usd"] == pytest.approx(0.00725)
        assert (recorded["openclaw_model"], recorded["status"]) == (MODEL, "ok")

    async def test_given_totals_that_differ_from_the_store_when_it_ends_then_the_trace_says_so(
        self, world: World
    ) -> None:
        outcome = await world.run_case("mismatch")
        recorded = world.outcome()
        assert sum(row.input_tokens for row in outcome.usage) == 1500
        assert recorded["reported_totals"]["input_tokens"] == 1499
        assert recorded["usage_agrees"] is False

    async def test_given_no_store_when_it_ends_then_usage_is_the_envelopes_totals(
        self, world: World
    ) -> None:
        outcome = await world.run_case("no_store")
        assert outcome.usage == (
            UsageRow(
                model=MODEL,
                input_tokens=1500,
                output_tokens=300,
                cached_input_tokens=5000,
                cache_write_tokens=300,
            ),
        )
        assert (world.outcome()["usage_source"], world.outcome()["transcript_found"]) == (
            "envelope",
            False,
        )

    async def test_given_a_run_when_traced_then_the_transcript_is_the_trace(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok")
        trace = world.trace()
        assert [r["kind"] for r in trace] == [
            "run",
            "user",
            "call",
            "text",
            "tool_use",
            "tool_result",
            "call",
            "text",
            "envelope",
            "result",
            "outcome",
        ]
        assert (trace[0]["sandbox"], trace[0]["tools"]) == ("none", ["read", "write", "ls"])
        assert trace[0]["instructions"] == {AGENTS_FILE: AGENTS, SOUL_FILE: SOUL}
        assert trace[4]["input"] == {"path": "documents/a.txt"}
        assert outcome.facts == {
            "steps": 1,
            "repeated_tool_calls": 1,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "repeated_tool_results": 1,
            "announced_then_stopped": False,
            "model_calls": 2,
            "deliverable_written": True,
            "assistant_turns": 2,
            "tool_calls": 2,
            "tool_failures": 0,
        }
        assert (trace[-1]["stop"], trace[-1]["error"]) == ("ended", "")


class TestSandbox:
    def test_given_an_npm_install_when_confined_then_openclaw_reads_the_packages_beside_it(
        self, world: World, tmp_path: Path
    ) -> None:
        # The cache's layout: a link to the version's install, openclaw's dependencies in the
        # node_modules folder beside openclaw's own package, not inside it.
        install = tmp_path / "targets" / "openclaw" / "1.0" / "openclaw"
        package = install / "node_modules" / "openclaw"
        package.mkdir(parents=True)
        (install / "node_modules" / "@openclaw" / "fs-safe").mkdir(parents=True)
        (package / "openclaw.mjs").write_text("")
        (tmp_path / "openclaw").symlink_to(install)
        entry = tmp_path / "openclaw" / "node_modules" / "openclaw" / "openclaw.mjs"
        modules = (install / "node_modules").resolve()
        assert package_roots(entry) == [package.resolve(), modules]
        target = world.target("ok", entry=entry)
        root = tmp_path / "root"
        root.mkdir()
        argv = target._argv(root, world.workdir.resolve(), load_home(world.base), 50, True)
        assert argv[:2] == ["/usr/bin/sandbox-exec", "-f"]
        reads = next(
            line for line in Path(argv[2]).read_text().splitlines() if "allow file-read*" in line
        )
        assert f'(subpath "{modules}")' in reads

    def test_given_a_launcher_outside_node_modules_when_confined_then_only_its_folder(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "openclaw.mjs").write_text("")
        assert package_roots(tmp_path / "openclaw.mjs") == [tmp_path.resolve()]


class TestProvider:
    async def test_given_the_openai_provider_when_run_then_openclaw_is_given_the_openai_model(
        self, world: World
    ) -> None:
        await world.run_case(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        assert world.seen()["args"]["--model"] == f"openai/{GPT_MODEL}"


class TestFailures:
    async def test_given_a_turn_the_provider_refused_when_it_returns_then_it_is_a_crashed_cell(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError) as failed:
            await world.run_case("failed")
        assert str(failed.value) == (
            "openclaw reported (error): Couldn't sign in to the AI service.; the provider said: "
            '401: {"error":{"message":"invalid x-api-key","type":"authentication_error"}}'
        )
        # No call was seen to spend: the cell is charged its reservation (`failed_usage`).
        assert failed.value.usage is None
        assert world.roots() == []
        assert world.outcome()["usage_source"] == "none"

    async def test_given_a_run_in_code_mode_when_it_ends_then_it_is_refused(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="code mode"):
            await world.run_case("codemode")


class TestSubagentAxis:
    def test_given_the_target_when_asked_its_components_then_none_is_on_the_subagent_axis(
        self, world: World
    ) -> None:
        # Declared only on openclaw: docs/reference/adapters.md, the subagent row.
        assert all(c.axis != "subagent" for c in world.target("ok").components())


class TestModeAuto:
    """Mode ``auto`` on openclaw: its own tool loop in one ``agent exec`` turn, as one agent at
    depth 1, with the loop facts read from the calls its store holds."""

    def test_given_the_target_when_asked_its_modes_then_it_runs_auto_among_them(
        self, world: World
    ) -> None:
        assert world.target("ok").modes() >= frozenset({"workflow", "auto"})

    async def test_given_a_run_in_mode_auto_when_it_ends_then_the_flat_loop_facts_are_reported(
        self, world: World
    ) -> None:
        outcome = await world.run_case("ok", run_mode="auto")
        assert {
            name: outcome.facts[name]
            for name in ("depth", "fan_out", "nested_calls", "stopped_at_cap", "tool_errors")
        } == {
            "depth": 1,
            "fan_out": 0,
            "nested_calls": 2,
            "stopped_at_cap": False,
            "tool_errors": 0,
        }
        # The loop's spend is the store's per-call usage, and the envelope's totals agree.
        assert outcome.facts["nested_cost_usd"] == world.outcome()["cost_usd"]
        assert (world.outcome()["usage_source"], world.outcome()["usage_agrees"]) == (
            "transcript",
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
        with pytest.raises(TargetError, match="invalid x-api-key") as refused:
            await world.run_case("failed", run_mode="auto")
        assert refused.value.usage is None
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    def test_given_a_climb_in_mode_auto_when_created_then_the_target_runs_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        factory = TestFactory()
        factory.installed(tmp_path, monkeypatch)
        climb = factory.climb(tmp_path, sandbox="none").model_copy(update={"mode": "auto"})
        target = create(climb, PriceTableMeter())
        assert target._run_mode == "auto"


class TestConversation:
    """Mode ``interactive``: each follow-up is one more ``agent exec`` turn, given the
    conversation so far (openclaw's ``agent exec`` cannot resume a session), and what the user
    says lands in the case user's records."""

    OPENING = "Write the covenant memo into output/memo.docx."
    NOTE = "Your file tools write text only."

    def thread(self, world: World, script: UserScript) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt=script.opening,
            context=thread_context(script),
            workdir=str(world.workdir),
        )

    async def converse(
        self, world: World, script: UserScript, mode: str = "ok", **more: Any
    ) -> RunOutcome:
        target = world.target(mode, run_mode="interactive", **more)
        variant = await world.variant(target)
        return await target.converse(
            variant, self.thread(world, script), Limits(timeout_s=60), GoldenUser(script)
        )

    def tasks(self, world: World) -> list[str]:
        log = Path(str(world.report) + ".tasks").read_text("utf-8").splitlines()
        return [json.loads(line) for line in log]

    def test_given_the_target_when_asked_its_modes_then_it_holds_a_conversation(
        self, world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert world.target("ok").modes() == frozenset({"workflow", "interactive", "auto"})
        factory = TestFactory()
        factory.installed(tmp_path, monkeypatch)
        climb = factory.climb(tmp_path).model_copy(update={"mode": "interactive"})
        refuse_mode(climb, world.target("ok"))

    async def test_given_two_follow_ups_when_conversed_then_each_is_a_turn_given_what_was_said(
        self, world: World
    ) -> None:
        script = UserScript(
            opening=self.OPENING, follow_ups=("Add a line on next steps.", "Shorten it.")
        )
        outcome = await self.converse(world, script)
        opening, second, third = self.tasks(world)
        assert opening.startswith(self.OPENING + "\n\n" + self.NOTE)
        assert second == carried([(opening, "Wrote the memo.")], "Add a line on next steps.")
        assert third == carried(
            [(opening, "Wrote the memo."), ("Add a line on next steps.", "Wrote the memo.")],
            "Shorten it.",
        )
        assert "<user>\n" + self.OPENING in second
        said = [
            (r["replying_to"], r["text"])
            for r in world.trace()
            if r["kind"] == "user" and "replying_to" in r
        ]
        assert said == [
            ("opening", self.OPENING),
            ("end", "Add a line on next steps."),
            ("end", "Shorten it."),
        ]
        result = world.outcome()
        assert (result["turns"], result["ended"]) == (3, "user (script)")
        assert (result["usage_source"], result["usage_agrees"]) == ("transcript", True)
        assert len(outcome.usage) == 6
        assert result["reported_totals"]["input_tokens"] == 3 * 1500
        assert (outcome.facts["user_turns"], outcome.facts["tool_calls"]) == (3, 6)
        assert outcome.output == "Wrote the memo."
        assert outcome.artifacts == ("output/memo.docx",)
        assert world.roots() == []
        assert world.laid_left() == []

    async def test_given_no_follow_up_when_conversed_then_it_is_one_turn(
        self, world: World
    ) -> None:
        await self.converse(world, UserScript(opening=self.OPENING))
        assert len(self.tasks(world)) == 1
        assert (world.outcome()["turns"], world.outcome()["ended"]) == (1, "user (script)")

    async def test_given_a_turn_the_provider_refused_when_conversed_then_no_follow_up_is_asked(
        self, world: World
    ) -> None:
        script = UserScript(opening=self.OPENING, follow_ups=("Add a line.",))
        with pytest.raises(TargetError, match="invalid x-api-key"):
            await self.converse(world, script, "failed")
        assert len(self.tasks(world)) == 1
        assert [r["replying_to"] for r in world.trace() if "replying_to" in r] == ["opening"]
        assert (world.outcome()["turns"], world.outcome()["ended"]) == (1, "turn_failed")
        assert world.roots() == []
        assert world.laid_left() == []

    async def test_given_a_turn_past_the_ceiling_when_conversed_then_the_conversation_ends(
        self, world: World
    ) -> None:
        script = UserScript(opening=self.OPENING, follow_ups=("Add a line.",))
        await self.converse(world, script, max_agent_cost_usd=0.0001)
        assert len(self.tasks(world)) == 1
        assert world.outcome()["ended"] == "cost_ceiling"

    async def test_given_a_workflow_run_when_it_ends_then_the_outcome_says_nothing_of_turns(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        assert "turns" not in world.outcome()
        assert "ended" not in world.outcome()


class TestStore:
    def test_given_no_store_or_a_broken_one_when_read_then_there_is_no_transcript(
        self, tmp_path: Path
    ) -> None:
        assert read_transcript(tmp_path).messages == []
        folder = tmp_path / "agents" / "main" / "agent"
        folder.mkdir(parents=True)
        (folder / "openclaw-agent.sqlite").write_text("not a database")
        assert read_transcript(tmp_path).found is False


class TestFactory:
    def climb(self, tmp_path: Path, **options: Any) -> Climb:
        base = tmp_path / "home"
        base.mkdir(exist_ok=True)
        return Climb.model_validate(
            {
                "id": "oc",
                "target": "openclaw",
                "benchmark": "fake",
                "proposer": "fake",
                "surface": {
                    "kind": "openclaw_home",
                    "root": str(base),
                    "include": options.pop("include", [AGENTS_FILE, CONFIG_FILE]),
                },
                "reward_id": "criterion_pass_rate",
                "budget": {
                    "cap_usd": 1.0,
                    "max_epochs": 1,
                    "case_timeout_s": 60,
                    "cell_estimate_usd": 0.1,
                },
                "target_options": {"model": MODEL, **options},
            }
        )

    def installed(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        entry = tmp_path / "openclaw.mjs"
        entry.write_text("")
        monkeypatch.setenv(OPENCLAW_NODE_ENV, sys.executable)
        monkeypatch.setenv(OPENCLAW_ENTRY_ENV, str(entry))

    def test_given_a_declaration_when_created_then_the_target_has_its_options(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.installed(tmp_path, monkeypatch)
        target = create(self.climb(tmp_path, sandbox="none"), PriceTableMeter())
        assert isinstance(target, OpenclawTarget)

    @pytest.mark.parametrize(
        ("options", "reason"),
        [
            ({"runs_in": "container"}, "runs_in"),
            ({"include": ["AGENTS.md", "plugins/x.ts"]}, "not: plugins/x.ts"),
            ({"sandbox": "docker"}, "auto, seatbelt or none"),
            ({"model": ""}, "target_options.model"),
        ],
    )
    def test_given_a_declaration_it_cannot_run_when_created_then_the_climb_is_refused(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        options: dict[str, Any],
        reason: str,
    ) -> None:
        self.installed(tmp_path, monkeypatch)
        with pytest.raises(ClimbRefused, match=reason):
            create(self.climb(tmp_path, **options), PriceTableMeter())

    def test_given_no_openclaw_when_created_then_the_climb_is_refused_with_where_to_look(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(OPENCLAW_NODE_ENV, sys.executable)
        monkeypatch.setenv(OPENCLAW_ENTRY_ENV, str(tmp_path / "nowhere.mjs"))
        with pytest.raises(ClimbRefused, match=OPENCLAW_ENTRY_ENV):
            create(self.climb(tmp_path), PriceTableMeter())


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "openclaw_smoke"


class TestExamples:
    @pytest.mark.parametrize("name", ["smoke.yaml", "calibrate.yaml"])
    def test_given_an_example_when_loaded_then_it_is_one_cell_on_the_example_home(
        self, name: str
    ) -> None:
        climb = load_climb(EXAMPLES / name)
        assert (climb.target, climb.noise_reading, climb.control) == ("openclaw", "none", False)
        assert (climb.arms_per_epoch, climb.budget.max_epochs, climb.budget.trials) == (1, 1, 1)
        assert climb.surface.root == str(EXAMPLES / "home")
        assert climb.budget.cap_usd <= 1.0

    def test_given_the_example_home_when_read_then_it_is_a_base_the_target_accepts(self) -> None:
        home = load_home(EXAMPLES / "home")
        assert home.tools == ("ls", "read", "write", "edit")
        assert list(home.instructions) == [AGENTS_FILE]

    def test_given_compressed_events_when_read_then_only_a_message_counts_as_unreadable(
        self, tmp_path: Path
    ) -> None:
        # As 2026.12.1 stores a run: the system prompt is a compressed event with no
        # message_role; a compressed message has one.
        folder = tmp_path / "agents" / "main" / "agent"
        folder.mkdir(parents=True)
        store = sqlite3.connect(folder / "openclaw-agent.sqlite", isolation_level=None)
        store.execute(
            "CREATE TABLE transcript_events (session_id TEXT, seq INT, event_json TEXT, "
            "created_at INT, event_zstd BLOB, message_role TEXT)"
        )
        message = {"type": "message", "message": {"role": "user", "content": "hi"}}
        rows = [
            (0, json.dumps({"type": "session"}), None, None),
            (1, None, b"\x28\xb5\x2f\xfd packed system prompt", None),
            (2, json.dumps(message), None, "user"),
        ]
        store.executemany("INSERT INTO transcript_events VALUES ('s1', ?, ?, 0, ?, ?)", rows)
        unpacked = read_transcript(tmp_path)
        assert (unpacked.messages, unpacked.unreadable) == ([message["message"]], 0)
        store.execute(
            "INSERT INTO transcript_events VALUES ('s1', 3, NULL, 0, ?, 'assistant')",
            (b"\x28\xb5\x2f\xfd not zstd",),
        )
        store.close()
        assert read_transcript(tmp_path).unreadable == 1
