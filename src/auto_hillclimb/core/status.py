"""Where a climb is, as an operator reads it: one record per run directory, made from the
run directory's files alone (`services/status.py`, the ``status`` command).

    running  a live process holds the climb's lock
    waiting  no terminal, no live process, and asks a person must answer
    paused   no terminal, no live process, nothing to answer: running it again resumes it
    ended    the climb has its terminal
"""

from __future__ import annotations

from typing import Final, Literal

from auto_hillclimb.core.decisions import Ask
from auto_hillclimb.core.types import Frozen, TerminalKind

__all__ = ["COMMAND", "ClimbPhase", "ClimbStatus", "LastEvent"]

#: How every command the loop prints for a person or an agent to run starts (a ``next`` line,
#: a doctor fix, an ask's answer line): from a clone the command is not on PATH, so through uv.
COMMAND: Final = "uv run auto-hillclimb"

#: Where a climb is: the first of these that holds, in this order of the module docstring
#: (`ended` first).
ClimbPhase = Literal["running", "waiting", "paused", "ended"]


class LastEvent(Frozen):
    """The last line of ``events.jsonl``: the state the machine last entered."""

    event: str
    at: str


class ClimbStatus(Frozen):
    """One climb's status: what ``status`` prints, and its ``--json`` document."""

    climb_id: str
    run_dir: str
    target: str
    benchmark: str
    phase: ClimbPhase
    #: The terminal's kind, reason and winner, when the climb has one.
    terminal: TerminalKind | None = None
    reason: str = ""
    winner_id: str | None = None
    #: The winner's harness version (``v<n>``: the base is ``v0``, each promoted arm the next).
    winner_version: str | None = None
    #: The last epoch an event named (0: still in the baseline or not started), of the
    #: epochs declared.
    epoch: int = 0
    max_epochs: int
    #: What the climb was charged so far (cells, proposer, classifier, calls lost in flight)
    #: and its cap.
    spent_usd: float
    cap_usd: float
    #: The asks no one has answered yet (a release ask may stay open after the terminal).
    asks: tuple[Ask, ...] = ()
    #: The arms the operator wrote (``origin: operator``): the proposer could read the
    #: evaluation.
    operator_arms: tuple[str, ...] = ()
    last_event: LastEvent | None = None
    #: The process holding the climb's lock, while it runs.
    pid: int | None = None
    #: The halt flag's reason when the runs folder is halted.
    halted: str | None = None
    #: The command that moves the climb on, or what is left to do.
    next: str
