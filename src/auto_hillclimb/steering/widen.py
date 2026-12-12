"""Widen: hand a narrowed climb's winner to a check over a wider case set.

    narrowed climb (case_ids C') ─ ended ─▶ its winner, else its promoted leader
        └─▶ child climb: the same declaration, that arm's files as its base,
            case_ids every case (empty) or a strict superset of C', widened_from naming both

A climb narrowed by ``case_ids`` selects a task-level change: its noise reading, lead and
held-out check are read on the slice only. The child is an ordinary climb, with its own
baseline, noise reading, cap and fingerprint, that asks whether the change holds across the
wider set. The narrowed climb's run directory never changes but for the ``widen/<id>/`` folder
the command writes; auto steering writes the child's surface into the goal's folder instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import JsonValue, ValidationError

from auto_hillclimb.core.types import Climb, WidenedFrom
from auto_hillclimb.engine.checks import surface_hash
from auto_hillclimb.services.decisions import DecisionRefused
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import write_arm

__all__ = ["widen", "widen_source", "widened_body"]


def widen_source(run_dir: Path) -> WidenedFrom:
    """What a child widened from the climb in ``run_dir`` starts from: the climb, its winner
    (a ``reported`` climb's), else the arm an epoch promoted before it stopped or failed, and
    its ``case_ids``. Refused when the climb has not ended, runs every case already, or has
    neither."""
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise DecisionRefused(f"{run_dir} is not a run directory: it has no climb.json")
    climb, terminal = ledger.load_climb(), ledger.load_state().terminal
    if terminal is None:
        raise DecisionRefused(f"{climb.id} has not ended")
    if not climb.case_ids:
        raise DecisionRefused(f"{climb.id} runs every case already: there is nothing to widen")
    # A run directory written before ``leader_id`` holds a stopped climb's leader as winner.
    leader = terminal.leader_id or terminal.winner_id
    arm = terminal.winner_id if terminal.kind == "reported" else leader
    if arm is None:
        raise DecisionRefused(f"{climb.id} has no winner and no promoted arm to widen")
    return WidenedFrom(climb=climb.id, arm_id=arm, case_ids=climb.case_ids)


def widened_body(
    body: dict[str, JsonValue], source: WidenedFrom, case_ids: Sequence[str], surface_root: Path
) -> dict[str, JsonValue]:
    """``body``, a declaration as JSON, as the child widened from ``source``: its surface root
    ``surface_root``, its ``case_ids`` (empty: every case) and ``widened_from``."""
    surface = body["surface"]
    assert isinstance(surface, dict)
    return {
        **body,
        "case_ids": list(case_ids),
        "surface": {**surface, "root": str(surface_root.resolve())},
        "widened_from": source.model_dump(mode="json"),
    }


def widen(run_dir: Path, new_id: str, case_ids: Sequence[str] = ()) -> tuple[str, Path]:
    """Write the child climb widened from the climb in ``run_dir``: ``widen/<new_id>/``
    holds ``climb.yaml`` (the parent's declaration with the new id, ``case_ids`` and
    ``widened_from``; its hashes measured again at declare) and the ``surface/`` it starts
    from. Nothing runs: the child is run as a new climb, under its own cap."""
    source = widen_source(run_dir)
    climb = FileLedger(run_dir).load_climb()
    if new_id == climb.id:
        raise DecisionRefused("the child climb needs an id of its own")
    folder = run_dir / "widen" / new_id
    if folder.exists():
        raise DecisionRefused(f"{folder} exists already")
    body = climb.model_dump(mode="json")
    body.update(id=new_id, benchmark_hash="", scorer_hash="")
    body = widened_body(body, source, case_ids, folder / "surface")
    try:
        Climb.model_validate(body)
    except ValidationError as exc:
        raise DecisionRefused(
            f"the child is no valid climb: {exc.errors()[0]['msg'].removeprefix('Value error, ')}"
        ) from exc
    write_arm(run_dir, folder / "surface", source.arm_id, surface_hash=surface_hash)
    wider = f"{len(case_ids)} cases" if case_ids else "every case"
    header = (
        f"# Widened from climb {climb.id}: {source.arm_id} on its "
        f"{len(source.case_ids)} case(s), checked on {wider}.\n"
        "# Run it as a new climb; the parent's declaration stays as it was.\n"
    )
    target = folder / "climb.yaml"
    target.write_text(header + yaml.safe_dump(body, sort_keys=False), "utf-8")
    return f"wrote {target} from {source.arm_id} of {climb.id}, on {wider}\n", target
