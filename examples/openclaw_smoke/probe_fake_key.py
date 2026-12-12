"""The machine-cleanliness probe for the openclaw target. Run it before any real call.

    uv run python examples/openclaw_smoke/probe_fake_key.py [runs] [workflow|auto|interactive]

It runs the real openclaw launcher through the real adapter with a key that cannot work, so
every run reaches the provider and is refused. Before and after, it reads what is registered
with launchd, the login agents folder, the crontab, the processes, the temp folder and the
person's ``~/.openclaw``, and prints what changed. It spends nothing. Exit status 0 means
every run was refused by the provider, nothing was registered and nothing is left; the fake
key is the only credential involved (`adapters/common/probe.py`). In mode ``interactive``
each run is a conversation with a golden user whose script has a follow-up; its first turn is
refused, which ends the conversation.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from auto_hillclimb.adapters.common.probe import FAKE_KEY, run_probe
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.targets.openclaw import ROOT_PREFIX, OpenclawTarget, openclaw_paths
from auto_hillclimb.core.types import RunMode, Surface
from auto_hillclimb.services.metering import PriceTableMeter

HOME = Path(__file__).parent / "home"
MODEL = "claude-haiku-5-5"
SCRIPT = UserScript(
    opening="Write a status note into output/status.md.",
    follow_ups=("Add one line on next steps.",),
)


async def main(runs: int, mode: RunMode) -> int:
    node, entry = openclaw_paths()
    target = OpenclawTarget(
        Surface(kind="openclaw_home", root=str(HOME), include=("AGENTS.md", "openclaw.json")),
        PriceTableMeter(),
        model=MODEL,
        node=node,
        entry=entry,
        environ={"ANTHROPIC_API_KEY": FAKE_KEY},
        run_mode=mode,
    )
    state = Path.home() / ".openclaw"
    return await run_probe(
        target,
        HOME,
        who="openclaw",
        processes="openclaw",
        root_prefix=ROOT_PREFIX,
        runs=runs,
        refused=lambda error: "401" in error or "invalid x-api-key" in error,
        extra={
            "openclaw state in the person's home": lambda: {str(state)} if state.exists() else set()
        },
        user=(lambda: GoldenUser(SCRIPT)) if mode == "interactive" else None,
        thread=thread_context(SCRIPT) if mode == "interactive" else None,
    )


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    named = sys.argv[2] if len(sys.argv) > 2 else "workflow"
    mode: RunMode = (
        "auto" if named == "auto" else "interactive" if named == "interactive" else "workflow"
    )
    sys.exit(asyncio.run(main(runs, mode)))
