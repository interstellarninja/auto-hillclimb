"""The machine-cleanliness probe for the pi target. Run it before any real call.

    uv run python examples/pi/probe_fake_key.py [runs] [anthropic|openai] [MODE]

MODE is workflow (the default), auto or interactive.

It runs the real pi through the real adapter, in the macOS sandbox, with a key that cannot
work, so every run reaches the provider and is refused. Before and after, it reads what is
registered with launchd, the login agents folder, the crontab, the processes, the temp folder,
the entries of the home folder and the shell profiles, and prints what changed. It spends
nothing. Exit status 0 means every run was refused by the provider, nothing was registered,
nothing is left, and the fake key is in no file (`adapters/common/probe.py`). With ``openai``
the agent folder is copied and pinned to a GPT model, and pi is given a fake
``OPENAI_API_KEY`` alone.

The mode is the climb's (`Climb.mode`, default ``workflow``). In ``auto`` the target reports
the loop facts. In ``interactive`` each run is a conversation with a golden user whose script
follows up once; the refused first turn ends it. A refused turn cannot reach a follow-up, so
the interactive probe then checks the resume path itself: two runs of pi in one throwaway
root, laid out and started as the adapter does, the second with ``--continue``; both are
refused, and the second must land in the session file the first wrote.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import cast, get_args

from auto_hillclimb.adapters.common.probe import (
    FAKE_KEYS,
    folder_entries,
    profile_hashes,
    provider_home,
    run_probe,
    snapshot,
)
from auto_hillclimb.adapters.common.process import run_child, write_guard
from auto_hillclimb.adapters.common.providers import KEY_ENVS, PROVIDERS, Provider
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.targets.pi import ROOT_PREFIX, PiTarget, pi_command, pi_paths
from auto_hillclimb.core.types import Arm, RunMode, Surface
from auto_hillclimb.services.metering import PriceTableMeter

HOME = Path(__file__).parent / "home"
MODELS: dict[Provider, str] = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-6.1-terra"}
#: What each provider says to a key it does not know, as pi reports it.
REFUSALS: dict[Provider, str] = {"anthropic": "invalid x-api-key", "openai": "Incorrect API key"}
SCRIPT = UserScript(
    opening="Read documents/note.txt and say what it holds.",
    follow_ups=("Now write it into output/note.md.",),
)
PROCESSES = "coding-agent|pi-node"


def pinned(text: str, provider: Provider) -> str:
    settings = json.loads(text)
    settings.update(defaultProvider=provider, defaultModel=MODELS[provider])
    return json.dumps(settings, indent=2) + "\n"


def _user_texts(sessions: Path) -> list[list[str]]:
    """The user messages of each session file under ``sessions``, file by file."""
    found: list[list[str]] = []
    for path in sorted(sessions.rglob("*.jsonl")):
        texts: list[str] = []
        for line in path.read_text("utf-8").splitlines():
            message = json.loads(line).get("message") or {}
            if message.get("role") == "user":
                content = message.get("content")
                texts.append(
                    content
                    if isinstance(content, str)
                    else "".join(b.get("text", "") for b in content or [] if isinstance(b, dict))
                )
        found.append(texts)
    return found


async def resume_check(target: PiTarget, home: Path, provider: Provider) -> bool:
    """Two refused runs of the real pi in one root, the second resumed with ``--continue``,
    laid out, started and confined by the adapter's own methods (reached into on purpose:
    a refused turn never reaches the adapter's follow-up). True when the second run's message
    landed in the session file the first wrote, the root is gone and nothing was left."""
    key = FAKE_KEYS[provider]
    before = snapshot("pi", PROCESSES, ROOT_PREFIX, {})
    with tempfile.TemporaryDirectory(prefix="ahc-probe-") as folder:
        run = Path(folder).resolve()
        variant = await target.build(
            home, Arm(id="base", kind="base", fingerprint="f"), run / "variants" / "base"
        )
        files = target._load(Path(variant.root))
        workdir = run / "work" / "resume"
        (workdir / "output").mkdir(parents=True)
        root = target._root(variant, workdir)
        lines: list[str] = []
        try:
            write_guard(root / "guard")
            target._lay_out(root, variant, files)
            for message, resume in (("first message", False), ("second message", True)):
                ended = await run_child(
                    target._argv(root, workdir, files, message, True, resume=resume),
                    cwd=workdir,
                    env=target._child_env(root, key),
                    timeout_s=120.0,
                    on_line=lines.append,
                    marker=str(root),
                )
                print(f"resume check, {message}: status {ended.returncode}")
            sessions = _user_texts(root / "sessions")
        finally:
            shutil.rmtree(root, ignore_errors=True)
        refusals = sum(REFUSALS[provider] in line for line in lines)
        leaked = [p.name for p in run.rglob("*") if p.is_file() and key.encode() in p.read_bytes()]
    after = snapshot("pi", PROCESSES, ROOT_PREFIX, {})
    left = {name: sorted(after[name] - was) for name, was in before.items() if after[name] - was}
    resumed = sessions == [["first message", "second message"]]
    print(f"resume check: session files and their user messages: {sessions}")
    print(f"resume check: provider refusals in the stream: {refusals}; key in files: {leaked}")
    print(f"resume check: new since before: {left or 'nothing'}")
    return resumed and refusals >= 2 and not leaked and not left and not root.exists()


async def main(runs: int, provider: Provider, mode: RunMode) -> int:
    node, export = pi_paths()
    with tempfile.TemporaryDirectory(prefix="ahc-probe-home-") as folder:
        home = provider_home(
            HOME, Path(folder), "settings.json", lambda text: pinned(text, provider)
        )
        target = PiTarget(
            Surface(
                kind="pi_agent_folder",
                root=str(home),
                include=("APPEND_SYSTEM.md", "SYSTEM.md", "settings.json"),
            ),
            PriceTableMeter(),
            model=MODELS[provider],
            provider=provider,
            command=pi_command(node, export),
            readable=(export,),
            sandbox="seatbelt",
            environ={KEY_ENVS[provider]: FAKE_KEYS[provider]},
            run_mode=mode,
        )
        interactive = mode == "interactive"
        status = await run_probe(
            target,
            home,
            who="pi",
            processes=PROCESSES,
            root_prefix=ROOT_PREFIX,
            runs=runs,
            refused=lambda error: "401" in error and REFUSALS[provider] in error,
            extra={
                "home folder entries": folder_entries(Path.home()),
                "shell profiles": profile_hashes(Path.home()),
            },
            kept=("shell profiles",),
            sandboxed=True,
            fake_key=FAKE_KEYS[provider],
            user=(lambda: GoldenUser(SCRIPT)) if interactive else None,
            thread=thread_context(SCRIPT) if interactive else None,
        )
        if interactive:
            resumed = await resume_check(target, home, provider)
            print("\nresume check: clean" if resumed else "\nresume check: NOT CLEAN")
            status = status or (0 if resumed else 1)
        return status


if __name__ == "__main__":
    chosen = sys.argv[2] if len(sys.argv) > 2 else "anthropic"
    if chosen not in PROVIDERS:
        sys.exit(f"the provider is one of {', '.join(PROVIDERS)}")
    mode = sys.argv[3] if len(sys.argv) > 3 else "workflow"
    if mode not in get_args(RunMode):
        sys.exit(f"the mode is one of {', '.join(get_args(RunMode))}")
    sys.exit(
        asyncio.run(
            main(
                int(sys.argv[1]) if len(sys.argv) > 1 else 10,
                cast(Provider, chosen),
                cast(RunMode, mode),
            )
        )
    )
