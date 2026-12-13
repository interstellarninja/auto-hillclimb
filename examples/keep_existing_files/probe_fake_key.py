"""A zero-spend probe: the staged files and openclaw's template reach the real openclaw.

    uv run python examples/keep_existing_files/probe_fake_key.py

It stages two cases of this set (a dated note, and a file longer than one read returns) as
the benchmark does, and runs each through the real openclaw launcher and the real adapter
under the macOS sandbox with a key that cannot work, so the run reaches the provider and is
refused. It then checks that the file staged under ``output/`` sat in the workspace openclaw
was given and is byte for byte what the case holds, that the instructions the run recorded
are this folder's ``AGENTS.md`` and ``SOUL.md`` (openclaw's templates as seeded), and that no
file of the run holds the key. Exit status 0: all of it held. For what a run leaves on the
machine, run ``examples/openclaw_smoke/probe_fake_key.py``.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.common.probe import FAKE_KEY
from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.adapters.targets.openclaw import OpenclawTarget, openclaw_paths
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Arm, Limits, Surface
from auto_hillclimb.services.metering import PriceTableMeter

FOLDER = Path(__file__).parent
HOME = FOLDER / "home-openclaw-upstream"
CASES = ("s01-note-dentist", "s07-long-meter")


async def main() -> int:
    node, entry = openclaw_paths()
    target = OpenclawTarget(
        Surface(kind="openclaw_home", root=str(HOME), include=("AGENTS.md",)),
        PriceTableMeter(),
        model="claude-sonnet-5-5",
        node=node,
        entry=entry,
        environ={"ANTHROPIC_API_KEY": FAKE_KEY},
        sandbox="seatbelt",
    )
    bench = EpisodesBenchmark(
        FOLDER / "cases" / "cases.jsonl", success=[{"id": "written", "file": "deliverable"}]
    )
    ok = True
    with tempfile.TemporaryDirectory(prefix="ahc-probe-") as folder:
        run = Path(folder).resolve()
        variant = await target.build(
            HOME, Arm(id="base", kind="base", fingerprint="f"), run / "variants" / "base"
        )
        for case in (c for c in bench.cases("full") if c.id in CASES):
            workdir = run / "work" / case.id
            staged = bench.stage(case, workdir)
            refused = False
            try:
                await target.run_case(variant, staged, Limits(timeout_s=120.0))
                print(f"{case.id}: answered (it should have been refused)")
            except TargetError as exc:
                refused = "401" in str(exc) or "invalid x-api-key" in str(exc)
                print(f"{case.id}: {exc}")
            existing = case.metadata["existing_files"]
            assert isinstance(existing, dict)
            whole = all(
                (workdir / name).read_text("utf-8") == text for name, text in existing.items()
            )
            records = [
                json.loads(line)
                for line in trace_file(workdir).read_text("utf-8").splitlines()
                if line.strip()
            ]
            first = next(r for r in records if r.get("kind") == "run" or "instructions" in r)
            body = first.get("data", first)
            laid = body["instructions"]
            template = all(
                laid.get(name) == (HOME / name).read_text("utf-8")
                for name in ("AGENTS.md", "SOUL.md")
            )
            sandboxed = body["sandbox"] == "seatbelt"
            print(
                f"{case.id}: refused by the provider {refused}; staged files whole {whole} "
                f"({', '.join(sorted(existing))}); template in the run's instructions "
                f"{template}; sandbox {body['sandbox']}"
            )
            ok = ok and refused and whole and template and sandboxed
        leaked = [
            str(p.relative_to(run))
            for p in run.rglob("*")
            if p.is_file() and FAKE_KEY.encode() in p.read_bytes()
        ]
        print(f"files holding the key: {leaked or 'none'}")
    return 0 if ok and not leaked else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
