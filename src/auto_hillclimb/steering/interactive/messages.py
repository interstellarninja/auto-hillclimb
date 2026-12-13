"""Messages to a running climb (``tell``) and the owner's own arm (``arm``): recorded when
sent, admitted at an epoch boundary fixed when they are admitted."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from auto_hillclimb.core.decisions import (
    PERSON,
    Admission,
    Message,
    MessagePolicy,
    parse_message,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import (
    Climb,
    Manifest,
)
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, copy_tree, iso
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive.record import _event

__all__ = [
    "admit",
    "give_arm",
    "tell",
]


def _proposed_epoch(ledger: FileLedger) -> int:
    if not ledger.exists():
        return 0
    return max((p.epoch for p in ledger.load_state().proposals), default=0)


def _last_epoch(record: OwnerRecord) -> int | None:
    applied = {a.message_id for a in record.admissions() if a.status == "applied"}
    epochs = [
        int(m.value) for m in record.messages() if m.id in applied and m.directive == "last_epoch"
    ]
    return min(epochs) if epochs else None


def admit(record: OwnerRecord, climb: Climb, now: datetime) -> list[Admission]:
    """Give every queued message the epoch it takes effect at, once. A note or an owner's
    arm joins the next epoch that has no proposal recorded; an ending epoch is checked
    again; a message to a climb that has ended, or with no epoch left, is rejected."""
    ledger = FileLedger(record.root)
    ended = ledger.exists() and ledger.load_state().terminal is not None
    proposed = _proposed_epoch(ledger)
    last = _last_epoch(record)
    # ``last`` may be 0 (the climb ends after the baseline), which is not "none".
    end = climb.budget.max_epochs if last is None else min(climb.budget.max_epochs, last)
    made: list[Admission] = []
    for message in record.waiting():
        epoch, reason = 0, ""
        if ended:
            reason = "the climb had ended"
        elif message.directive == "last_epoch":
            epoch = int(message.value)
            if epoch < proposed:
                reason = f"epoch {proposed} has already begun; the climb ends at or after it"
            else:
                end = min(end, epoch)
        elif message.directive in ("note", "arm"):
            epoch = proposed + 1
            if epoch > end:
                reason = (
                    f"no epoch is left to join (the climb ends after epoch {end}); "
                    "use try, or a child climb"
                )
        admission = Admission(
            message_id=message.id,
            epoch=0 if reason else epoch,
            status="rejected" if reason else "applied",
            reason=reason,
            at=iso(now),
        )
        record.admit(admission)
        _event(
            record.root,
            "admitted",
            {"message": message.id, "epoch": admission.epoch, "status": admission.status},
        )
        made.append(admission)
    return made


def _by_epoch(record: OwnerRecord, directive: str) -> dict[int, list[Message]]:
    applied = {a.message_id: a.epoch for a in record.admissions() if a.status == "applied"}
    found: dict[int, list[Message]] = {}
    for message in record.messages():
        if message.id in applied and message.directive == directive:
            found.setdefault(applied[message.id], []).append(message)
    return found


def _record_message(
    record: OwnerRecord, text: str, policy: MessagePolicy, now: datetime, **fields: str | None
) -> Message:
    message = record.tell(
        Message.model_validate(
            {
                "id": record.next_message_id(),
                "at": iso(now),
                "policy": policy,
                "text": text,
                **fields,
            }
        )
    )
    _event(
        record.root,
        "told",
        {"message": message.id, "policy": message.policy, "status": message.status},
    )
    return message


def tell(
    run_dir: Path,
    text: str,
    policy: MessagePolicy,
    *,
    now: datetime,
    by: str = PERSON,
    request_id: str | None = None,
) -> Message:
    """Record a message to a climb: queued, or rejected with the reason. Rejected: anything
    that names what the climb froze, an unknown directive, a climb that has ended, and an
    ending epoch the climb has passed or that would add epochs. With a ``request_id`` an
    earlier call already recorded, that message, and nothing written."""
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise ClimbRefused(f"{run_dir} holds no climb")
    record = OwnerRecord(run_dir)
    if request_id is not None:
        earlier, _ = record.by_request(request_id)
        if earlier:
            return earlier[0]
    directive, value = parse_message(text, policy)
    reason = "" if directive is not None else value
    state = ledger.load_state()
    if state.terminal is not None:
        reason = f"the climb has ended ({state.terminal.kind})"
    elif directive == "last_epoch":
        declared = ledger.load_climb().budget.max_epochs
        proposed = _proposed_epoch(ledger)
        if int(value) > declared:
            reason = f"the climb declares {declared} round(s); a message can only end it sooner"
        elif int(value) < proposed:
            reason = f"epoch {proposed} has already begun; the climb ends at or after it"
    if reason:
        return _record_message(
            record,
            text,
            policy,
            now,
            status="rejected",
            reason=reason,
            by=by,
            request_id=request_id,
        )
    return _record_message(
        record,
        text,
        policy,
        now,
        status="queued",
        directive=directive,
        value=value,
        by=by,
        request_id=request_id,
    )


def give_arm(
    run_dir: Path,
    source: Path,
    *,
    changes: str,
    provenance: str,
    now: datetime,
    declared: bool = True,
    by: str = PERSON,
    request_id: str | None = None,
) -> Message:
    """Queue the owner's own arm: the files under ``source``, as paths under the surface
    root, copied now. It joins the next epoch with no proposal recorded, and is checked,
    built, run and selected like any other arm."""
    if not source.is_dir() or not any(source.iterdir()):
        raise DecisionRefused(f"{source} is not a folder with the arm's files")
    record = OwnerRecord(run_dir)
    if request_id is not None:
        earlier, _ = record.by_request(request_id)
        if earlier:
            return earlier[0]
    if declared:
        ledger = FileLedger(run_dir)
        if not ledger.exists():
            raise ClimbRefused(f"{run_dir} holds no climb")
        terminal = ledger.load_state().terminal
        if terminal is not None:
            return _record_message(
                record,
                f"arm {source.name}",
                "enqueue",
                now,
                status="rejected",
                reason=f"the climb has ended ({terminal.kind})",
                by=by,
                request_id=request_id,
            )
    message_id = record.next_message_id()
    folder = record.owner_arm_dir(message_id)
    if folder.exists():
        shutil.rmtree(folder)
    copy_tree(source, folder / "tree")
    manifest = Manifest(changes=changes, provenance=provenance)
    (folder / "manifest.json").write_text(manifest.model_dump_json(), "utf-8")
    return _record_message(
        record,
        f"arm {source.name}",
        "enqueue",
        now,
        status="queued",
        directive="arm",
        value=folder.relative_to(run_dir).as_posix(),
        by=by,
        request_id=request_id,
    )
