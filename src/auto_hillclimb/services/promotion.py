"""The promotion check: before a climb's winner is promoted, what became of its lineage.

    <run>/state.json (terminal, held-out scores, noise) + arms/<id>/arm.json (parents)
    + outcomes.jsonl (arm-level lines) of this climb and of the earlier climbs named
    ─▶ clear, or blocked with the reason

Selection reads the frozen run; promotion reads the world. Nothing here changes a recorded
verdict, and nothing is written. The lineage is the winner and every arm it descends from in
this climb, plus the winners of the earlier climbs named (the climbs whose winners became this
one's base). An arm-level outcome blocks when the arm was reverted, or when its reward in use
is below the winner's held-out score (its full-stage score when it has none) by more than the
noise reading. A later arm-level outcome with ``clears`` on any arm of the lineage, from a
person, clears every block recorded before it.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.core.types import BASE_ARM_ID, LateOutcome
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["PromotionCheck", "promotion_check", "render_promotion"]

_EPSILON = 1e-9


class PromotionCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    climb_id: str
    winner: str | None
    lineage: tuple[str, ...] = ()
    #: What a late reward is compared with: the winner's held-out score, else its full-stage
    #: score; None when neither is recorded.
    bar: float | None = None
    noise_floor: float | None = None
    outcomes: tuple[LateOutcome, ...] = ()
    #: Why the winner may not be promoted; empty when it may.
    blocked: str = ""


def _ancestors(ledger: FileLedger, arm_id: str) -> list[str]:
    chain: list[str] = []
    current: str | None = arm_id
    while current is not None and current != BASE_ARM_ID and current not in chain:
        chain.append(current)
        current = ledger.load_arm(current).parent_id
    return chain


def _winner(ledger: FileLedger) -> str | None:
    terminal = ledger.load_state().terminal
    return terminal.winner_id if terminal is not None and terminal.kind == "reported" else None


def promotion_check(run_dir: Path, earlier: Sequence[Path] = ()) -> PromotionCheck:
    """The check for the winner of the climb in ``run_dir``. ``earlier``: the run directories
    of the climbs whose winners this climb's base descends from."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    winner = _winner(ledger)
    if winner is None:
        return PromotionCheck(climb_id=climb.id, winner=None, blocked="no winner to promote")
    lineage = _ancestors(ledger, winner)
    outcomes = [o for o in ledger.outcomes() if o.arm_level and o.arm_id in lineage]
    for folder in earlier:
        other = FileLedger(folder)
        won = _winner(other)
        if won is not None:
            chain = _ancestors(other, won)
            lineage += [a for a in chain if a not in lineage]
            outcomes += [o for o in other.outcomes() if o.arm_level and o.arm_id in chain]
    outcomes.sort(key=lambda o: o.at)
    row = next(
        (r for r in ledger.rows() if r.arm_id == winner and r.stage == "full" and r.selected),
        None,
    )
    bar = state.held_out.get(winner)
    if bar is None and row is not None:
        bar = row.mean_reward
    noise = state.noise_floor or 0.0
    reasons: list[str] = []
    for outcome in outcomes:
        if outcome.clears:
            reasons = []
        elif outcome.reverted:
            reasons.append(f"{outcome.arm_id} was reverted ({outcome.source}, {outcome.at})")
        elif bar is not None and outcome.reward < bar - noise - _EPSILON:
            reasons.append(
                f"{outcome.arm_id} did worse in use: {outcome.reward:.4f} against "
                f"{bar:.4f} beyond the noise reading {noise:.4f} ({outcome.source}, {outcome.at})"
            )
    return PromotionCheck(
        climb_id=climb.id,
        winner=winner,
        lineage=tuple(lineage),
        bar=bar,
        noise_floor=state.noise_floor,
        outcomes=tuple(outcomes),
        blocked="; ".join(reasons),
    )


def render_promotion(check: PromotionCheck) -> str:
    lines = [
        f"climb      {check.climb_id}",
        f"winner     {check.winner or 'none'}",
    ]
    if check.winner is not None:
        bar = "not recorded" if check.bar is None else f"{check.bar:.4f}"
        lines += [
            f"lineage    {', '.join(check.lineage)}",
            f"bar        {bar} (held-out score, else full-stage)",
            f"outcomes   {len(check.outcomes)} arm-level",
        ]
        lines += [
            f"  {o.at}  {o.arm_id}  {o.reward:.4f}"
            + (" reverted" if o.reverted else "")
            + (" clears" if o.clears else "")
            + f"  {o.source}"
            for o in check.outcomes
        ]
    verdict = (
        f"blocked: {check.blocked}"
        if check.blocked and check.winner is not None
        else check.blocked or "clear: nothing recorded blocks the promotion"
    )
    lines.append(f"promotion  {verdict}")
    return "\n".join(lines) + "\n"
