"""Failure routing over a recorded climb (the ``triage`` command), with no inference.

How each failed case of a run directory routes under the deterministic signals of
`core.routing`: before each epoch's proposer call, over what that call would have been shown,
and once over every cell as the climb ended. Read only.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from auto_hillclimb.core.climb import arm_epoch
from auto_hillclimb.core.routing import route_failures
from auto_hillclimb.core.types import FailureRouting, Frozen, RoutedCase
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["EpochRouting", "render_routing", "route_run"]


class EpochRouting(Frozen):
    #: The epoch whose proposer call the routing comes before; None: over every cell, the
    #: held-out set included, as the climb ended.
    epoch: int | None
    cases: tuple[RoutedCase, ...]


def _arm_epoch(arm_id: str) -> int:
    return arm_epoch(arm_id) or 0


def route_run(run_dir: Path, routing: FailureRouting | None = None) -> tuple[EpochRouting, ...]:
    """How the failed cases of a recorded climb route with the deterministic signals: before
    each epoch's proposer call, over what that call would have been shown (the development
    cells of the arms of earlier epochs), and once over every cell. ``routing``: the
    settings, when the climb declared none (default: `FailureRouting`'s defaults)."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    settings = climb.failure_routing or routing or FailureRouting()
    # A carry-over cell runs an arm on another model: not one of the race's runs.
    cells = [c for c in ledger.case_results() if "@" not in c.arm_id]
    epochs = sorted(
        {p.epoch for p in state.proposals}
        | {r.epoch for r in ledger.rows() if r.epoch > 0 and r.stage != "finalise"}
    )
    out = [
        EpochRouting(
            epoch=epoch,
            cases=route_failures(
                [c for c in cells if c.split != "held_out" and _arm_epoch(c.arm_id) < epoch],
                settings,
            ),
        )
        for epoch in epochs
    ]
    out.append(EpochRouting(epoch=None, cases=route_failures(cells, settings)))
    return tuple(out)


def render_routing(climb_id: str, routing: Sequence[EpochRouting]) -> str:
    lines = [f"climb      {climb_id}"]
    for step in routing:
        when = (
            f"before epoch {step.epoch}'s proposer call"
            if step.epoch is not None
            else "over every cell, the held-out set included"
        )
        lines += ["", f"{when}: {len(step.cases)} failed case(s)"]
        lines += [
            f"  {c.case_id}  {c.route}  {c.signal}  {c.failed_cells}/{c.cells} cells  "
            f"{', '.join(c.arms)}"
            for c in step.cases
        ]
    return "\n".join(lines)
