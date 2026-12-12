"""The fake-key probe for the rlm target. Run it before any real call.

    uv run --extra anthropic python examples/rlm/probe_fake_key.py

It runs the real target (the real REPL, in the macOS sandbox, and the provider's real SDK)
on one case of ``cases.jsonl`` with a key that cannot work, so the first root call reaches the
provider and is refused. It spends nothing. Exit status 0 means the call was refused, nothing
was spent, no REPL process or sandbox folder is left, and the fake key is in no file.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from auto_hillclimb.adapters.common.probe import FAKE_KEY
from auto_hillclimb.adapters.common.process import alive
from auto_hillclimb.adapters.targets.rlm import RlmTarget
from auto_hillclimb.adapters.targets.rlm.repl import REPL_ROOT_PREFIX
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Arm, CaseInput, Limits, Surface
from auto_hillclimb.engine.runner import CellCalls
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter

HERE = Path(__file__).parent


async def main() -> int:
    case = json.loads((HERE / "cases.jsonl").read_text("utf-8").splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="ahc-probe-") as folder:
        run = Path(folder).resolve()
        temp = run / "temp"
        temp.mkdir()
        target = RlmTarget(
            Surface(
                kind="rlm_harness",
                root=str(HERE / "harness"),
                include=("instruction.md", "config.yaml"),
            ),
            PriceTableMeter(),
            model="claude-sonnet-5-5",
            sub_model="claude-haiku-5-5",
            sandbox="seatbelt",
            environ={"ANTHROPIC_API_KEY": FAKE_KEY},
            temp_parent=temp,
        )
        variant = await target.build(
            HERE / "harness", Arm(id="base", kind="base", fingerprint="f"), run / "variant"
        )
        workdir = run / "work"
        workdir.mkdir()
        calls = CellCalls(
            ("base", case["id"], 0),
            ceiling=0.40,
            limits=Limits(timeout_s=120.0, max_depth=2),
            meter=PriceTableMeter(),
            ledger=FileLedger(run / "ledger"),
        )
        staged = CaseInput(
            case_id=case["id"], prompt=case["prompt"], context=case["context"], workdir=str(workdir)
        )
        try:
            await target.run_loop(variant, staged, Limits(timeout_s=120.0), calls)
            print("answered (it should have been refused)")
            return 1
        except TargetError as exc:
            print(f"refused: {exc}")
        records = FileLedger(run / "ledger").nested(("base", case["id"], 0))
        spent = sum(r.cost_usd for r in records)
        trace = (workdir / "trace.jsonl").read_text("utf-8")
        pid = int(trace.split('"pid": ')[1].split(",")[0])
        left = [p.name for p in temp.iterdir() if p.name.startswith(REPL_ROOT_PREFIX)]
        leaked = [
            str(p)
            for p in run.rglob("*")
            if p.is_file() and FAKE_KEY in p.read_text("utf-8", "replace")
        ]
        print(f"spent {spent}; REPL alive {alive(pid)}; left {left}; key in {leaked}")
        return 0 if spent == 0 and not alive(pid) and not left and not leaked else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
