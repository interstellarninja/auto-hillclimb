"""An auto steering goal's folder. Every file is append-only or written once; nothing is rewritten.

<goal>/goal.json            the declared goal and its templates' fingerprints, written once; a
                            changed goal or template is refused on resume
<goal>/drive.jsonl          one `DriveEntry` per driver answer, with the steering's verdict
<goal>/reservations.jsonl   one `ReservationEntry` per driver call: ``open``, ``close``, ``lost``
<goal>/asks.jsonl           the ``issue_pick`` and ``public`` gates' asks (`OwnerRecord`)
<goal>/decisions.jsonl      a person's answers to them
<goal>/surfaces/<climb>/    the incumbent's files a ratchet step's climb starts from
<goal>/end.json             how the goal ended, written once

The goal's folder is ``<runs_root>/goals/<goal id>``; its climbs are ordinary run directories
under the runs root, so the spend window, the lock, ``priors`` and ``report`` see them.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.core.auto import AutoGoal, DriveEntry, GoalEnd
from auto_hillclimb.core.errors import ClimbDrift
from auto_hillclimb.core.types import CellKey, Reservation, ReservationEntry
from auto_hillclimb.services.ledger import append_line, atomic_write, whole_lines

__all__ = ["GOALS_DIR", "GoalRecord", "goal_dir"]

#: The folder under a runs root that holds every goal's folder.
GOALS_DIR = "goals"


def goal_dir(runs_root: Path, goal_id: str) -> Path:
    return runs_root / GOALS_DIR / goal_id


class _Declared(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    goal: AutoGoal
    #: Template name to the fingerprint of the climb it declares.
    templates: dict[str, str]


class GoalRecord:
    def __init__(self, root: Path) -> None:
        self.root = root

    def declare(self, goal: AutoGoal, templates: Mapping[str, str]) -> None:
        """Record ``goal``, or check it against the recorded one. Refused when the goal or a
        template's declaration has changed: a goal's budget and templates are fixed."""
        made = _Declared(goal=goal, templates=dict(templates))
        path = self.root / "goal.json"
        if not path.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            atomic_write(path, made.model_dump_json(indent=1))
            return
        held = _Declared.model_validate_json(path.read_text("utf-8"))
        if held != made:
            changed = sorted(
                [k for k in AutoGoal.model_fields if getattr(held.goal, k) != getattr(goal, k)]
                + [
                    f"template {name}"
                    for name in sorted({*held.templates, *made.templates})
                    if held.templates.get(name) != made.templates.get(name)
                ]
            )
            raise ClimbDrift(
                f"the goal {goal.id} was started with another declaration ({', '.join(changed)} "
                "changed); a goal's budget and templates are fixed: declare a new goal id"
            )

    def entries(self) -> list[DriveEntry]:
        path = self.root / "drive.jsonl"
        if not path.exists():
            return []
        return [DriveEntry.model_validate_json(line) for line in whole_lines(path)]

    def append(self, entry: DriveEntry) -> None:
        if any(e.step == entry.step for e in self.entries()):
            raise ClimbDrift(f"step {entry.step} of the goal is recorded already")
        append_line(self.root / "drive.jsonl", entry.model_dump_json())

    def reservations(self) -> list[ReservationEntry]:
        path = self.root / "reservations.jsonl"
        if not path.exists():
            return []
        return [ReservationEntry.model_validate_json(line) for line in whole_lines(path)]

    def journal(self, event: str, reservation: Reservation) -> None:
        entry = ReservationEntry.model_validate(
            {"event": event, "key": reservation.key, "amount": reservation.amount}
        )
        append_line(self.root / "reservations.jsonl", entry.model_dump_json())

    def recover_in_flight(self, recorded: set[CellKey]) -> float:
        """Mark every driver call still open with no recorded answer as ``lost`` (the process
        died while it was in flight) and return what every lost call was reserved at."""
        opened: Counter[CellKey] = Counter()
        ended: Counter[CellKey] = Counter()
        amounts: dict[CellKey, float] = {}
        for entry in self.reservations():
            if entry.event == "open":
                opened[entry.key] += 1
                amounts[entry.key] = entry.amount
            else:
                ended[entry.key] += 1
        for key, count in opened.items():
            for _ in range(max(count - ended[key] - (1 if key in recorded else 0), 0)):
                self.journal("lost", Reservation(key=key, amount=amounts[key]))
        return sum(e.amount for e in self.reservations() if e.event == "lost")

    def end(self) -> GoalEnd | None:
        path = self.root / "end.json"
        if not path.exists():
            return None
        return GoalEnd.model_validate_json(path.read_text("utf-8"))

    def finish(self, end: GoalEnd) -> GoalEnd:
        held = self.end()
        if held is not None:
            return held
        atomic_write(self.root / "end.json", json.dumps(end.model_dump(mode="json"), indent=1))
        return end

    def surface_dir(self, climb_id: str) -> Path:
        return self.root / "surfaces" / climb_id
