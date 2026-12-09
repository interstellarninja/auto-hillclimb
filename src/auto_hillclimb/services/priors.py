"""The priors: what the climbs recorded under one folder tried, kept and lost, for the next.

    <runs>/<climb>/climb.json + ledger.jsonl + state.json ─▶ one `ClimbPrior` per climb
                                                          ─▶ priors.md (one section each)

Read only: nothing in a run directory is written. A folder without a ``climb.json`` is not a
climb and is skipped. ``kept`` are the full-stage arms a round selected, ``lost`` the other
candidates scored there, each with the change its proposer described. A proposer reads the
file when the climb names it as reference material (`Surface.reference`). Each climb names its
base's surface hash, so two climbs on different bases are never read as one line.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.core.types import Terminal
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["ClimbPrior", "read_priors", "render_priors"]


class ClimbPrior(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    climb_id: str
    benchmark: str
    #: The first twelve characters of the case set's hash.
    case_set: str
    #: The first twelve characters of the base's surface hash (`ClimbState.base_hash`); None
    #: for a climb recorded before the base was hashed.
    base: str | None = None
    #: The terminal's kind, or ``running`` for a climb with none.
    terminal: str
    winner: str | None = None
    #: A stopped or failed climb's unconfirmed incumbent (`Terminal.leader_id`).
    leader: str | None = None
    kept: tuple[str, ...] = ()
    lost: tuple[str, ...] = ()


def _line(arm_id: str, changes: str) -> str:
    text = " ".join(changes.split())
    return f"{arm_id}: {text}" if text else arm_id


def _leader(terminal: Terminal | None) -> str | None:
    if terminal is None or terminal.kind == "reported":
        return None
    # Before ``leader_id`` existed, a stopped or failed climb's incumbent was in ``winner_id``.
    return terminal.leader_id or terminal.winner_id


def read_priors(root: Path) -> tuple[ClimbPrior, ...]:
    out: list[ClimbPrior] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        ledger = FileLedger(folder)
        if not ledger.exists():
            continue
        climb, state = ledger.load_climb(), ledger.load_state()
        full = [r for r in ledger.rows() if r.stage == "full" and r.kind == "candidate"]
        out.append(
            ClimbPrior(
                climb_id=climb.id,
                benchmark=climb.benchmark,
                case_set=climb.case_set_hash(climb.benchmark_hash)[:12],
                base=state.base_hash[:12] if state.base_hash else None,
                terminal=state.terminal.kind if state.terminal else "running",
                winner=state.terminal.winner_id
                if state.terminal and state.terminal.kind == "reported"
                else None,
                leader=_leader(state.terminal),
                kept=tuple(_line(r.arm_id, r.changes) for r in full if r.selected),
                lost=tuple(_line(r.arm_id, r.changes) for r in full if not r.selected),
            )
        )
    return tuple(out)


def render_priors(priors: tuple[ClimbPrior, ...]) -> str:
    lines = ["# What earlier climbs tried", ""]
    for p in priors:
        won = (
            f", kept {p.winner}"
            if p.winner
            else f", leader {p.leader} (not confirmed)"
            if p.leader
            else ""
        )
        base = f"base {p.base}" if p.base else "base not hashed"
        lines.append(
            f"## {p.climb_id} ({p.benchmark}, case set {p.case_set}, {base}): {p.terminal}{won}"
        )
        lines += [f"- kept: {k}" for k in p.kept]
        lines += [f"- lost: {k}" for k in p.lost]
        lines.append("")
    return "\n".join(lines)
