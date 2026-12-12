"""The release check: before a climb's winner is released, what became of its lineage.

    <run>/state.json (terminal, held-out scores, noise) + arms/<id>/arm.json (parents)
    + outcomes.jsonl (arm-level lines) of this climb and of the earlier climbs named
    ─▶ clear, or blocked with the reason

Selection reads the frozen run; release reads the world. Nothing here changes a recorded
verdict, and nothing is written. The lineage is the winner and every arm it descends from in
this climb, plus the winners of the earlier climbs named (the climbs whose winners became this
one's base). An arm-level outcome blocks when the arm was reverted, or when its reward in use
is below the winner's held-out score (its full-run score when it has none) by more than the
noise reading. A later arm-level outcome with ``cleared`` on any arm of the lineage, from a
person, clears every block recorded before it.

An arm the operator wrote (``origin: operator``) could read the evaluation: a lineage that
holds one is released only when each climb it came from confirmed its winner on a held-out
set (a held-out score recorded for it). No outcome clears that block.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.core.types import LateOutcome
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import READ_THE_EVALUATION, ancestor_ids, operator_arms

__all__ = ["ReleaseCheck", "release_check", "render_release"]

_EPSILON = 1e-9


class ReleaseCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    climb_id: str
    winner: str | None
    lineage: tuple[str, ...] = ()
    #: What a late reward is compared with: the winner's held-out score, else its full-stage
    #: score; None when neither is recorded.
    bar: float | None = None
    noise_reading: float | None = None
    outcomes: tuple[LateOutcome, ...] = ()
    #: The lineage's arms the operator wrote (``origin: operator``).
    operator_arms: tuple[str, ...] = ()
    #: Why the winner may not be released; empty when it may.
    blocked: str = ""


def _winner(ledger: FileLedger) -> str | None:
    terminal = ledger.load_state().terminal
    return terminal.winner_id if terminal is not None and terminal.kind == "reported" else None


def release_check(run_dir: Path, earlier: Sequence[Path] = ()) -> ReleaseCheck:
    """The check for the winner of the climb in ``run_dir``. ``earlier``: the run directories
    of the climbs whose winners this climb's base descends from."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    winner = _winner(ledger)
    if winner is None:
        return ReleaseCheck(climb_id=climb.id, winner=None, blocked="no winner to release")
    lineage = ancestor_ids(ledger, winner)
    outcomes = [o for o in ledger.outcomes() if o.arm_level and o.arm_id in lineage]
    marked, unconfirmed = _operator_marks(ledger, winner, lineage)
    for folder in earlier:
        other = FileLedger(folder)
        won = _winner(other)
        if won is not None:
            chain = ancestor_ids(other, won)
            lineage += [a for a in chain if a not in lineage]
            outcomes += [o for o in other.outcomes() if o.arm_level and o.arm_id in chain]
            more, missing = _operator_marks(other, won, chain)
            marked += [a for a in more if a not in marked]
            unconfirmed += missing
    outcomes.sort(key=lambda o: o.at)
    row = next(
        (r for r in ledger.rows() if r.arm_id == winner and r.stage == "full" and r.selected),
        None,
    )
    bar = state.held_out.get(winner)
    if bar is None and row is not None:
        bar = row.mean_reward
    noise = state.noise_reading or 0.0
    reasons: list[str] = []
    for outcome in outcomes:
        if outcome.cleared:
            reasons = []
        elif outcome.reverted:
            reasons.append(f"{outcome.arm_id} was reverted ({outcome.source}, {outcome.at})")
        elif bar is not None and outcome.reward < bar - noise - _EPSILON:
            reasons.append(
                f"{outcome.arm_id} did worse in use: {outcome.reward:.4f} against "
                f"{bar:.4f} beyond the noise reading {noise:.4f} ({outcome.source}, {outcome.at})"
            )
    if unconfirmed:
        reasons.append(
            f"the lineage holds arm(s) the operator wrote (origin operator: {', '.join(marked)})"
            f" and {READ_THE_EVALUATION}; such a winner is released only after a held-out "
            f"confirmation, and none was recorded for {', '.join(unconfirmed)}"
        )
    return ReleaseCheck(
        climb_id=climb.id,
        winner=winner,
        lineage=tuple(lineage),
        bar=bar,
        noise_reading=state.noise_reading,
        outcomes=tuple(outcomes),
        operator_arms=tuple(marked),
        blocked="; ".join(reasons),
    )


def _operator_marks(
    ledger: FileLedger, winner: str, chain: Sequence[str]
) -> tuple[list[str], list[str]]:
    """The chain's arms the operator wrote, and ``[winner]`` when there are some and the
    climb recorded no held-out score for its winner."""
    marked = [a for a in operator_arms(ledger.rows()) if a in chain]
    confirmed = ledger.load_state().held_out.get(winner) is not None
    return marked, [] if confirmed or not marked else [winner]


def render_release(check: ReleaseCheck) -> str:
    lines = [
        f"climb      {check.climb_id}",
        f"winner     {check.winner or 'none'}",
    ]
    if check.winner is not None:
        bar = "not recorded" if check.bar is None else f"{check.bar:.4f}"
        lines += [
            f"lineage    {', '.join(check.lineage)}",
            f"bar        {bar} (held-out score, else full run)",
            f"outcomes   {len(check.outcomes)} arm-level",
        ]
        if check.operator_arms:
            lines.append(
                f"origin     operator: {', '.join(check.operator_arms)} ({READ_THE_EVALUATION};"
                " released only after a held-out confirmation)"
            )
        lines += [
            f"  {o.at}  {o.arm_id}  {o.reward:.4f}"
            + (" reverted" if o.reverted else "")
            + (" cleared" if o.cleared else "")
            + f"  {o.source}"
            for o in check.outcomes
        ]
    verdict = (
        f"blocked: {check.blocked}"
        if check.blocked and check.winner is not None
        else check.blocked or "clear: nothing recorded blocks the release"
    )
    lines.append(f"release    {verdict}")
    return "\n".join(lines) + "\n"
