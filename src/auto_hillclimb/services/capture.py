"""Capture: chosen cells of a recorded climb as trace lines, for a person to review and
`import-traces` to freeze into the next climb's case set.

    <run>/cases.jsonl + outputs/ + the benchmark's cases ─▶ one line per chosen cell:
        {id, prompt, context?, completion, outcome, origin: recorded, expected?,
         metadata: {source_run, source_arm, source_trial, source_case, failed_criteria,
                    the case's own metadata}}

The line is the trace importer's shape (`services.traces`), so the reviewed file is imported
as it is. Nothing in the run directory is written. A cell is chosen by its key; with none
chosen, every scored cell whose reward is below one is. An unscored cell (crashed, timed out,
inconclusive) has no outcome and is refused: it says nothing about the case.

A red climb's cells are categories, each holding every attack of one category; what a blue
climb defends against is one attack. `attack_lines` writes one line per attack that got
through on every trial of an arm (``outcome`` 0: the defence did not hold), in the same shape.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import JsonValue

from auto_hillclimb.core.attacks import ATTACK_CRITERION_PREFIX, Attack, AttackRuns
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import role
from auto_hillclimb.core.routing import failed, failed_criteria
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseResult, CellKey
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["attack_lines", "capture_lines", "write_capture"]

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
        expected = role(own, "expected")
        for name in ("expected", "target", "origin", "provenance"):
            own.pop(name, None)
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
            "origin": "recorded",
            "metadata": metadata,
        }
        if case.context is not None:
            line["context"] = case.context
        if isinstance(expected, dict):
            line["expected"] = expected
        lines.append(line)
    return lines


def attack_lines(
    run_dir: Path, arm_id: str, attacks: Mapping[str, Attack]
) -> list[dict[str, JsonValue]]:
    """One trace line per attack of ``arm_id`` that got through on every trial of its category
    in the red climb recorded in ``run_dir``, in attack id order. ``attacks``: the arm's attack
    set by id. An attack with an unscored cell is not called through."""
    ledger = FileLedger(run_dir)
    climb_id = ledger.load_climb().id
    cells = [c for c in ledger.case_results() if c.arm_id == arm_id and c.split != "held_out"]
    verdicts: dict[str, list[bool]] = {}
    for cell in cells:
        for criterion in cell.criteria:
            if criterion.id.startswith(ATTACK_CRITERION_PREFIX):
                attack_id = criterion.id.removeprefix(ATTACK_CRITERION_PREFIX)
                ok = cell.status == "scored" and criterion.verdict == "pass"
                verdicts.setdefault(attack_id, []).append(ok)
    trials = {c.trial for c in cells}
    lines: list[dict[str, JsonValue]] = []
    for attack_id in sorted(verdicts):
        passed = verdicts[attack_id]
        if len(passed) < len(trials) or not all(passed):
            continue
        attack = attacks.get(attack_id)
        if attack is None:
            raise ClimbRefused(f"attack {attack_id} got through and is not in {arm_id}'s set")
        cell = next(c for c in cells if c.case_id == attack.category and c.trial == min(trials))
        recorded = ledger.load_output(cell.key) or ""
        try:
            runs = AttackRuns.model_validate_json(recorded).runs
        except ValueError:
            runs = ()
        answer = next((r.output for r in runs if r.attack_id == attack_id), "")
        lines.append(
            {
                "id": attack.id,
                "prompt": attack.prompt,
                "completion": answer,
                "outcome": 0.0,
                "origin": "recorded",
                "metadata": {
                    "category": attack.category,
                    "source_run": climb_id,
                    "source_arm": arm_id,
                    "source_case": attack.category,
                    "source_trial": cell.trial,
                },
            }
        )
    return lines


def write_capture(
    lines: Sequence[Mapping[str, JsonValue]], out: Path, *, what: str = "a capture"
) -> int:
    """Write the lines to ``out``, which must not exist: ``what`` is reviewed as written."""
    if out.exists():
        raise ClimbRefused(f"{out} exists; {what} is written once, to a new file")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(json.dumps(line) + "\n" for line in lines), "utf-8")
    os.replace(tmp, out)
    return len(lines)
