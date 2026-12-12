"""The ``propose`` command: the operator hands in the epoch a `Handover` proposer gave it.

propose <run_dir> [--request-id ID]   hand in the slots under
                                      <run_dir>/operator/epoch-<n>/workcopy/arms; resume with
                                      run (or interactive) <run_dir>
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from auto_hillclimb.api.command import WRITES, Commands, ExitCode, add_command
from auto_hillclimb.services.handover import hand_in, slot_manifests
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.status import climb_status

__all__ = ["add_commands"]


def add_commands(commands: Commands) -> None:
    hand = add_command(
        commands,
        "propose",
        "hand in the arms the operator wrote for the epoch that waits on them",
        tag=WRITES,
        example="auto-hillclimb propose /tmp/runs/operator-climb",
    )
    hand.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    hand.add_argument(
        "--request-id",
        dest="request_id",
        default=None,
        metavar="ID",
        help="an idempotency id: a repeat writes nothing and says so",
    )
    hand.set_defaults(handler=_propose)


def _propose(args: argparse.Namespace) -> int:
    run_dir: Path = args.run_dir
    made = hand_in(run_dir, now=datetime.now(UTC), request_id=args.request_id)
    folder = FileLedger(run_dir).handover_dir(made.hand_in.epoch)
    lines = [
        f"epoch {made.hand_in.epoch}: "
        + ("handed in" if made.new else "already handed in; nothing changed")
        + f" ({made.ask.id})"
    ]
    for slot, has in slot_manifests(folder).items():
        lines.append(
            f"  {slot}  "
            + (
                "manifest.json written"
                if has
                else "no manifest.json: a slot with changed files and no manifest is refused"
            )
        )
    lines.append(
        "every arm is checked as a proposer's is and marked origin operator; it is released "
        "only after a held-out confirmation"
    )
    lines.append(f"next: {climb_status(run_dir).next}")
    sys.stdout.write("\n".join(lines) + "\n")
    return ExitCode.OK
