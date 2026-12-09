"""Capture: chosen cells of a recorded climb as trace lines, for a person to review and
`import-traces` to freeze into the next climb's case set.

    <run>/cases.jsonl + outputs/ + the benchmark's cases ─▶ one line per chosen cell:
        {id, prompt, context?, completion, outcome, provenance: recorded, target?,
         metadata: {source_run, source_arm, source_trial, source_case, failed_criteria,
                    the case's own metadata}}

The line is the trace importer's shape (`services.traces`), so the reviewed file is imported
as it is. Nothing in the run directory is written. A cell is chosen by its key; with none
chosen, every scored cell whose reward is below one is. An unscored cell (crashed, timed out,
inconclusive) has no outcome and is refused: it says nothing about the case.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import JsonValue

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.routing import failed, failed_criteria
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseResult, CellKey
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["capture_lines", "write_capture"]

#: Metadata keys a captured line sets itself; a case's own key of the same name is replaced.
_SOURCE_KEYS = ("source_run", "source_case", "source_arm", "source_trial", "failed_criteria")


def _chosen(cells: Sequence[CaseResult], keys: Sequence[CellKey]) -> list[CaseResult]:
    if not keys:
        return [c for c in cells if failed(c)]
    by_key = {c.key: c for c in cells}
    missing = [k for k in keys if k not in by_key]
    if missing:
        raise ClimbRefused(
            "the climb has no cell " + ", ".join(f"{a}:{c}:{t}" for a, c, t in missing)
        )
    chosen = [by_key[k] for k in keys]
    unscored = [c for c in chosen if c.status != "scored" or c.reward is None]
    if unscored:
        raise ClimbRefused(
            "a cell with no reward says nothing about its case: "
            + ", ".join(f"{c.arm_id}:{c.case_id}:{c.trial} {c.status}" for c in unscored)
        )
    return chosen


def capture_lines(
    run_dir: Path, cases: Mapping[str, Case], keys: Sequence[CellKey] = ()
) -> list[dict[str, JsonValue]]:
    """One trace line per chosen cell of the climb recorded in ``run_dir``. ``cases``: the
    climb's benchmark cases by id, for each case's prompt, context and metadata."""
    ledger = FileLedger(run_dir)
    climb_id = ledger.load_climb().id
    lines: list[dict[str, JsonValue]] = []
    for cell in _chosen(ledger.case_results(), keys):
        case = cases.get(cell.case_id)
        if case is None:
            raise ClimbRefused(f"the benchmark has no case {cell.case_id} any more")
        own = {k: v for k, v in case.metadata.items() if k not in _SOURCE_KEYS}
        target = own.pop("target", None)
        own.pop("provenance", None)
        metadata: dict[str, JsonValue] = {
            **own,
            "source_run": climb_id,
            "source_case": cell.case_id,
            "source_arm": cell.arm_id,
            "source_trial": cell.trial,
            "failed_criteria": list(failed_criteria(cell)),
        }
        line: dict[str, JsonValue] = {
            "id": f"{climb_id}.{cell.case_id}.{cell.arm_id}.{cell.trial}",
            "prompt": case.prompt,
            "completion": ledger.load_output(cell.key) or "",
            "outcome": cell.reward,
            "provenance": "recorded",
            "metadata": metadata,
        }
        if case.context is not None:
            line["context"] = case.context
        if isinstance(target, dict):
            line["target"] = target
        lines.append(line)
    return lines


def write_capture(lines: Sequence[Mapping[str, JsonValue]], out: Path) -> int:
    """Write the lines to ``out``, which must not exist: a capture is reviewed as written."""
    if out.exists():
        raise ClimbRefused(f"{out} exists; a capture is written once, to a new file")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(json.dumps(line) + "\n" for line in lines), "utf-8")
    os.replace(tmp, out)
    return len(lines)
