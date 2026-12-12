"""The priors: what the climbs recorded under one folder tried, kept and lost, for the next.

    <runs>/<climb>/climb.json + ledger.jsonl + state.json ─▶ one `ClimbPrior` per climb
                                                          ─▶ priors.md (one section each)

Read only: nothing in a run directory is written. A folder without a ``climb.json`` is not a
climb and is skipped. ``kept`` are the full-stage arms an epoch selected, ``lost`` the other
candidates scored there, each with the change its proposer described. A proposer reads the
file when the climb names it as reference material (`Surface.reference`), or, with
`Climb.priors`, as ``feedback/priors.md`` in its working copy (`priors_note`): only the other
climbs on the same base hash, and only the arms they kept. Each climb names its base's surface
hash, so two climbs on different bases are never read as one line.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.core.types import ClimbState, Lesson, Terminal
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["ClimbPrior", "priors_note", "read_priors", "render_priors"]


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
    #: The lessons a reflect call drew (`Climb.reflect`) from an arm the climb kept and the
    #: held-out set confirmed: its winner, or a kept arm the winner was built on.
    lessons: tuple[str, ...] = ()


def _line(arm_id: str, changes: str) -> str:
    text = " ".join(changes.split())
    return f"{arm_id}: {text}" if text else arm_id


def _leader(terminal: Terminal | None) -> str | None:
    if terminal is None or terminal.kind == "reported":
        return None
    # Before ``leader_id`` existed, a stopped or failed climb's incumbent was in ``winner_id``.
    return terminal.leader_id or terminal.winner_id


def _confirmed(ledger: FileLedger, state: ClimbState) -> set[str]:
    """The arms whose lessons may be shown: a reported winner the held-out set was run on and
    confirmed, and each kept arm on its line back to the base."""
    terminal = state.terminal
    if terminal is None or terminal.kind != "reported" or terminal.winner_id is None:
        return set()
    if terminal.winner_id not in state.held_out:
        return set()
    kept = {r.arm_id for r in ledger.rows() if r.stage == "full" and r.selected}
    line: set[str] = set()
    arm_id: str | None = terminal.winner_id
    while arm_id is not None and arm_id in kept and arm_id not in line:
        line.add(arm_id)
        arm_id = ledger.load_arm(arm_id).parent_id
    return line


def _lesson(lesson: Lesson) -> str:
    return (
        f"{lesson.arm_id} (confidence {lesson.confidence:.2f}): when "
        f"{' '.join(lesson.cue.split())}: {' '.join(lesson.lesson.split())}"
    )


def _prior(folder: Path) -> ClimbPrior | None:
    ledger = FileLedger(folder)
    if not ledger.exists():
        return None
    climb, state = ledger.load_climb(), ledger.load_state()
    full = [r for r in ledger.rows() if r.stage == "full" and r.kind == "candidate"]
    confirmed = _confirmed(ledger, state)
    return ClimbPrior(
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
        lessons=tuple(
            _lesson(r.lesson)
            for r in ledger.lessons()
            if r.lesson is not None and not r.refused and r.lesson.arm_id in confirmed
        ),
    )


def read_priors(root: Path) -> tuple[ClimbPrior, ...]:
    found = (_prior(folder) for folder in sorted(p for p in root.iterdir() if p.is_dir()))
    return tuple(p for p in found if p is not None)


def priors_note(run_dir: Path, base_hash: str) -> tuple[int, str]:
    """``feedback/priors.md`` for a climb in ``run_dir`` that began on ``base_hash``
    (`Climb.priors`): the other climbs in its runs folder on the same base, each with only the
    arms it kept and the lessons its held-out set confirmed, and how many climbs there are. A
    climb that kept nothing is left out; with none left the text is empty."""
    root = run_dir.parent
    if not root.is_dir():
        return 0, ""
    own = run_dir.resolve()
    shown: list[ClimbPrior] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if folder.resolve() == own:
            continue
        prior = _prior(folder)
        if prior is None or prior.base != base_hash[:12] or not (prior.kept or prior.lessons):
            continue
        shown.append(prior.model_copy(update={"lost": ()}))
    if not shown:
        return 0, ""
    return len(shown), render_priors(tuple(shown))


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
        lines += [f"- lesson: {k}" for k in p.lessons]
        lines.append("")
    return "\n".join(lines)
