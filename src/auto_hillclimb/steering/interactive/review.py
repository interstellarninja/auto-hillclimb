"""Reviews: an epoch's arms shown to the owner as one batch before any is run, the gate that
pauses for it, and the owner's answers (I-3)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from auto_hillclimb.core.decisions import (
    PERSON,
    Ask,
    Decision,
    ask_id,
    epoch_of,
    release_hash,
    review_hash,
    review_summary,
)
from auto_hillclimb.core.status import COMMAND
from auto_hillclimb.core.types import (
    PROPOSER_KEY,
    Arm,
    CellKey,
)
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, iso
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive.record import _event, _is_owner_arm
from auto_hillclimb.steering.interactive.release import release_basis

__all__ = [
    "OwnerGate",
    "check_decide",
    "decide",
    "owner_refusals",
    "write_review_batch",
]


def _awaiting(ledger: FileLedger, epoch: int) -> list[Arm]:
    """The proposer's arms of ``epoch`` that have no row yet: built and not run, or not
    reached. The owner's own arms are never reviewed."""
    if not ledger.exists():
        return []
    proposal = next((p for p in ledger.load_state().proposals if p.epoch == epoch), None)
    if proposal is None:
        return []
    recorded = {row.arm_id for row in ledger.rows()}
    return [
        ledger.load_arm(arm_id)
        for arm_id in proposal.arm_ids
        if arm_id not in recorded and not _is_owner_arm(arm_id)
    ]


def _batch(ledger: FileLedger, epoch: int) -> str:
    """An epoch's review batch: ``epoch-<n>`` (``round-<n>`` in a climb declared before the
    rename, so an ask asked then keeps its id)."""
    return ledger.load_climb().epoch_label(epoch)


def _review_ask(arm: Arm, epoch: int, batch: str, now: datetime, ttl: timedelta | None) -> Ask:
    shown = review_hash(arm)
    return Ask(
        id=ask_id(batch, arm.id, shown),
        batch=batch,
        kind="review_arms",
        subject=arm.id,
        shown_hash=shown,
        summary=review_summary(arm, epoch),
        asked_at=iso(now),
        expires_at=None if ttl is None else iso(now + ttl),
    )


def _reviewed(record: OwnerRecord, ledger: FileLedger, epoch: int) -> bool:
    """Every arm of ``epoch`` that waits has an approval bound to what it is now."""
    for arm in _awaiting(ledger, epoch):
        shown = review_hash(arm)
        decision = record.decision(ask_id(_batch(ledger, epoch), arm.id, shown))
        if decision is None or decision.answer != "approve" or decision.shown_hash != shown:
            return False
    return True


def write_review_batch(
    record: OwnerRecord, ledger: FileLedger, now: datetime, ttl: timedelta | None
) -> list[Ask]:
    """Ask about every arm of the latest epoch that waits for a review; an ask already there
    is not asked again. Returns the asks added."""
    if not ledger.exists():
        return []
    state = ledger.load_state()
    if state.terminal is not None or not state.proposals:
        return []
    epoch = max(p.epoch for p in state.proposals)
    batch = _batch(ledger, epoch)
    added = [
        ask
        for arm in _awaiting(ledger, epoch)
        if record.ask(ask := _review_ask(arm, epoch, batch, now, ttl))
    ]
    if added:
        _event(record.root, "asked", {"batch": batch, "asks": len(added)})
    return added


def owner_refusals(record: OwnerRecord) -> dict[str, str]:
    """Arm id to reason, for every review answered ``refuse`` or recorded ``expired``."""
    asks = {ask.id: ask for ask in record.asks() if ask.kind == "review_arms"}
    refused: dict[str, str] = {}
    for decision in record.decisions():
        ask = asks.get(decision.ask_id)
        if ask is not None and decision.answer in ("refuse", "expired"):
            refused.setdefault(ask.subject, decision.reason)
    return refused


class OwnerGate:
    """The pause hook. Asked before each cell and each proposer call starts:

    - a queued interrupt pauses before anything new starts (calls in flight finish);
    - a queued message pauses before the next proposer call, so it is admitted at that
      epoch boundary;
    - a cell of epoch n waits until every arm of epoch n the proposer wrote is approved.
    """

    def __init__(
        self,
        record: OwnerRecord,
        ledger: FileLedger,
        watch: Callable[[CellKey], None] | None = None,
    ) -> None:
        self._record = record
        self._ledger = ledger
        self._watch = watch
        self._approved: set[int] = set()
        #: ``interrupt``, ``boundary`` or ``review``: why the hook last paused the climb.
        self.reason = ""

    def __call__(self, key: CellKey) -> str | None:
        if self._watch is not None:
            self._watch(key)
        waiting = self._record.waiting()
        interrupt = next((m for m in waiting if m.policy == "interrupt"), None)
        if interrupt is not None:
            self.reason = "interrupt"
            return f"the owner's message {interrupt.id} interrupts the climb"
        if key[0] == PROPOSER_KEY:
            if waiting:
                self.reason = "boundary"
                return f"{len(waiting)} message(s) wait for the epoch boundary"
            return None
        epoch = epoch_of(key[0])
        if epoch is None or epoch in self._approved:
            return None
        if _reviewed(self._record, self._ledger, epoch):
            self._approved.add(epoch)
            return None
        self.reason = "review"
        return f"epoch {epoch}'s arms wait for the owner's review"


def _current_hash(run_dir: Path, ask: Ask) -> str:
    """What the ask's subject hashes to now."""
    ledger = FileLedger(run_dir)
    if ask.kind == "review_arms":
        return review_hash(ledger.load_arm(ask.subject))
    if ask.kind == "release":
        winner, patch, _ = release_basis(run_dir)
        return release_hash(winner, patch)
    return ask.shown_hash


def _decidable(run_dir: Path, ask: Ask) -> Ask:
    """``ask``, unless ``decide`` does not answer it: an epoch handed to the operator is
    answered by handing its arms in."""
    if ask.kind == "propose":
        raise DecisionRefused(
            f"{ask.id} is answered by handing the epoch's arms in: {COMMAND} propose {run_dir}"
        )
    return ask


def decide(
    run_dir: Path,
    given: str,
    answer: str,
    reason: str = "",
    *,
    now: datetime,
    by: str = PERSON,
    request_id: str | None = None,
) -> Decision | None:
    """Answer an ask by its id or a unique prefix. None when it was already answered."""
    record = OwnerRecord(run_dir)
    ask = _decidable(run_dir, record.find(given))
    if answer not in ("approve", "refuse"):
        raise DecisionRefused(f"an answer is approve or refuse, not {answer!r}")
    made = record.decide(
        ask,
        "approve" if answer == "approve" else "refuse",
        current_hash=_current_hash(run_dir, ask),
        reason=reason,
        now=now,
        by=by,
        request_id=request_id,
    )
    if made is not None:
        _event(run_dir, "decided", {"ask": ask.id, "answer": made.answer, "by": made.by})
    return made


def check_decide(
    run_dir: Path,
    given: str,
    answer: str,
    reason: str = "",
    *,
    now: datetime,
    by: str = PERSON,
) -> bool:
    """What `decide` would do, with nothing written: False when the ask was already
    answered; raises `DecisionRefused` when the answer would be refused."""
    record = OwnerRecord(run_dir)
    ask = _decidable(run_dir, record.find(given))
    if answer not in ("approve", "refuse"):
        raise DecisionRefused(f"an answer is approve or refuse, not {answer!r}")
    return record.check_decision(
        ask,
        "approve" if answer == "approve" else "refuse",
        current_hash=_current_hash(run_dir, ask),
        reason=reason,
        now=now,
        by=by,
    )
