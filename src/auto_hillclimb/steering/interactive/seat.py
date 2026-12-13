"""The owner's seat in a climb: the proposer and sandbox wrappers that let the owner's own arm
join an epoch (I-2), and ``try``, one epoch with the owner's arm and no proposer (I-1)."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from auto_hillclimb.core.decisions import (
    OWNER_SLOT_PREFIX,
    epoch_of,
)
from auto_hillclimb.core.ports import (
    Handover,
    Proposer,
)
from auto_hillclimb.core.types import (
    Arm,
    CaseResult,
    Climb,
    LedgerRow,
    ProposerBrief,
    ProposerResult,
    Surface,
    Workcopy,
)
from auto_hillclimb.services.decisions import copy_tree
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.sandbox import DirSandbox, surface_files
from auto_hillclimb.steering.interactive.record import TRY_PROPOSER, _is_owner_arm

__all__ = [
    "NoProposer",
    "OwnerProposer",
    "OwnerSandbox",
    "owner_proposer",
    "try_answer",
    "try_climb",
]


class NoProposer:
    """Proposes nothing and costs nothing: an epoch whose only arms are the owner's."""

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        return ProposerResult(cost_usd=0.0)


class OwnerProposer:
    """The climb's proposer, with the owner's notes for the epoch written to
    ``owner/notes.md`` in its working copy first."""

    def __init__(self, inner: Proposer, notes: Mapping[int, Sequence[str]]) -> None:
        self._inner = inner
        self._notes = notes

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        notes = self._notes.get(brief.epoch, ())
        if notes:
            folder = workcopy / "owner"
            folder.mkdir(exist_ok=True)
            body = "".join(f"- {note}\n" for note in notes)
            (folder / "notes.md").write_text(
                f"# The owner's notes for epoch {brief.epoch}\n\n{body}", "utf-8"
            )
        return await self._inner.propose(workcopy, brief, n)


class _HandoverOwnerProposer(OwnerProposer):
    """`OwnerProposer` over a proposer that hands each epoch to the operator: the hand-over
    passes through, so the epoch still waits on the operator."""

    def __init__(self, inner: Proposer, notes: Mapping[int, Sequence[str]]) -> None:
        assert isinstance(inner, Handover)
        super().__init__(inner, notes)
        self._handover = inner

    def hand_over(self, workcopy: Path, brief: ProposerBrief, n: int, folder: Path) -> str:
        return self._handover.hand_over(workcopy, brief, n, folder)


def owner_proposer(inner: Proposer, notes: Mapping[int, Sequence[str]]) -> OwnerProposer:
    """``inner`` with the owner's notes for each epoch; a hand-over passes through."""
    if isinstance(inner, Handover):
        return _HandoverOwnerProposer(inner, notes)
    return OwnerProposer(inner, notes)


class OwnerSandbox:
    """The engine's sandbox, with the owner's arms of an epoch put into slots ``o1``, ``o2``,
    ... after the proposer has returned, from a fresh copy of the parent's surface. The
    proposer never sees them; the engine diffs and checks them like any other slot."""

    def __init__(self, inner: DirSandbox, arms: Mapping[int, Sequence[Path]]) -> None:
        self._inner = inner
        self._arms = arms
        self._opened: dict[str, dict[str, str]] = {}

    def open(
        self,
        base: Path,
        surface: Surface,
        slots: Sequence[str],
        rows: Sequence[LedgerRow],
        results: Sequence[CaseResult],
        attempts: Sequence[Arm] = (),
        notes: Mapping[str, str] | None = None,
        *,
        may_be_empty: bool = False,
    ) -> Workcopy:
        workcopy = self._inner.open(
            base, surface, slots, rows, results, attempts, notes, may_be_empty=may_be_empty
        )
        self._opened[workcopy.root] = surface_files(base, surface, may_be_empty=may_be_empty)
        return workcopy

    def collect(self, workcopy: Workcopy, parent: Arm, ids: Mapping[str, str]) -> tuple[Arm, ...]:
        first = next(iter(ids.values()), "")
        epoch = epoch_of(first)
        given = self._arms.get(epoch, ()) if epoch is not None else ()
        if not given:
            return self._inner.collect(workcopy, parent, ids)
        root = Path(workcopy.root)
        snapshot = self._opened[workcopy.root]
        slots: list[str] = []
        for number, folder in enumerate(given, 1):
            slot = f"{OWNER_SLOT_PREFIX}{number}"
            dest = root / "arms" / slot
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            elif dest.exists():
                shutil.rmtree(dest)
            for rel, text in snapshot.items():
                path = dest / "tree" / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, "utf-8")
            copy_tree(folder / "tree", dest / "tree")
            manifest = folder / "manifest.json"
            if manifest.is_file():
                shutil.copyfile(manifest, dest / "manifest.json")
            slots.append(slot)
        widened = Workcopy(root=workcopy.root, slots=(*workcopy.slots, *slots))
        return self._inner.collect(
            widened,
            parent,
            {**ids, **{slot: f"{first.partition('-')[0]}-{slot}" for slot in slots}},
        )

    def close(self, workcopy: Workcopy) -> None:
        self._opened.pop(workcopy.root, None)
        self._inner.close(workcopy)


def _folder_hash(source: Path) -> str:
    body = [
        [p.relative_to(source).as_posix(), p.read_bytes().hex() if p.is_file() else "link"]
        for p in sorted(source.rglob("*"))
        if p.is_file() or p.is_symlink()
    ]
    return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def try_climb(climb: Climb, source: Path) -> Climb:
    """The one-epoch climb that asks "did this change help?" of the owner's files: the
    declared base, the same cases and scorer, no proposer, one epoch."""
    digest = hashlib.sha256(f"{climb.fingerprint()}:{_folder_hash(source)}".encode()).hexdigest()
    body = climb.model_dump(mode="json")
    # A new climb: it names its epochs whatever the climb it tries was declared under.
    body.pop("id_scheme", None)
    body.update(
        id=f"{climb.id}-try-{digest[:8]}",
        proposer=TRY_PROPOSER,
        proposer_options={},
        arms_per_epoch=1,
        comparison_slots=[],
        spike_carries={},
    )
    body["budget"] = {**body["budget"], "max_epochs": 1}
    return Climb.model_validate(body)


def try_answer(run_dir: Path) -> str:
    """The answer to a try, from a fixed template."""
    ledger = FileLedger(run_dir)
    state = ledger.load_state()
    rows = {row.arm_id: row for row in ledger.rows() if _is_owner_arm(row.arm_id)}
    if not rows:
        return "answer: the owner's arm did not join an epoch\n"
    lines: list[str] = []
    for arm_id, row in sorted(rows.items()):
        if row.status != "scored":
            lines.append(f"answer: {arm_id} was {row.status} at {row.stage}: {row.reason}")
            continue
        selection = next((s for s in state.selections if s.epoch == row.epoch), None)
        standing = (
            next((s for s in selection.standings if s.arm_id == arm_id), None)
            if selection
            else None
        )
        lead = "n/a" if standing is None or standing.lead is None else f"{standing.lead:+.4f}"
        kept = selection is not None and selection.winner_id == arm_id
        held = state.held_out.get(arm_id)
        confirmed = state.terminal is not None and state.terminal.winner_id == arm_id
        lines.append(
            f"answer: {arm_id} {'helped' if confirmed else 'did not help'}: lead {lead} over "
            f"the base on the full run, {'kept' if kept else 'not kept'} by the rule"
            + ("" if held is None else f"; held-out {held:.4f}")
            + (
                ""
                if state.terminal is None
                else f"; terminal {state.terminal.kind}: {state.terminal.reason}"
            )
        )
    return "\n".join(lines) + "\n"
