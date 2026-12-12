"""The machine-cleanliness probe for hermes in mode interactive. Run it before any real call.

    uv run python examples/interactive_mode_hermes/probe_fake_key.py [runs]

It runs the real hermes driver through the real adapter, in a conversation with a golden user
whose script has two turns, a question's answer and an approval, with a key that cannot work.
Each run gives the agent the user's opening, reaches the provider and is refused there, which
ends the conversation. Before and after, it reads what is registered with launchd, the login
agents folder, the crontab, the processes, the temp folder and the person's ``~/.hermes``, and
prints what changed. It spends nothing. Exit status 0 means every run was refused by the
provider, nothing was registered, nothing is left and the fake key is in no file
(`adapters/common/probe.py`). The user's words reach the driver over its stdin; no key does.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from auto_hillclimb.adapters.common.probe import FAKE_KEYS, run_probe
from auto_hillclimb.adapters.common.providers import KEY_ENVS
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.targets.hermes import ROOT_PREFIX, HermesTarget, hermes_paths
from auto_hillclimb.core.types import Surface
from auto_hillclimb.services.metering import PriceTableMeter

HOME = Path(__file__).parent / "home"
MODEL = "claude-sonnet-5-5"
SCRIPT = UserScript(
    opening="Write a status note for the client into output/status.md.",
    answers=("Acme Ltd",),
    approvals=(True,),
    follow_ups=("Add one line on next steps.",),
)


async def main(runs: int) -> int:
    python, export = hermes_paths()
    target = HermesTarget(
        Surface(kind="hermes_home", root=str(HOME), include=("SOUL.md", "config.yaml")),
        PriceTableMeter(),
        model=MODEL,
        python=python,
        source=export,
        environ={KEY_ENVS["anthropic"]: FAKE_KEYS["anthropic"]},
        run_mode="interactive",
    )
    hermes_home = Path.home() / ".hermes"
    return await run_probe(
        target,
        HOME,
        who="hermes",
        processes="hermes|driver.py",
        root_prefix=ROOT_PREFIX,
        runs=runs,
        refused=lambda error: "401" in error,
        extra={
            "a hermes home in the person's home": lambda: (
                {str(hermes_home)} if hermes_home.exists() else set()
            )
        },
        fake_key=FAKE_KEYS["anthropic"],
        user=lambda: GoldenUser(SCRIPT),
        thread=thread_context(SCRIPT),
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2)))
