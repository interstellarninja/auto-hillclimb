"""How a command module registers its commands with the ``auto-hillclimb`` parser.

Every command module (`cli`, `arms_race`, `bench`, `interactive`, `auto`) has one function,
``add_commands(commands)``, that adds its parsers to the subcommand group and sets each one's
handler with ``set_defaults(handler=...)``. A handler takes the parsed arguments and returns
the exit code; `cli.main` reports the errors it raises.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from enum import IntEnum

__all__ = [
    "READ_ONLY",
    "SPENDS",
    "WRITES",
    "Commands",
    "ExitCode",
    "Handler",
    "UsageError",
    "add_command",
    "add_json_flag",
    "write_json",
]

#: The subcommand group a command module adds its parsers to.
type Commands = argparse._SubParsersAction[argparse.ArgumentParser]
#: A command: the parsed arguments to the exit code.
type Handler = Callable[[argparse.Namespace], int]


class ExitCode(IntEnum):
    """Every exit code the command line uses, one table with `docs/reference/cli.md`."""

    #: Done: a climb reported, a read succeeded, a replay reproduced its record.
    OK = 0
    #: A climb ended ``stopped`` or ``failed``; a goal ended other than ``done``; an arms
    #: race's leg stopped or failed.
    ENDED_UNREPORTED = 1
    #: Refused: an error, an invalid file, a usage error, a rejected message.
    REFUSED = 2
    #: ``bench check``: a scorer was not sound or not checked; ``bench score``: no score.
    NOT_SOUND = 3
    #: ``replay``: a recorded rule did not reproduce its record.
    NOT_REPRODUCED = 4
    #: ``release-check``: blocked; ``release``: refused.
    BLOCKED = 5
    #: The climb or goal stopped with no terminal, waiting on a person: an open ask, a hold,
    #: a halted runs folder.
    WAITING = 6
    #: ``status --wait``: the timeout passed first, with the climb still running or not yet
    #: seen to start.
    TIMED_OUT = 7
    #: ``doctor``: something a climb needs is missing on this machine.
    NOT_READY = 8


#: What a command does to money and files, the first word of its help.
SPENDS = "spends money"
WRITES = "writes"
READ_ONLY = "read-only"


def add_command(
    group: Commands, name: str, summary: str, *, tag: str, example: str
) -> argparse.ArgumentParser:
    """Add one command: its one-line help starts with ``tag`` (`SPENDS`: it may call a
    model and charge the cap; `WRITES`: it writes files but calls no model; `READ_ONLY`), and
    its own ``--help`` ends with one example."""
    return group.add_parser(
        name,
        help=f"[{tag}] {summary}",
        description=f"{summary[0].upper()}{summary[1:]}. ({tag})",
        epilog=f"example:\n  {example}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def add_json_flag(parser: argparse.ArgumentParser) -> None:
    """``--json``: print one JSON document on standard output instead of the text, in the
    shape `docs/reference/json-output.md` gives. The exit code is the same."""
    parser.add_argument(
        "--json",
        action="store_true",
        help="print one JSON document instead of the text (docs/reference/json-output.md)",
    )


def write_json(document: object) -> None:
    """One JSON document on standard output, keys in the order given, then a newline."""
    sys.stdout.write(json.dumps(document, indent=2) + "\n")


class UsageError(Exception):
    """Arguments the parser accepted that the command cannot run with; reported the way
    argparse reports its own (usage, the message, exit code 2)."""
