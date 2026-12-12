"""Standing guards over every climb under one runs root, for climbs a trigger starts (a cron
line, a CI schedule, a queue). The loop has no scheduler; whatever starts ``run`` meets these
first.

    <runs_root>/HALT              a person stopped every future climb here; only a person
                                  clears it (`halt`)
    <runs_root>/spend-window.json the most the climbs declared within a window of days may be
                                  capped at together (`window`)
    <runs_root>/locks/<key>.lock  one climb at a time per target and surface

The halt and the window are checked before a new climb is declared, so a refusal writes
nothing. The halt is also checked before a paused climb resumes: a halted folder starts
nothing until a person clears it. A resumed climb was already counted in the window when it
was declared. The lock is held for the
whole run, new or resumed, and given back when the run ends; a lock whose process is gone is
taken over.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import Field

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import Climb, Frozen
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger

__all__ = [
    "HALT_FILE",
    "WINDOW_FILE",
    "Halt",
    "SpendWindow",
    "check_new_climb",
    "check_start",
    "clear_halt",
    "climb_lock",
    "halt",
    "halted",
    "lock_holder",
    "set_window",
    "spent_usd",
    "window_spend",
]

HALT_FILE = "HALT"
WINDOW_FILE = "spend-window.json"


class Halt(Frozen):
    reason: str = Field(min_length=1)
    at: str


class SpendWindow(Frozen):
    #: The most the climbs declared in the last ``days`` may be capped at together.
    usd: float = Field(gt=0.0)
    days: float = Field(gt=0.0)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)


def halt(root: Path, reason: str, at: str | None = None) -> Halt:
    flag = Halt(reason=reason, at=at or datetime.now(UTC).isoformat())
    _write(root / HALT_FILE, flag.model_dump_json(indent=1))
    return flag


def halted(root: Path) -> Halt | None:
    """The halt flag set on ``root``, or None."""
    path = root / HALT_FILE
    if not path.exists():
        return None
    return Halt.model_validate_json(path.read_text("utf-8"))


def clear_halt(root: Path) -> bool:
    path = root / HALT_FILE
    if not path.exists():
        return False
    path.unlink()
    return True


def set_window(root: Path, window: SpendWindow) -> SpendWindow:
    _write(root / WINDOW_FILE, window.model_dump_json(indent=1))
    return window


def _declared_at(ledger: FileLedger) -> datetime | None:
    for event in ledger.events():
        if event.get("event") == "declare" and isinstance(event.get("at"), str):
            return datetime.fromisoformat(str(event["at"]))
    return None


def spent_usd(ledger: FileLedger) -> float:
    """What a climb was charged so far: its cells, proposer and classifier calls, a simulated
    owner's metered turns, and the calls lost in flight."""
    state = ledger.load_state()
    return (
        sum(c.cost_usd for c in ledger.case_results())
        + sum(p.cost_usd for p in state.proposals)
        + sum(c.cost_usd for c in state.classifications)
        + sum(c.cost_usd for c in OwnerRecord(ledger.root).owner_calls())
        + sum(e.amount for e in ledger.reservations() if e.event == "lost")
    )


def window_spend(root: Path, days: float, now: datetime | None = None) -> float:
    """What the climbs under ``root`` declared in the last ``days`` days are held to: a
    finished climb its spend, a running one its cap (it may still spend up to it)."""
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    total = 0.0
    for folder in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        ledger = FileLedger(folder)
        if not ledger.exists():
            continue
        declared = _declared_at(ledger)
        if declared is None or declared < since:
            continue
        finished = ledger.load_state().terminal is not None
        total += spent_usd(ledger) if finished else ledger.load_climb().budget.cap_usd
    return round(total, 6)


def check_new_climb(root: Path, climb: Climb, now: datetime | None = None) -> None:
    """Refuse to declare ``climb`` under ``root`` while a halt flag is set, or when its cap
    would take the climbs of the spend window past it."""
    held = halted(root)
    if held is not None:
        raise ClimbRefused(
            f"{root} is halted since {held.at}: {held.reason}; a person clears it with "
            "`auto-hillclimb halt --clear`"
        )
    path = root / WINDOW_FILE
    if not path.exists():
        return
    window = SpendWindow.model_validate_json(path.read_text("utf-8"))
    held_to = window_spend(root, window.days, now)
    if held_to + climb.budget.cap_usd > window.usd + 1e-9:
        raise ClimbRefused(
            f"the spend window of {root} allows {window.usd:.2f} USD in {window.days:g} days; "
            f"the climbs declared in it are held to {held_to:.4f} and this one's cap is "
            f"{climb.budget.cap_usd:.2f}"
        )


def check_start(root: Path, climb: Climb, now: datetime | None = None) -> None:
    """Before a climb runs under ``root``: a new one meets the halt and the spend window
    (`check_new_climb`); a paused one, the halt. An ended one runs nothing and meets
    neither."""
    ledger = FileLedger(root / climb.id)
    if not ledger.exists():
        check_new_climb(root, climb, now)
        return
    if ledger.load_state().terminal is not None:
        return
    held = halted(root)
    if held is not None:
        raise ClimbRefused(
            f"{root} is halted since {held.at}: {held.reason}; the paused climb {climb.id} "
            f"resumes only once a person clears it with `auto-hillclimb halt --runs-dir "
            f"{root} --clear`"
        )


def _lock_key(climb: Climb) -> str:
    body = json.dumps([climb.target, str(Path(climb.surface.root).resolve())])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder(root: Path, climb_id: str) -> int | None:
    """The live process holding ``climb_id``'s lock under ``root``, or None."""
    for path in sorted((root / "locks").glob("*.lock")):
        try:
            held = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(held, dict):
            continue
        pid = held.get("pid")
        if held.get("climb") == climb_id and isinstance(pid, int) and _alive(pid):
            return pid
    return None


@contextmanager
def climb_lock(root: Path, climb: Climb) -> Iterator[Path]:
    """Hold the one lock of ``climb``'s target and surface under ``root`` for a run. A lock
    another live climb holds is refused; the same climb resuming, or a dead holder, is not."""
    path = root / "locks" / f"{_lock_key(climb)}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"climb": climb.id, "pid": os.getpid()})
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                held = json.loads(path.read_text("utf-8"))
            except (OSError, json.JSONDecodeError):
                held = {}
            pid = held.get("pid")
            if isinstance(pid, int) and _alive(pid) and held.get("climb") != climb.id:
                raise ClimbRefused(
                    f"climb {held.get('climb')} (process {pid}) already runs on target "
                    f"{climb.target} and this surface; one climb at a time"
                ) from None
            if isinstance(pid, int) and _alive(pid) and pid != os.getpid():
                raise ClimbRefused(
                    f"climb {climb.id} already runs in process {pid}; one run at a time"
                ) from None
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
        break
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)
