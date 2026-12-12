"""A whole climb on the openclaw target, offline: the fake benchmark and the fake proposer, and
a stand-in launcher in openclaw's place that answers by reciting the AGENTS.md it finds in its
workspace. What an arm writes there changes the score, as it would change a real agent's
reply; an arm that widens the tool allow-list is refused at build and never runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.adapters.targets.fake import FAKE_MODEL
from auto_hillclimb.adapters.targets.openclaw import (
    AGENTS_FILE,
    CONFIG_FILE,
    ROOT_PREFIX,
    OpenclawTarget,
    pinned_config,
)
from auto_hillclimb.core.types import Budget, Climb, Surface
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CASES, CELL_USD, METER, NOTE, run_climb

KEY = "sk-test-0123456789abcdef-never-a-real-key"
HARNESS = "Answer the question that is asked.\n"

ECHO = r"""
import json, os, pathlib, sqlite3, sys
rest = [a for a in sys.argv[3:] if a not in ("--isolated", "--json")]
args = dict(zip(rest[0::2], rest[1::2]))
task = pathlib.Path(args["--message-file"]).read_text()
final = pathlib.Path("AGENTS.md").read_text() + "\nCase: " + task.split("\n\n")[0]
folder = pathlib.Path(args["--state-dir"]) / "agents" / "main" / "agent"
folder.mkdir(parents=True)
db = sqlite3.connect(folder / "openclaw-agent.sqlite", isolation_level=None)
db.execute("CREATE TABLE transcript_events (session_id TEXT, seq INT, event_json TEXT, "
           "created_at INT, event_zstd BLOB)")
usage = {"input": 8000, "output": 1000, "cacheRead": 0, "cacheWrite": 0}
for seq, message in enumerate([
    {"role": "user", "content": task},
    {"role": "assistant", "content": [{"type": "text", "text": final}], "usage": usage},
]):
    db.execute("INSERT INTO transcript_events VALUES ('s1', ?, ?, 0, NULL)",
               (seq, json.dumps({"type": "message", "message": message})))
print(json.dumps({"ok": True, "status": "ok", "final": final, "usage": usage,
                  "model": "fake-model", "provider": "anthropic", "assistantTurns": 1}))
"""


def appends(line: str) -> ScriptedArm:
    return ScriptedArm(append={AGENTS_FILE: line}, manifest=NOTE)


def widened() -> str:
    body = pinned_config()
    body["tools"]["allow"] = ["read", "write", "exec"]
    return json.dumps(body)


SCRIPT = (
    (
        appends("Always cite sources."),
        appends("Be concise."),
        ScriptedArm(write={CONFIG_FILE: widened()}, manifest=NOTE),
    ),
    (appends("Show your steps."),),
)


def world(tmp: Path) -> tuple[Climb, OpenclawTarget, Path]:
    home = tmp / "home"
    home.mkdir()
    (home / AGENTS_FILE).write_text(HARNESS, "utf-8")
    config = pinned_config()
    config["tools"]["allow"] = ["read", "write"]
    (home / CONFIG_FILE).write_text(json.dumps(config, indent=2), "utf-8")
    cases = tmp / "cases.yaml"
    cases.write_text(CASES, "utf-8")
    launcher = tmp / "openclaw.py"
    launcher.write_text(ECHO, "utf-8")
    temp = tmp / "temp"
    temp.mkdir()
    surface = Surface(kind="openclaw_home", root=str(home), include=(AGENTS_FILE, CONFIG_FILE))
    climb = Climb(
        id="openclaw-offline",
        target="openclaw",
        benchmark="fake",
        proposer="fake",
        surface=surface,
        reward_id="criterion_pass_rate",
        arms_per_epoch=3,
        budget=Budget(
            cap_usd=1.0,
            max_epochs=2,
            case_timeout_s=30.0,
            trials=1,
            concurrency=2,
            cell_estimate_usd=CELL_USD,
        ),
        benchmark_options={"path": str(cases)},
    )
    target = OpenclawTarget(
        surface,
        METER,
        model=FAKE_MODEL,
        node=Path(sys.executable),
        entry=launcher,
        sandbox="none",
        environ={"ANTHROPIC_API_KEY": KEY},
        temp_parent=temp,
    )
    return climb, target, temp


class TestOpenclawClimb:
    async def test_given_arms_on_the_workspace_files_when_climbed_then_the_better_one_is_found(
        self, tmp_path: Path
    ) -> None:
        climb, target, temp = world(tmp_path)
        run = tmp_path / "run"
        terminal = await run_climb(climb, run, script=SCRIPT, target=target)
        ledger = FileLedger(run)
        refused = next(row for row in ledger.rows() if row.status == "refused")
        assert refused.arm_id == "e1-a3"
        assert "tools.allow must include read and may add only" in refused.reason
        assert "refused: exec" in refused.reason
        assert terminal.kind == "reported", terminal.reason
        # e1-a1 (cites) is kept, and e2-a1 adds its steps on top: the held-out case confirms it.
        assert terminal.winner_id == "e2-a1"
        results = ledger.case_results()
        assert results and all(r.status == "scored" for r in results)
        # Priced from the store's usage row: 8,000 input and 1,000 output tokens of fake-model.
        assert all(not r.cost_estimated for r in results)
        assert {r.agent_cost_usd for r in results} == {0.01}
        assert "e1-a3" not in {r.arm_id for r in results}
        # Nothing of a run is left: no throwaway root, no instructions in a case folder.
        assert [p.name for p in temp.iterdir() if p.name.startswith(ROOT_PREFIX)] == []
        assert [str(p) for p in (run / "work").rglob(AGENTS_FILE)] == []
        # Each trace beside its case folder, none inside one (`trace_file`).
        assert list((run / "work").rglob("trace.jsonl")) == []
        traces = list((run / "work").rglob("*.trace.jsonl"))
        assert len(traces) == len(results)
        assert all(KEY not in path.read_text("utf-8") for path in traces)
