"""Release (I-5) and redirect (I-4): the winner's patch once a person approved it, and a
child climb from the incumbent's files.

Release is the person-only step after a climb: the release ask, bound to the confirmed
winner's patch, then ``release/<arm>.patch``. A run directory released before the rename keeps
its ``promotion/`` folder and its promote ask (read as a release ask)."""

from __future__ import annotations

import hashlib
import json
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from auto_hillclimb.core.decisions import (
    PERSON,
    Ask,
    ask_id,
    release_hash,
    release_summary,
)
from auto_hillclimb.core.legacy import either_file
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    Arm,
    FileChange,
)
from auto_hillclimb.engine.checks import surface_hash
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord, iso
from auto_hillclimb.services.ledger import FileLedger, atomic_write
from auto_hillclimb.services.lineage import (
    READ_THE_EVALUATION,
    incumbent_tree,
    write_incumbent,
)
from auto_hillclimb.services.release import release_check
from auto_hillclimb.services.sandbox import diff_files
from auto_hillclimb.steering.interactive.messages import _proposed_epoch, tell
from auto_hillclimb.steering.interactive.record import _event, render_asks

__all__ = [
    "ReleaseOutcome",
    "ask_release",
    "redirect",
    "release",
    "release_basis",
]


def release_basis(run_dir: Path, earlier: Sequence[Path] = ()) -> tuple[Arm, str, list[str]]:
    """The winner, its patch against the base and the paths it changes. Refused when the
    climb has no confirmed winner, the release check blocks it, or the base drifted."""
    ledger = FileLedger(run_dir)
    state = ledger.load_state()
    terminal = state.terminal
    if terminal is None:
        raise DecisionRefused("the climb has not ended")
    if terminal.kind != "reported" or terminal.winner_id is None:
        raise DecisionRefused(f"no winner to release: {terminal.kind}, {terminal.reason}")
    check = release_check(run_dir, earlier)
    if terminal.winner_id not in state.held_out:
        raise DecisionRefused(
            f"{terminal.winner_id} was not confirmed on a held-out set; nothing is released "
            "on the search cases alone" + (f" ({check.blocked})" if check.operator_arms else "")
        )
    if check.blocked:
        raise DecisionRefused(f"the release check blocks it: {check.blocked}")
    base, files = incumbent_tree(run_dir, terminal.winner_id, surface_hash=surface_hash)
    changes = [
        FileChange(path=path, content=files.get(path))
        for path in sorted({*base, *files})
        if base.get(path) != files.get(path)
    ]
    return ledger.load_arm(terminal.winner_id), diff_files(base, changes), [c.path for c in changes]


def _releasable(run_dir: Path, earlier: Sequence[Path]) -> str:
    try:
        release_basis(run_dir, earlier)
    except DecisionRefused as exc:
        return str(exc)
    return ""


def ask_release(
    run_dir: Path, earlier: Sequence[Path] = (), *, now: datetime, ttl: timedelta | None = None
) -> Ask:
    winner, patch, paths = release_basis(run_dir, earlier)
    state = FileLedger(run_dir).load_state()
    shown = release_hash(winner, patch)
    marked = release_check(run_dir, earlier).operator_arms
    summary = release_summary(
        state.climb_id,
        winner,
        paths,
        patch,
        state.held_out.get(BASE_ARM_ID),
        state.held_out.get(winner.id),
    )
    if marked:
        summary += f"; origin operator: {', '.join(marked)} ({READ_THE_EVALUATION})"
    record = OwnerRecord(run_dir)
    ask = Ask(
        id=release_ask_id(run_dir, winner, shown),
        batch=RELEASE,
        kind=RELEASE,
        subject=winner.id,
        shown_hash=shown,
        summary=summary,
        asked_at=iso(now),
        expires_at=None if ttl is None else iso(now + ttl),
        person_only=True,
    )
    if record.ask(ask):
        _event(run_dir, "asked", {"batch": ask.batch, "asks": 1})
    return next(a for a in record.asks() if a.id == ask.id)


#: The release ask's kind and batch.
RELEASE = "release"
#: The folder the released patch is written to; ``promotion`` before the rename.
RELEASE_DIR = "release"


def _release_dir(run_dir: Path) -> Path:
    """``release/``, or ``promotion/`` in a run directory released before the rename."""
    return either_file(run_dir, RELEASE_DIR)


def release_ask_id(run_dir: Path, winner: Arm, shown: str) -> str:
    """The id of the release ask bound to ``shown``. One asked before the rename (batch
    ``promote``, kind ``promote``, read as ``release``) keeps its id: its answer stands."""
    for asked in OwnerRecord(run_dir).asks():
        if (asked.kind, asked.subject, asked.shown_hash) == (RELEASE, winner.id, shown):
            return asked.id
    return ask_id(RELEASE, winner.id, shown)


@dataclass(frozen=True)
class ReleaseOutcome:
    #: ``asked``: waiting for the owner; ``written``: the patch is written; ``refused``.
    status: str
    text: str
    ask: Ask | None = None
    patch: Path | None = None


def release(run_dir: Path, earlier: Sequence[Path] = (), *, now: datetime) -> ReleaseOutcome:
    """Write the winner's patch once the owner approved the release ask bound to it. The
    first call asks; applying the patch stays the person's act."""
    try:
        ask = ask_release(run_dir, earlier, now=now)
    except DecisionRefused as exc:
        return ReleaseOutcome("refused", f"not releasable: {exc}\n")
    record = OwnerRecord(run_dir)
    decision = record.decision(ask.id)
    if decision is None:
        return ReleaseOutcome("asked", render_asks(run_dir, [ask]), ask)
    if decision.by != PERSON:
        return ReleaseOutcome(
            "refused", f"{ask.id} was answered by {decision.by}, not a person\n", ask
        )
    if decision.answer != "approve":
        return ReleaseOutcome(
            "refused", f"the owner answered {decision.answer}: {decision.reason}\n", ask
        )
    winner, patch, paths = release_basis(run_dir, earlier)
    if release_hash(winner, patch) != decision.shown_hash:
        return ReleaseOutcome("refused", "the approval was for another patch; ask again\n", ask)
    folder = _release_dir(run_dir)
    folder.mkdir(exist_ok=True)
    path = folder / f"{winner.id}.patch"
    sha = hashlib.sha256(patch.encode("utf-8")).hexdigest()
    if not path.exists():
        atomic_write(path, patch)
        atomic_write(
            folder / f"{winner.id}.json",
            json.dumps(
                {
                    "arm": winner.id,
                    "fingerprint": winner.fingerprint,
                    "ask": ask.id,
                    "shown_hash": decision.shown_hash,
                    "patch_sha256": sha,
                    "paths": paths,
                    "approved_at": decision.at,
                },
                indent=1,
            ),
        )
        _event(run_dir, "release_patch", {"arm": winner.id, "patch_sha256": sha})
    root = FileLedger(run_dir).load_climb().surface.root
    marked = release_check(run_dir, earlier).operator_arms
    origin = (
        f"origin operator: {', '.join(marked)} ({READ_THE_EVALUATION}); confirmed on the "
        "held-out set\n"
        if marked
        else ""
    )
    return ReleaseOutcome(
        "written",
        f"approved: {path} ({len(paths)} file(s), sha256 {sha[:12]}); apply it yourself.\n"
        f"{origin}"
        f"Its paths are relative to the surface root:\n"
        f"  git -C {shlex.quote(root)} apply {shlex.quote(str(path.resolve()))}\n",
        ask,
        path,
    )


def redirect(
    run_dir: Path,
    new_id: str,
    *,
    last_epoch: int | None = None,
    now: datetime,
    by: str = PERSON,
) -> tuple[str, Path | None]:
    """Before the terminal: queue the climb's end after ``last_epoch`` (default: the epoch in
    progress) and say to run it out. After: write the child climb's declaration and its
    surface, from the winner's files (the base's when there is none). The child declares
    the new surface or scenario; the parent's frozen surface never changes."""
    ledger = FileLedger(run_dir)
    climb, state = ledger.load_climb(), ledger.load_state()
    if new_id == climb.id:
        raise DecisionRefused("the child climb needs an id of its own")
    if state.terminal is None:
        end = _proposed_epoch(ledger) if last_epoch is None else last_epoch
        message = tell(run_dir, f"last-epoch {end}", "enqueue", now=now, by=by)
        if message.status == "rejected":
            raise DecisionRefused(message.reason)
        return (
            f"queued {message.id}: the climb ends after epoch {end}; drive it to its "
            f"terminal, then redirect again to write {new_id}\n",
            None,
        )
    folder = run_dir / "redirect" / new_id
    if folder.exists():
        raise DecisionRefused(f"{folder} exists already")
    surface_dir = folder / "surface"
    source = write_incumbent(run_dir, surface_dir, surface_hash=surface_hash)
    body = climb.model_dump(mode="json")
    body.update(id=new_id, benchmark_hash="", scorer_hash="")
    body["surface"] = {**body["surface"], "root": str(surface_dir.resolve())}
    header = (
        f"# A child of climb {climb.id}, from {source or 'its base'} "
        f"({state.terminal.kind}). Change the surface or the scenario here; the\n"
        "# parent's declaration stays as it was. Run it as a new climb.\n"
    )
    target = folder / "climb.yaml"
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text(header + yaml.safe_dump(body, sort_keys=False), "utf-8")
    return f"wrote {target} from {source or 'the base'}\n", target
