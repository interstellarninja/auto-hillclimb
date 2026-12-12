"""An epoch handed to the operator (`Handover`): the folder it is kept in, the record of the
hand-in, and the ask that waits for it.

    <run>/operator/epoch-<n>/workcopy/          the working copy a sandboxed proposer would get
    <run>/operator/epoch-<n>/handed-in.json     `HandIn`, written once by ``propose``

(``round-<n>`` in a climb declared before the rename: `Climb.epoch_label`.)

The operator edits ``workcopy/arms/<slot>/tree`` and writes ``workcopy/arms/<slot>/manifest.json``
as a proposer would; the engine diffs and checks the slots as it checks any proposal.
"""

from __future__ import annotations

import hashlib
import json

from pydantic import Field

from auto_hillclimb.core.climb import Climb, Frozen
from auto_hillclimb.core.decisions import PERSON, ask_id
from auto_hillclimb.core.legacy import ReadsOldNames

__all__ = [
    "HANDED_IN_FILE",
    "OPERATOR_SUBJECT",
    "WORKCOPY_DIR",
    "HandIn",
    "propose_ask_id",
    "propose_hash",
    "propose_summary",
]

#: The working copy's folder in the epoch's folder.
WORKCOPY_DIR = "workcopy"
#: The hand-in record in the epoch's folder; its presence is what the proposer reads.
HANDED_IN_FILE = "handed-in.json"
#: The subject of the ask a handed-over epoch waits on.
OPERATOR_SUBJECT = "operator"


class HandIn(Frozen, ReadsOldNames):
    """The operator handed an epoch's arms in."""

    epoch: int = Field(ge=1)
    at: str
    #: The slots that held a manifest when they were handed in.
    slots: tuple[str, ...] = ()
    by: str = PERSON
    #: The operator's idempotency id (``--request-id``), when given.
    request_id: str | None = None


def propose_hash(climb_id: str, epoch: int) -> str:
    """What the ask shows: the climb and the epoch handed over."""
    body = json.dumps(["propose", climb_id, epoch])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def propose_ask_id(climb: Climb, epoch: int) -> str:
    return ask_id(climb.epoch_label(epoch), OPERATOR_SUBJECT, propose_hash(climb.id, epoch))


def propose_summary(climb: Climb, epoch: int) -> str:
    slots = climb.arms_per_epoch
    folder = f"operator/{climb.epoch_label(epoch)}/{WORKCOPY_DIR}"
    return (
        f"epoch {epoch} waits on the operator: edit up to {slots} slot(s) under "
        f"{folder}/arms/<slot>/tree and write each one's manifest.json, as a proposer would; "
        "the evidence a proposer reads is beside them. Then hand them in with propose and "
        "resume the climb. Every arm is marked origin operator and is released only after a "
        "held-out confirmation"
    )
