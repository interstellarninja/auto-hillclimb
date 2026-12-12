"""The widen command: a narrowed climb's winner handed to a check over a wider case set.

widen <run_dir> --id NEW [--case ID ...]
    write <run_dir>/widen/NEW/climb.yaml and its surface/: the ended climb's declaration on
    its winner's files (else its promoted leader's), on every case or on the cases named
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from auto_hillclimb.api.command import WRITES, Commands, ExitCode, add_command
from auto_hillclimb.steering.widen import widen

__all__ = ["add_commands"]


def add_commands(commands: Commands) -> None:
    child = add_command(
        commands,
        "widen",
        "write a child climb that checks a narrowed climb's winner on a wider case set",
        tag=WRITES,
        example="auto-hillclimb widen /tmp/runs/fake-climb --id fake-climb-wide",
    )
    child.add_argument("run_dir", type=Path, help="an ended climb narrowed by case_ids")
    child.add_argument("--id", required=True, dest="new_id", help="the child climb's id")
    child.add_argument(
        "--case",
        action="append",
        default=[],
        dest="case_ids",
        metavar="ID",
        help="a case the child runs, repeated; every one of the parent's and more "
        "(default: every case)",
    )
    child.set_defaults(handler=_widen)


def _widen(args: argparse.Namespace) -> int:
    text, _ = widen(args.run_dir, args.new_id, args.case_ids)
    sys.stdout.write(text)
    return ExitCode.OK
