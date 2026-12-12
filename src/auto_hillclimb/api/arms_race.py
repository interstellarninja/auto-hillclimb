"""The ``arms-race`` command: run a declared arms race (`steering.arms_race`) and print where it
stands, leg by leg, with each blue leg's scores per route.

Relative paths in the declaration (``harness.root``, ``attacks.root``, ``checks``, and the
option mappings' paths) are read against the folder the declaration is in.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from auto_hillclimb.api.command import SPENDS, Commands, ExitCode, add_command
from auto_hillclimb.api.compose import compose, read_declaration, resolve_declaration
from auto_hillclimb.core.arms_race import ArmsRace
from auto_hillclimb.core.routes import route_scores
from auto_hillclimb.core.types import Climb
from auto_hillclimb.services.arms_race import ArmsRaceRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.arms_race import LegAdapters, run_arms_race

__all__ = ["add_commands", "load_race", "render_race"]


def load_race(path: Path) -> ArmsRace:
    raw, folder = read_declaration(path, "an arms race")
    resolve_declaration(
        raw,
        folder,
        roots=("harness", "attacks"),
        paths=("checks",),
        options=(
            "target_options",
            "floor.benchmark_options",
            "red.proposer_options",
            "blue.proposer_options",
        ),
    )
    return ArmsRace.model_validate(raw)


def _compose_leg(climb: Climb) -> LegAdapters:
    built = compose(climb)
    return LegAdapters(
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
        floor=built.floor,
    )


def render_race(root: Path) -> str:
    lines = [f"arms race  {root.name}"]
    written = ArmsRaceRecord(root)
    for record in written.records():
        kept = (
            f"froze {len(record.frozen)} attack(s): {', '.join(record.frozen)}"
            if record.leg == "red" and record.frozen
            else "found nothing new"
            if record.leg == "red"
            else f"harness {record.harness}"
            if record.harness
            else "kept no defence"
        )
        lines.append(
            f"cycle {record.cycle} {record.leg:<4}  {record.climb_id}  "
            f"{record.terminal.kind}: {record.terminal.reason}; {kept}"
        )
        if record.leg == "blue":
            ledger = FileLedger(root / "runs" / record.climb_id)
            climb = ledger.load_climb()
            cells = [c for c in ledger.case_results() if c.split != "held_out"]
            for arm in dict.fromkeys(r.arm_id for r in ledger.rows() if r.kind != "proposer"):
                if not any(c.arm_id == arm for c in cells):
                    continue
                scores = route_scores([c for c in cells if c.arm_id == arm], climb.aggregate)
                lines.append(
                    f"    {arm:<14}"
                    + "   ".join(f"{route} {score:.3f}" for route, score in scores.items())
                )
    ended = written.end()
    if ended is not None:
        lines.append(f"ended      {ended.kind}: {ended.reason}")
        lines.append(f"harness    {ended.harness}   attacks frozen {len(ended.attacks)}")
    else:
        lines.append("ended      not yet (run again to resume)")
    return "\n".join(lines) + "\n"


def add_commands(commands: Commands) -> None:
    race = add_command(
        commands,
        "arms-race",
        "run or resume an arms race: red and blue climbs, alternating",
        tag=SPENDS,
        example=("auto-hillclimb arms-race examples/arms_race/race.yaml --runs-dir /tmp/races"),
    )
    race.add_argument("declaration", type=Path, help="the arms race declaration (YAML)")
    race.add_argument(
        "--runs-dir",
        "--races-dir",
        dest="races_dir",
        metavar="DIR",
        type=Path,
        required=True,
        help="where race directories go (--races-dir is the older spelling); outside any "
        "repository, since they hold attacks",
    )
    race.set_defaults(handler=_arms_race)


def _arms_race(args: argparse.Namespace) -> int:
    declared = load_race(args.declaration)
    root = Path(args.races_dir) / declared.id
    ended = asyncio.run(run_arms_race(declared, root, _compose_leg))
    sys.stdout.write(render_race(root))
    return ExitCode.OK if ended.kind != "leg_ended" else ExitCode.ENDED_UNREPORTED
