"""The run directory: the one ledger of a climb, and what makes it resumable.

<run>/climb.json             the declaration, written once; its hash is in the state
<run>/state.json             noise reading, proposals, selections, terminal (atomic)
<run>/cases.jsonl            one `CaseResult` per line, appended as each cell ends;
                             the resume key is (arm, case, trial)
<run>/ledger.jsonl           one `LedgerRow` per attempt, refused and crashed included
<run>/events.jsonl           every state the machine entered, with a timestamp
<run>/arms/<id>/arm.json     the arm as the engine computed it
<run>/arms/<id>/patch.diff   its diff, for people
<run>/arms/<id>/session.jsonl   the proposer session that wrote it (also under
                                <run>/proposals/epoch-<n>/)
<run>/variants/<id>/         the target's build of an arm
<run>/operator/epoch-<n>/    an epoch a `Handover` proposer handed the operator: the working
                             copy (workcopy/) and, once handed in, handed-in.json
<run>/work/<arm>/<case>/<t>/ one cell's working folder
<run>/outputs/<arm>/<case>/<t>.txt   what the target answered in that cell
<run>/nested/<arm>/<case>/<t>.jsonl  mode auto: one `NestedRecord` per model call the
                             target's loop made in that cell, every attempt of it
<run>/queues/<route>.jsonl   failed cases routed away from the proposer, for a person
                             (`context`, `case_defect`, `train`), one `QueueEntry` per line
<run>/outcomes.jsonl         late outcomes: what became of a cell after the climb
<run>/queues/train-rollouts.jsonl   the training candidates' cells as rollout records
<run>/lessons.jsonl          one `LessonRecord` per reflect call (`Climb.reflect`): the
                             readings of an epoch's arms and at most one lesson
<run>/reservations.jsonl     each call that may spend, opened before it starts and closed once
                             settled; one still open when a run resumes was in flight when a
                             process died, and is marked lost and charged its reservation
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, JsonValue

from auto_hillclimb.core.climb import stored_climb
from auto_hillclimb.core.errors import ClimbDrift, LedgerConflict, TerminalAlreadyWritten
from auto_hillclimb.core.legacy import EVENT, upgrade
from auto_hillclimb.core.loop import NestedRecord
from auto_hillclimb.core.types import (
    Arm,
    CaseResult,
    CellKey,
    Climb,
    ClimbState,
    LateOutcome,
    LedgerRow,
    LessonRecord,
    QueueEntry,
    Reservation,
    ReservationEntry,
    Terminal,
)

__all__ = ["FileLedger", "append_line", "atomic_write", "line", "whole_lines"]

M = TypeVar("M", bound=BaseModel)


class FileLedger:
    def __init__(self, root: Path) -> None:
        self.root = root

    @property
    def _climb_path(self) -> Path:
        return self.root / "climb.json"

    @property
    def _state_path(self) -> Path:
        return self.root / "state.json"

    def exists(self) -> bool:
        return self._climb_path.exists()

    def load_climb(self) -> Climb:
        return stored_climb(self._climb_path.read_text("utf-8"))

    def declare(self, climb: Climb, *, benchmark_hash: str, scorer_hash: str) -> Climb:
        if not self.exists():
            declared = climb.model_copy(
                update={
                    "benchmark_hash": climb.benchmark_hash or benchmark_hash,
                    "scorer_hash": climb.scorer_hash or scorer_hash,
                }
            )
            self.root.mkdir(parents=True, exist_ok=True)
            self._atomic(self._climb_path, declared.model_dump_json(indent=1))
            self.save_state(
                ClimbState(climb_id=declared.id, climb_fingerprint=declared.fingerprint())
            )
            return declared
        stored = self.load_climb()
        if stored.fingerprint() != self.load_state().climb_fingerprint:
            raise ClimbDrift(f"{self._climb_path} was edited after the climb was declared")
        given = climb.model_copy(
            update={
                "benchmark_hash": climb.benchmark_hash or stored.benchmark_hash,
                "scorer_hash": climb.scorer_hash or stored.scorer_hash,
            }
        )
        if stored.max_axes_per_arm is None and given.max_axes_per_arm == 1:
            # Declared before the option: the run directory keeps the rule it began under.
            given = given.model_copy(update={"max_axes_per_arm": None})
        if stored.id_scheme != given.id_scheme and "id_scheme" not in climb.model_fields_set:
            # Declared before the epoch was named: the run directory keeps its ids.
            given = given.model_copy(update={"id_scheme": stored.id_scheme})
        if given != stored:
            before, after = stored.model_dump(mode="json"), given.model_dump(mode="json")
            moved = sorted(name for name in before if before[name] != after[name])
            raise ClimbDrift(
                f"the declaration differs from the one in {self._climb_path}: {', '.join(moved)}"
            )
        return stored

    def load_state(self) -> ClimbState:
        return ClimbState.model_validate_json(self._state_path.read_text("utf-8"))

    def save_state(self, state: ClimbState) -> None:
        self._atomic(self._state_path, state.model_dump_json(indent=1))

    def case_results(self) -> list[CaseResult]:
        return self._read(self.root / "cases.jsonl", CaseResult)

    def append_case(self, result: CaseResult) -> None:
        self._append(self.root / "cases.jsonl", result.model_dump_json())

    def rows(self) -> list[LedgerRow]:
        return self._read(self.root / "ledger.jsonl", LedgerRow)

    def record(self, row: LedgerRow) -> bool:
        for existing in self.rows():
            if existing.key == row.key:
                if existing.status != row.status:
                    raise LedgerConflict(
                        f"arm {row.arm_id} is recorded as {existing.status}; "
                        f"a second row says {row.status}"
                    )
                return False
        self._append(self.root / "ledger.jsonl", row.model_dump_json())
        return True

    def event(self, name: str, detail: Mapping[str, JsonValue] | None = None) -> None:
        line = {"at": datetime.now(UTC).isoformat(), "event": name, **(detail or {})}
        self._append(self.root / "events.jsonl", json.dumps(line))

    def events(self) -> list[dict[str, JsonValue]]:
        path = self.root / "events.jsonl"
        if not path.exists():
            return []
        # A line written before a rename reads with the new names (`core.legacy.EVENT`).
        return [upgrade(EVENT, json.loads(line)) for line in self._lines(path)]

    def save_arm(self, arm: Arm) -> None:
        folder = self.root / "arms" / arm.id
        folder.mkdir(parents=True, exist_ok=True)
        self._atomic(folder / "arm.json", arm.model_dump_json(indent=1))
        self._atomic(folder / "patch.diff", arm.diff)

    def load_arm(self, arm_id: str) -> Arm:
        path = self.root / "arms" / arm_id / "arm.json"
        return Arm.model_validate_json(path.read_text("utf-8"))

    def save_session(self, epoch: int, arm_ids: Sequence[str], source: Path | None) -> None:
        if source is None or not source.is_file():
            return
        folders = [self.root / "proposals" / self._epoch_label(epoch)]
        folders += [self.root / "arms" / arm_id for arm_id in arm_ids]
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, folder / "session.jsonl")

    def outcomes(self) -> list[LateOutcome]:
        return self._read(self.root / "outcomes.jsonl", LateOutcome)

    def add_outcome(self, outcome: LateOutcome) -> bool:
        """Attach a late outcome to a cell, or to an arm, of a finished climb. No row is
        touched; a cell or arm the climb never ran, or a climb still running, is refused.
        False, with nothing written, when an outcome with its ``request_id`` is there."""
        state = self.load_state()
        if state.terminal is None:
            raise LedgerConflict(f"climb {state.climb_id} has not ended: no outcome is late yet")
        if outcome.arm_level:
            if outcome.arm_id not in {r.arm_id for r in self.rows()}:
                raise LedgerConflict(f"climb {state.climb_id} has no arm {outcome.arm_id}")
        elif outcome.key not in {r.key for r in self.case_results()}:
            raise LedgerConflict(
                f"climb {state.climb_id} has no cell {outcome.arm_id} "
                f"{outcome.case_id}#{outcome.trial}"
            )
        if outcome.request_id is not None and any(
            o.request_id == outcome.request_id for o in self.outcomes()
        ):
            return False
        self._append(self.root / "outcomes.jsonl", line(outcome))
        self.event("outcome", outcome.model_dump(mode="json", exclude=_unset_request(outcome)))
        return True

    def _output_path(self, key: CellKey) -> Path:
        return self.root / "outputs" / key[0] / key[1] / f"{key[2]}.txt"

    def save_output(self, key: CellKey, text: str) -> None:
        path = self._output_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._atomic(path, text)

    def load_output(self, key: CellKey) -> str | None:
        path = self._output_path(key)
        return path.read_text("utf-8") if path.is_file() else None

    def queued(self, route: str) -> list[QueueEntry]:
        return self._read(self.root / "queues" / f"{route}.jsonl", QueueEntry)

    def queue(self, entry: QueueEntry) -> bool:
        key = (entry.epoch, entry.stage, entry.case_id)
        if any((e.epoch, e.stage, e.case_id) == key for e in self.queued(entry.route)):
            return False
        self._append(self.root / "queues" / f"{entry.route}.jsonl", entry.model_dump_json())
        return True

    def rollouts(self) -> list[dict[str, JsonValue]]:
        path = self.root / "queues" / "train-rollouts.jsonl"
        return [json.loads(line) for line in self._lines(path)] if path.exists() else []

    def export_rollouts(self, records: Sequence[Mapping[str, JsonValue]]) -> int:
        def key(record: Mapping[str, JsonValue]) -> str:
            info = record.get("info")
            assert isinstance(info, dict)
            return json.dumps([info.get("case_id"), info.get("arm_id"), info.get("trial")])

        seen = {key(r) for r in self.rollouts()}
        new = 0
        for record in records:
            if key(record) not in seen:
                seen.add(key(record))
                self._append(self.root / "queues" / "train-rollouts.jsonl", json.dumps(record))
                new += 1
        return new

    def reservations(self) -> list[ReservationEntry]:
        return self._read(self.root / "reservations.jsonl", ReservationEntry)

    def lessons(self) -> list[LessonRecord]:
        return self._read(self.root / "lessons.jsonl", LessonRecord)

    def add_lesson(self, record: LessonRecord) -> None:
        self._append(self.root / "lessons.jsonl", record.model_dump_json())

    def journal(self, event: str, reservation: Reservation) -> None:
        entry = ReservationEntry.model_validate(
            {"event": event, "key": reservation.key, "amount": reservation.amount}
        )
        self._append(self.root / "reservations.jsonl", entry.model_dump_json())

    def _nested_path(self, key: CellKey) -> Path:
        return self.root / "nested" / key[0] / key[1] / f"{key[2]}.jsonl"

    def nested(self, key: CellKey) -> list[NestedRecord]:
        return self._read(self._nested_path(key), NestedRecord)

    def add_nested(self, key: CellKey, record: NestedRecord) -> None:
        path = self._nested_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._append(path, record.model_dump_json())

    def variant_dir(self, arm_id: str) -> Path:
        return self.root / "variants" / arm_id

    def handover_dir(self, epoch: int) -> Path:
        return self.root / "operator" / self._epoch_label(epoch)

    def _epoch_label(self, epoch: int) -> str:
        # ``round-<n>`` in a run directory declared before the rename (`Climb.id_scheme`).
        return self.load_climb().epoch_label(epoch) if self.exists() else f"epoch-{epoch}"

    def cell_dir(self, key: CellKey) -> Path:
        return self.root / "work" / key[0] / key[1] / str(key[2])

    def finish(self, terminal: Terminal) -> Terminal:
        state = self.load_state()
        if state.terminal is not None:
            raise TerminalAlreadyWritten(
                f"climb {state.climb_id} already ended as {state.terminal.kind}"
            )
        self.save_state(state.model_copy(update={"terminal": terminal}))
        self.event("terminal", terminal.model_dump(mode="json"))
        return terminal

    @staticmethod
    def _atomic(path: Path, text: str) -> None:
        atomic_write(path, text)

    @staticmethod
    def _lines(path: Path) -> list[str]:
        return whole_lines(path)

    def _read(self, path: Path, model: type[M]) -> list[M]:
        if not path.exists():
            return []
        return [model.model_validate_json(line) for line in self._lines(path)]

    @staticmethod
    def _append(path: Path, line: str) -> None:
        append_line(path, line)


def _unset_request(record: BaseModel) -> set[str]:
    return {"request_id"} if getattr(record, "request_id", None) is None else set()


def line(record: BaseModel) -> str:
    """A record as one JSON line; an operator's ``request_id`` that was not given is left
    out, so a line reads byte for byte as it did before the field existed."""
    return record.model_dump_json(exclude=_unset_request(record))


def atomic_write(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` in one step: written beside it, then renamed."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)


def whole_lines(path: Path) -> list[str]:
    """The whole lines of an append-only file. A process killed mid-write leaves a last line
    with no newline: it is not a record and is left out."""
    text = path.read_text("utf-8")
    lines = text.split("\n")
    return [line for line in lines[:-1] if line]


def append_line(path: Path, line: str) -> None:
    """Append one record to an append-only file, fsynced. A last line cut off by a kill is
    replaced, not continued."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        if size:
            handle.seek(size - 1)
            if handle.read(1) != b"\n":
                data = path.read_bytes()
                handle.truncate(data.rfind(b"\n") + 1)
        handle.write(line.encode("utf-8") + b"\n")
        handle.flush()
        os.fsync(handle.fileno())
