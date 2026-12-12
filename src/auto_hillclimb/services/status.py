"""Where a climb is, read from its run directory alone (the ``status`` command). Read only:
nothing is written, no lock is taken, no model is called.

The runs folder is the run directory's parent: its halt flag and its locks are read there.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from auto_hillclimb.core.status import COMMAND, ClimbPhase, ClimbStatus, LastEvent
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import (
    READ_THE_EVALUATION,
    harness_versions,
    operator_arms,
    versioned,
)
from auto_hillclimb.services.standing import halted, lock_holder, spent_usd

__all__ = [
    "POLL_S",
    "START_GRACE_S",
    "Waited",
    "climb_status",
    "render_status",
    "render_status_list",
    "runs_status",
    "wait_for",
]

#: How long ``status --wait`` gives a climb that is not running to start (a process just
#: launched may not hold its lock yet), before it returns the climb as it is.
START_GRACE_S = 10.0
#: How often ``status --wait`` reads the run directory again.
POLL_S = 1.0


def _run_dir(path: Path) -> FileLedger:
    ledger = FileLedger(path)
    if not ledger.exists():
        raise FileNotFoundError(f"{path} is not a run directory: it has no climb.json")
    return ledger


def _epoch(events: Sequence[Mapping[str, object]]) -> int:
    found = 0
    for event in events:
        given = event.get("epoch")
        if isinstance(given, int):
            found = given
    return found


def _resume(run_dir: Path, proposer: str) -> str:
    """The command that resumes the climb: the one it was started with. An epoch handed to
    the operator writes asks under ``run`` too, so only an ask of another kind, or a
    message, says the climb is steered interactively."""
    if proposer == "owner":
        return "try"
    if (run_dir / "messages.jsonl").exists():
        return "interactive"
    asks = OwnerRecord(run_dir).asks()
    return "interactive" if any(a.kind != "propose" for a in asks) else "run"


def climb_status(run_dir: Path) -> ClimbStatus:
    """One climb's status. Refused when ``run_dir`` has no ``climb.json``."""
    ledger = _run_dir(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    events = ledger.events()
    pending = tuple(OwnerRecord(run_dir).pending())
    pid = lock_holder(run_dir.parent, climb.id)
    flag = halted(run_dir.parent)
    terminal = state.terminal
    phase: ClimbPhase
    if terminal is not None:
        phase = "ended"
        nxt = "nothing: the climb ended"
        if pending:
            nxt = f"{COMMAND} decide {run_dir} ASK=approve | ASK=refuse:REASON ..."
    elif pid is not None:
        phase = "running"
        nxt = f"{COMMAND} status {run_dir} --wait"
    elif pending and all(a.kind == "propose" for a in pending):
        phase = "waiting"
        nxt = (
            f"the operator edits {run_dir}/operator/{pending[0].batch}/workcopy/arms, then "
            f"{COMMAND} propose {run_dir}, then {COMMAND} {_resume(run_dir, climb.proposer)} "
            f"{run_dir}"
        )
    elif pending:
        phase = "waiting"
        nxt = (
            f"{COMMAND} decide {run_dir} ASK=approve | ASK=refuse:REASON ..., then "
            f"{COMMAND} {_resume(run_dir, climb.proposer)} "
            + ("<climb.yaml> --arm ..." if climb.proposer == "owner" else str(run_dir))
        )
    else:
        phase = "paused"
        command = _resume(run_dir, climb.proposer)
        nxt = (
            f"run it again to resume: {COMMAND} try <climb.yaml> --arm ..."
            if command == "try"
            else f"{COMMAND} {command} {run_dir}"
        )
    if flag is not None and phase in ("waiting", "paused"):
        nxt = (
            f"a person clears the halt first: {COMMAND} halt --runs-dir {run_dir.parent} "
            f"--clear; then {nxt}"
        )
    last = events[-1] if events else None
    return ClimbStatus(
        climb_id=climb.id,
        run_dir=str(run_dir),
        target=climb.target,
        benchmark=climb.benchmark,
        phase=phase,
        terminal=terminal.kind if terminal else None,
        reason=terminal.reason if terminal else "",
        winner_id=terminal.winner_id if terminal else None,
        winner_version=harness_versions(state).get(terminal.winner_id)
        if terminal and terminal.winner_id
        else None,
        epoch=_epoch(events),
        max_epochs=climb.budget.max_epochs,
        spent_usd=round(spent_usd(ledger), 6),
        cap_usd=climb.budget.cap_usd,
        asks=pending,
        operator_arms=tuple(operator_arms(ledger.rows())),
        last_event=(
            LastEvent(event=str(last.get("event", "")), at=str(last.get("at", "")))
            if last
            else None
        ),
        pid=pid,
        halted=flag.reason if flag else None,
        next=nxt,
    )


def runs_status(runs_root: Path) -> list[ClimbStatus]:
    """One status per run directory under ``runs_root``, by climb id. A folder with no
    ``climb.json`` (a goal's, the locks) is skipped. Refused when ``runs_root`` is not a
    folder."""
    if not runs_root.is_dir():
        raise FileNotFoundError(f"{runs_root} is not a runs folder: no such directory")
    return [
        climb_status(folder)
        for folder in sorted(p for p in runs_root.iterdir() if p.is_dir())
        if FileLedger(folder).exists()
    ]


@dataclass(frozen=True)
class Waited:
    status: ClimbStatus
    #: The timeout passed first: the climb still running, or not yet seen to start.
    timed_out: bool


def wait_for(
    run_dir: Path,
    timeout_s: float | None,
    *,
    poll_s: float = POLL_S,
    grace_s: float = START_GRACE_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Waited:
    """Read ``run_dir`` every ``poll_s`` seconds until the climb has ended, waits on a person,
    or stopped running; or until ``timeout_s`` (None: no limit). A climb not running when
    the wait begins is given ``grace_s`` to start; a run directory not made yet too."""
    start = clock()
    seen_running = False
    while True:
        elapsed = clock() - start
        try:
            status: ClimbStatus | None = climb_status(run_dir)
        except FileNotFoundError:
            if elapsed >= grace_s:
                raise
            status = None
        if status is not None:
            if status.phase in ("ended", "waiting"):
                return Waited(status, timed_out=False)
            if status.phase == "running":
                seen_running = True
            elif seen_running or elapsed >= grace_s:
                return Waited(status, timed_out=False)
        if timeout_s is not None and elapsed >= timeout_s:
            if status is None:
                return Waited(climb_status(run_dir), timed_out=True)
            return Waited(status, timed_out=True)
        sleep(poll_s)


def _phase(status: ClimbStatus) -> str:
    if status.phase == "ended":
        return f"ended: {status.terminal}"
    if status.phase == "running":
        return f"running (process {status.pid})"
    return status.phase


def render_status(status: ClimbStatus) -> str:
    """One climb's status as text, from a fixed template."""
    terminal = f" ({status.reason})" if status.reason else ""
    lines = [
        f"climb      {status.climb_id}",
        f"phase      {_phase(status)}{terminal}",
        "winner     "
        + (
            "none"
            if status.winner_id is None
            else versioned(status.winner_id, {status.winner_id: status.winner_version})
            if status.winner_version
            else status.winner_id
        ),
        f"epoch      {status.epoch} of {status.max_epochs}",
        f"spend      ${status.spent_usd:.4f} of ${status.cap_usd:.2f}",
        f"asks       {len(status.asks) or 'none'}",
        *(f"  {a.id}  [{a.kind}]  {a.summary}" for a in status.asks),
        *(
            [f"origin     operator: {', '.join(status.operator_arms)} ({READ_THE_EVALUATION})"]
            if status.operator_arms
            else []
        ),
        "last event "
        + (f"{status.last_event.event} at {status.last_event.at}" if status.last_event else "none"),
        *([f"halted     {status.halted}"] if status.halted else []),
        f"next       {status.next}",
    ]
    return "\n".join(lines) + "\n"


def render_status_list(runs_root: Path, statuses: Sequence[ClimbStatus]) -> str:
    """One line per climb under a runs folder."""
    if not statuses:
        return f"no climbs under {runs_root}\n"
    rows = [("climb", "phase", "epoch", "spend", "asks", "last event")]
    rows += [
        (
            s.climb_id,
            _phase(s),
            f"{s.epoch}/{s.max_epochs}",
            f"${s.spent_usd:.4f}/${s.cap_usd:.2f}",
            str(len(s.asks)),
            s.last_event.event if s.last_event else "",
        )
        for s in statuses
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in rows]
    flag = halted(runs_root)
    if flag is not None:
        lines.append(f"halted: {flag.reason}")
    return "\n".join(lines) + "\n"
