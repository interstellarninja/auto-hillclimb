"""The operator's view of where climbs are.

status <run_dir>               one climb: phase, epoch, spend against the cap, open asks,
                               the last event and the command that moves it on
status [--runs-dir DIR]        one line per climb under a runs folder
status <run_dir> --wait        block until the climb ends, waits on a person or stops
       [--timeout SECONDS]     running; exit with the code that says which
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from auto_hillclimb.api.command import (
    READ_ONLY,
    Commands,
    ExitCode,
    UsageError,
    add_command,
    add_json_flag,
    write_json,
)
from auto_hillclimb.core.status import COMMAND, ClimbStatus
from auto_hillclimb.services.standing import halted
from auto_hillclimb.services.status import (
    climb_status,
    render_status,
    render_status_list,
    runs_status,
    wait_for,
)

__all__ = ["add_commands"]


def add_commands(commands: Commands) -> None:
    status = add_command(
        commands,
        "status",
        "where a climb is, or one line per climb under a runs folder",
        tag=READ_ONLY,
        example="auto-hillclimb status /tmp/runs/fake-climb",
    )
    status.add_argument(
        "run_dir",
        type=Path,
        nargs="?",
        help="a run directory, <runs-dir>/<climb id>; leave out to list a runs folder",
    )
    status.add_argument(
        "--runs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="list every climb under this runs folder (default, with no run directory: runs)",
    )
    status.add_argument(
        "--wait",
        action="store_true",
        help="block until the climb ends, waits on a person or stops running; exit with "
        "the code that says which (0, 1, 6; 7 at the timeout)",
    )
    status.add_argument(
        "--timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="with --wait: give up after this long, exit 7 (default: no limit)",
    )
    add_json_flag(status)
    status.set_defaults(handler=_status)


def _code(status: ClimbStatus) -> ExitCode:
    """The code `run`, `interactive` or `auto` would have exited with at this point."""
    if status.phase == "waiting":
        return ExitCode.WAITING
    if status.phase == "ended" and status.terminal != "reported":
        return ExitCode.ENDED_UNREPORTED
    if status.phase == "ended" and any(a.person_only for a in status.asks):
        return ExitCode.WAITING
    return ExitCode.OK


def _timed_out(status: ClimbStatus, timeout_s: float) -> str:
    """The line on standard error when ``--wait`` timed out: a climb not running is not said
    to be running."""
    if status.phase == "running":
        return f"timed out after {timeout_s:g} s with the climb still running: wait again\n"
    return (
        f"timed out after {timeout_s:g} s with the climb {status.phase}, not running: no "
        "process took its lock during the wait; its next line says what moves it on\n"
    )


def _print(status: ClimbStatus, as_json: bool) -> None:
    if as_json:
        write_json(status.model_dump(mode="json"))
    else:
        sys.stdout.write(render_status(status))


def _status(args: argparse.Namespace) -> int:
    if args.run_dir is not None and args.runs_dir is not None:
        raise UsageError("status takes a run directory or --runs-dir, not both")
    if (args.wait or args.timeout is not None) and args.run_dir is None:
        raise UsageError("--wait and --timeout take a run directory")
    if args.timeout is not None and not args.wait:
        raise UsageError("--timeout goes with --wait")
    if args.run_dir is not None:
        if args.run_dir.is_dir() and not (args.run_dir / "climb.json").exists():
            raise FileNotFoundError(
                f"{args.run_dir} is not a run directory: it has no climb.json; to list the "
                f"climbs under a runs folder: {COMMAND} status --runs-dir {args.run_dir}"
            )
        if args.wait:
            waited = wait_for(args.run_dir, args.timeout)
            _print(waited.status, args.json)
            if waited.timed_out:
                sys.stderr.write(_timed_out(waited.status, args.timeout))
                return ExitCode.TIMED_OUT
            return _code(waited.status)
        _print(climb_status(args.run_dir), args.json)
        return ExitCode.OK
    root: Path = args.runs_dir or Path("runs")
    every = runs_status(root)
    if args.json:
        flag = halted(root)
        write_json(
            {
                "runs_dir": str(root),
                "halted": flag.reason if flag else None,
                "climbs": [s.model_dump(mode="json") for s in every],
            }
        )
    else:
        sys.stdout.write(render_status_list(root, every))
    return ExitCode.OK
