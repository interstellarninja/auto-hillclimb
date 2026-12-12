"""The interactive steering's shared bits over the owner's record: the clock, which arms are the
owner's, the events a decision writes, and the asks as a person reads them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from auto_hillclimb.core.decisions import (
    OWNER_SLOT_PREFIX,
    Ask,
)
from auto_hillclimb.core.status import COMMAND
from auto_hillclimb.services.ledger import FileLedger

__all__ = [
    "TRY_PROPOSER",
    "render_asks",
]


#: The proposer name a ``try`` climb declares: no model proposes, only the owner's arm runs.
TRY_PROPOSER = "owner"


def _now() -> datetime:
    return datetime.now(UTC)


def _is_owner_arm(arm_id: str) -> bool:
    _, _, slot = arm_id.partition("-")
    return slot.startswith(OWNER_SLOT_PREFIX) and slot[len(OWNER_SLOT_PREFIX) :].isdigit()


def _event(run_dir: Path, name: str, detail: Mapping[str, str | int | None]) -> None:
    if FileLedger(run_dir).exists():
        if name == "asked":
            FileLedger(run_dir).event("asked", dict(detail))
        elif name == "decided":
            FileLedger(run_dir).event("decided", dict(detail))
        elif name == "told":
            FileLedger(run_dir).event("told", dict(detail))
        elif name == "admitted":
            FileLedger(run_dir).event("admitted", dict(detail))
        else:
            FileLedger(run_dir).event("release_patch", dict(detail))


def render_asks(run_dir: Path, asks: Sequence[Ask]) -> str:
    """The pending batch, from a fixed template."""
    if not asks:
        return "nothing to decide\n"
    lines = [f"{len(asks)} ask(s) to decide, batch {asks[0].batch}:"]
    for ask in asks:
        lines.append(f"  {ask.id}  [{ask.kind}]")
        lines.append(f"    {ask.summary}")
        if ask.expires_at:
            lines.append(f"    expires {ask.expires_at}")
    if any(ask.kind == "propose" for ask in asks):
        lines.append(f"hand in: {COMMAND} propose {run_dir}, then run the climb again to resume")
    if any(ask.kind != "propose" for ask in asks):
        lines.append(f"answer: {COMMAND} decide {run_dir} ASK=approve | ASK=refuse:REASON ...")
    return "\n".join(lines) + "\n"
