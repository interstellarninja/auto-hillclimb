"""Auto steering's command: a driver pursues a goal by running climbs.

auto <goal.yaml> --driver NAME:ARG [--runs-dir runs]
    run or resume the goal; each climb is an ordinary run directory under the runs folder,
    the goal's own record is under <runs>/goals/<id>/. It stops at the goal's end, at a hold
    that waits for a person (answer with `asks` and `decide`; a release then `release`),
    or at a halt. Nothing schedules it: a trigger outside starts it again.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from auto_hillclimb.api.command import SPENDS, Commands, ExitCode, add_command
from auto_hillclimb.api.compose import compose, compose_driver, load_goal
from auto_hillclimb.core.types import Climb, Terminal
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.services.standing import climb_lock
from auto_hillclimb.steering.auto import render_goal, run_auto
from auto_hillclimb.steering.interactive import render_asks
from auto_hillclimb.steering.workflow import run_workflow

__all__ = ["add_commands"]


def add_commands(commands: Commands) -> None:
    run = add_command(
        commands,
        "auto",
        "a driver pursues a goal by running climbs",
        tag=SPENDS,
        example=(
            "auto-hillclimb auto examples/fake_goal.yaml --driver"
            " scripted:examples/fake_driver.yaml"
        ),
    )
    run.add_argument("goal", type=Path, help="the goal declaration (YAML)")
    run.add_argument(
        "--driver",
        required=True,
        metavar="NAME:ARG",
        help="the driver in the seat a declaration would fill, e.g. scripted:driver.yaml",
    )
    run.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("runs"),
        metavar="DIR",
        help="the folder run directories are made in (default: runs)",
    )
    run.set_defaults(handler=_auto)


def _auto(args: argparse.Namespace) -> int:
    goal, templates = load_goal(args.goal)
    # The cited price table: a driver that reports usage is priced by it, never guessed.
    meter = PriceTableMeter()
    driver = compose_driver(args.driver, goal, meter)

    async def run_climb(climb: Climb, run_dir: Path) -> Terminal:
        built = compose(climb)
        with climb_lock(args.runs_dir, climb):
            return await run_workflow(
                climb,
                run_dir=run_dir,
                **built.adapters(),
            )

    result = asyncio.run(
        run_auto(goal, templates, driver, run_climb, runs_root=args.runs_dir, meter=meter)
    )
    sys.stdout.write(render_goal(args.runs_dir, goal.id))
    if result.paused:
        sys.stdout.write(f"\npaused: {result.paused}\n")
    for where, ask in result.pending:
        sys.stdout.write("\n" + render_asks(where, [ask]))
    if result.end is None:
        # A hold or a halted runs folder: the goal waits for a person.
        return ExitCode.WAITING
    return ExitCode.OK if result.end.kind == "done" else ExitCode.ENDED_UNREPORTED
