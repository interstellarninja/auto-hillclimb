"""Interactive steering: a person drives the climb, with an agent at the command line.

    drive ─▶ machine.run ─┬─ terminal ─────────────────────────▶ release ask (I-5)
       ▲                  └─ pause (one hook, asked before each cell and proposer call)
       │                       ├─ review: epoch n's arms built, not run ─▶ one batch (I-3)
       │                       ├─ interrupt: a message said stop; cells in flight finished
       │                       └─ boundary: enqueued messages wait ─▶ admit, walk again
       └──────── decide / tell / arm, then drive again: the walk is a replay

Who answers where: the proposer and the person propose (the owner's own arm joins an epoch
through the same checks, I-2; ``try`` runs one with no proposer, I-1); the topology's rule
selects and the person reads it; the person decides what is released (I-5). A redirect of the
surface or scenario is a new climb from the incumbent's files (I-4): the frozen surface of a
running climb never changes.

Everything the person decides is a record (`services.decisions`): an answer is never asked
for again, a message takes effect at an epoch fixed when it is admitted, and a cell already
started is never altered. Nothing below this module knows who steers: the machine is given one
generic pause hook, a proposer wrapper and a sandbox wrapper.

The steering is split by job: `record` (shared helpers over the owner's record), `seat` (the
owner's arm and ``try``), `review`, `messages`, `drive`, `release` (release and redirect) and
`simulate`. Everything public is re-exported here.
"""

from __future__ import annotations

from auto_hillclimb.steering.interactive.drive import (
    DriveResult,
    drive,
)
from auto_hillclimb.steering.interactive.messages import (
    admit,
    give_arm,
    tell,
)
from auto_hillclimb.steering.interactive.record import (
    TRY_PROPOSER,
    render_asks,
)
from auto_hillclimb.steering.interactive.release import (
    ReleaseOutcome,
    ask_release,
    redirect,
    release,
    release_basis,
)
from auto_hillclimb.steering.interactive.review import (
    OwnerGate,
    check_decide,
    decide,
    owner_refusals,
    write_review_batch,
)
from auto_hillclimb.steering.interactive.seat import (
    NoProposer,
    OwnerProposer,
    OwnerSandbox,
    try_answer,
    try_climb,
)
from auto_hillclimb.steering.interactive.simulate import (
    SimulationResult,
    owner_log,
    owner_view,
    simulate,
)

__all__ = [
    "TRY_PROPOSER",
    "DriveResult",
    "NoProposer",
    "OwnerGate",
    "OwnerProposer",
    "OwnerSandbox",
    "ReleaseOutcome",
    "SimulationResult",
    "admit",
    "ask_release",
    "check_decide",
    "decide",
    "drive",
    "give_arm",
    "owner_log",
    "owner_refusals",
    "owner_view",
    "redirect",
    "release",
    "release_basis",
    "render_asks",
    "simulate",
    "tell",
    "try_answer",
    "try_climb",
    "write_review_batch",
]
