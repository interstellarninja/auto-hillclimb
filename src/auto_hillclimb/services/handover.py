"""An epoch handed to the operator: the ask it waits on, and the hand-in that answers it.

    ProposalWaiting (the engine paused)  ─▶  ask_operator: one ``propose`` ask, in asks.jsonl
    operator edits <run>/operator/epoch-<n>/workcopy/arms/<slot>/
    hand_in (the ``propose`` command)    ─▶  handed-in.json, and the ask answered ``approve``
    the next run lays the slots into the epoch's working copy and checks them

Nothing here calls a model or charges the cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from auto_hillclimb.core.decisions import PERSON, Ask
from auto_hillclimb.core.errors import ProposalWaiting
from auto_hillclimb.core.handover import (
    HANDED_IN_FILE,
    OPERATOR_SUBJECT,
    WORKCOPY_DIR,
    HandIn,
    propose_ask_id,
    propose_hash,
    propose_summary,
)
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, iso
from auto_hillclimb.services.ledger import FileLedger, atomic_write

__all__ = ["HandedIn", "ask_operator", "hand_in", "slot_manifests"]


def ask_operator(run_dir: Path, waiting: ProposalWaiting, now: datetime) -> Ask:
    """The ask the epoch waits on, recorded once: a repeat pause asks nothing new. It never
    expires: the epoch waits until the operator hands it in."""
    ledger = FileLedger(run_dir)
    climb = ledger.load_climb()
    shown = propose_hash(climb.id, waiting.epoch)
    ask = Ask(
        id=propose_ask_id(climb, waiting.epoch),
        batch=climb.epoch_label(waiting.epoch),
        kind="propose",
        subject=OPERATOR_SUBJECT,
        shown_hash=shown,
        summary=propose_summary(climb, waiting.epoch),
        asked_at=iso(now),
        person_only=True,
    )
    record = OwnerRecord(run_dir)
    if record.ask(ask):
        ledger.event("asked", {"batch": ask.batch, "asks": 1})
    return next(a for a in record.asks() if a.id == ask.id)


def slot_manifests(folder: Path) -> dict[str, bool]:
    """Each slot of a handed-over epoch, and whether it holds a ``manifest.json``."""
    arms = folder / WORKCOPY_DIR / "arms"
    if not arms.is_dir():
        return {}
    return {
        slot.name: (slot / "manifest.json").is_file()
        for slot in sorted(arms.iterdir())
        if slot.is_dir() or slot.is_symlink()
    }


@dataclass(frozen=True)
class HandedIn:
    ask: Ask
    hand_in: HandIn
    #: False when an earlier call already handed the epoch in: nothing was written.
    new: bool


def hand_in(run_dir: Path, *, now: datetime, request_id: str | None = None) -> HandedIn:
    """Hand in the slots of the epoch that waits on the operator: write ``handed-in.json``
    and answer the epoch's ``propose`` ask. Refused when no epoch waits on the operator;
    a repeat writes nothing."""
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise FileNotFoundError(f"{run_dir} is not a run directory: it has no climb.json")
    record = OwnerRecord(run_dir)
    asks = [a for a in record.asks() if a.kind == "propose"]
    if not asks:
        raise DecisionRefused(f"nothing to hand in: no epoch of {run_dir} waits on the operator")
    pending = [a for a in asks if record.decision(a.id) is None]
    ask = pending[0] if pending else asks[-1]
    # ``epoch-<n>``, or ``round-<n>`` in a climb declared before the rename.
    epoch = int(ask.batch.rpartition("-")[2])
    folder = ledger.handover_dir(epoch)
    path = folder / HANDED_IN_FILE
    if path.is_file():
        return HandedIn(ask, HandIn.model_validate_json(path.read_text("utf-8")), new=False)
    if not (folder / WORKCOPY_DIR).is_dir():
        raise DecisionRefused(f"epoch {epoch} has no working copy at {folder / WORKCOPY_DIR}")
    made = HandIn(
        epoch=epoch,
        at=iso(now),
        slots=tuple(slot for slot, has in slot_manifests(folder).items() if has),
        by=PERSON,
        request_id=request_id,
    )
    record.decide(
        ask,
        "approve",
        current_hash=ask.shown_hash,
        reason="handed in",
        now=now,
        by=PERSON,
        request_id=request_id,
    )
    atomic_write(path, made.model_dump_json(indent=1, exclude_none=True))
    ledger.event("handed_in", {"epoch": epoch, "slots": ", ".join(made.slots)})
    return HandedIn(ask, made, new=True)
