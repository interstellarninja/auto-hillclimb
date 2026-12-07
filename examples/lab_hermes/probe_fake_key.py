"""The machine-cleanliness probe for the hermes target. Run it before any real call.

    uv run python examples/lab_hermes/probe_fake_key.py [runs]

It runs the real hermes driver through the real adapter with a key that cannot work, so every
run reaches the provider and is refused. Before and after, it reads what is registered with
launchd, the login agents folder, the crontab, the processes and the temp folder, and prints
what changed. It spends nothing. Exit status 0 means nothing was registered and nothing is
left; the fake key is the only credential involved.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

from auto_hillclimb.adapters.targets.hermes import HermesTarget, hermes_paths
from auto_hillclimb.adapters.targets.hermes.adapter import ROOT_PREFIX
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Arm, CaseInput, Limits, Surface
from auto_hillclimb.services.metering import PriceTableMeter

HOME = Path(__file__).parent / "home"
FAKE_KEY = "sk-ant-api03-" + "FAKE" * 8 + "-0000"
MODEL = "claude-sonnet-5-5"


def said(*argv: str) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    return done.stdout


def snapshot() -> dict[str, set[str]]:
    jobs = {line.split("\t")[-1] for line in said("launchctl", "list").splitlines()}
    agents = Path.home() / "Library" / "LaunchAgents"
    temp = Path(tempfile.gettempdir())
    return {
        # Spotlight's workers come and go on their own.
        "launchd jobs": {job for job in jobs if "mdworker" not in job},
        "login agents": {p.name for p in agents.iterdir()} if agents.is_dir() else set(),
        "crontab": set(said("crontab", "-l").splitlines()),
        "hermes processes": set(said("pgrep", "-fl", "hermes|driver.py").splitlines()),
        "throwaway roots": {p.name for p in temp.glob(f"{ROOT_PREFIX}*")},
        "a hermes home in the person's home": {
            str(p) for p in [Path.home() / ".hermes"] if p.exists()
        },
    }


async def main(runs: int) -> int:
    python, export = hermes_paths()
    before = snapshot()
    with tempfile.TemporaryDirectory(prefix="ahc-probe-") as folder:
        run = Path(folder).resolve()
        surface = Surface(kind="hermes_home", root=str(HOME), include=("SOUL.md", "config.yaml"))
        target = HermesTarget(
            surface,
            PriceTableMeter(),
            model=MODEL,
            python=python,
            source=export,
            environ={"ANTHROPIC_API_KEY": FAKE_KEY},
        )
        variant = await target.build(
            HOME, Arm(id="base", kind="base", fingerprint="f"), run / "variants" / "base"
        )
        refused = 0
        for index in range(runs):
            workdir = run / "work" / f"t{index}"
            (workdir / "documents").mkdir(parents=True)
            (workdir / "documents" / "note.txt").write_text("hello\n", "utf-8")
            case = CaseInput(
                case_id="probe", prompt="Read documents/note.txt.", workdir=str(workdir)
            )
            try:
                await target.run_case(variant, case, Limits(timeout_s=120.0))
            except TargetError as exc:
                refused += "401" in str(exc)
                print(f"run {index + 1}: {exc}")
        leaked = [
            str(path.relative_to(run))
            for path in run.rglob("*")
            if path.is_file() and FAKE_KEY.encode() in path.read_bytes()
        ]
    after = snapshot()
    clean = refused == runs and not leaked
    print(f"\n{refused} of {runs} runs reached the provider and were refused")
    print(f"files of the run directory holding the fake key: {leaked or 'none'}")
    for name, was in before.items():
        new, lost = sorted(after[name] - was), sorted(was - after[name])
        clean = clean and not new
        print(f"{name}: {len(was)} before, {len(after[name])} after; new {new}; gone {lost}")
    print("\nclean" if clean else "\nNOT CLEAN")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)))
