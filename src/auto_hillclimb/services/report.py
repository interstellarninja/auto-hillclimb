"""The scoreboard, generated from the run directory alone."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from statistics import mean

from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    CaseResult,
    Climb,
    ClimbState,
    LedgerRow,
)
from auto_hillclimb.services.ledger import FileLedger

__all__ = ["compare_runs", "paired_difference", "render_report", "report_run"]


def paired_difference(
    results: Sequence[CaseResult], arm: str, baseline: str
) -> tuple[float, int] | None:
    """Mean of (arm - baseline) reward over the (case, trial) cells both scored, and how
    many: the only fair comparison, since a case's difficulty is the same for both."""
    by = {r.key: r.reward for r in results if r.reward is not None}
    diffs = [
        reward - by[(baseline, case, trial)]
        for (owner, case, trial), reward in by.items()
        if owner == arm and (baseline, case, trial) in by
    ]
    return (mean(diffs), len(diffs)) if diffs else None


def _number(value: float | None, spec: str = ".4f") -> str:
    return "-" if value is None else format(value, spec)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in (header, *rows)) for i in range(len(header))]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in (header, *rows)
    ]


def render_report(
    climb: Climb, state: ClimbState, rows: Sequence[LedgerRow], results: Sequence[CaseResult]
) -> str:
    agent = sum(r.agent_cost_usd for r in results)
    judge = sum(r.judge_cost_usd for r in results)
    proposer = sum(p.cost_usd for p in state.proposals)
    terminal = state.terminal
    lines = [
        f"climb      {climb.id}",
        f"target     {climb.target}   benchmark {climb.benchmark}   route {climb.route}"
        f"   reward {climb.reward_id}   topology {climb.topology}",
        "terminal   "
        + (
            "none yet (the climb can be resumed)"
            if terminal is None
            else f"{terminal.kind}: {terminal.reason}"
        ),
        f"winner     {(terminal.winner_id if terminal else None) or 'none'}",
        f"noise      {_number(state.noise_floor)}   (|base - base-repeat| on the full stage)"
        if climb.noise_reading == "repeat"
        else "noise      not measured   (the base arm was scored once; no arm can be selected)",
        f"spend      ${agent + judge + proposer:.4f} of ${climb.budget.cap_usd:.2f}"
        f"   (agent ${agent:.4f}, judge ${judge:.4f}, proposer ${proposer:.4f})",
        "",
    ]
    held_out = {r.arm_id for r in rows if r.stage == "finalise"}
    development = [r for r in results if r.split != "held_out"]
    table: list[list[str]] = []
    for row in rows:
        if row.stage == "finalise":
            continue
        paired = paired_difference(development, row.arm_id, BASE_ARM_ID)
        table.append(
            [
                row.arm_id,
                row.parent_id or "-",
                str(row.round),
                row.stage,
                row.status + ("*" if row.selected else ""),
                str(row.cells),
                _number(row.mean_reward),
                "-" if paired is None or row.arm_id == BASE_ARM_ID else f"{paired[0]:+.4f}",
                f"{row.criteria_passed}/{row.criteria_total}",
                f"{row.cost_usd:.4f}",
                row.reason or row.changes,
            ]
        )
    lines += _table(
        (
            "arm",
            "parent",
            "round",
            "stage",
            "status",
            "cells",
            "reward",
            "vs base",
            "criteria",
            "cost $",
            "note",
        ),
        table,
    )
    lines += ["", "* selected as the round's winner. 'vs base' is the paired difference in"]
    lines += ["  reward over the cells both arms scored."]
    for selection in state.selections:
        lines += ["", f"round {selection.round}: {selection.reason}"]
        lines += _table(
            ("arm", "lead", "reward 95%", "pass rate 95%", "McNemar p", "note"),
            [
                [
                    s.arm_id,
                    "-" if s.lead is None else f"{s.lead:+.4f}",
                    f"{_number(s.reward_low, '.3f')}..{_number(s.reward_high, '.3f')}",
                    f"{s.pass_rate_low:.3f}..{s.pass_rate_high:.3f}",
                    _number(s.mcnemar_p, ".3f"),
                    s.note,
                ]
                for s in selection.standings
            ],
        )
    if held_out:
        lines += ["", "held-out set (scored once, at finalise):"]
        lines += _table(
            ("arm", "reward", "criteria", "status"),
            [
                [
                    r.arm_id,
                    _number(r.mean_reward),
                    f"{r.criteria_passed}/{r.criteria_total}",
                    r.status,
                ]
                for r in rows
                if r.stage == "finalise"
            ],
        )
    return "\n".join(lines) + "\n"


def report_run(run_dir: Path) -> str:
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise FileNotFoundError(f"{run_dir} is not a run directory: it has no climb.json")
    return render_report(
        ledger.load_climb(), ledger.load_state(), ledger.rows(), ledger.case_results()
    )


def compare_runs(run_dirs: Sequence[Path]) -> str:
    """Several run directories side by side: one line per arm that reached a stage, with the
    criteria it passed, what it cost and how long it ran. Nothing is ranked: runs on
    different harnesses share a task and a judge, not a noise reading."""
    table: list[list[str]] = []
    notes: list[str] = []
    for run_dir in run_dirs:
        ledger = FileLedger(run_dir)
        if not ledger.exists():
            raise FileNotFoundError(f"{run_dir} is not a run directory: it has no climb.json")
        climb, state = ledger.load_climb(), ledger.load_state()
        results = ledger.case_results()
        for row in ledger.rows():
            if row.kind == "proposer" or row.stage == "finalise":
                continue
            cells = [r for r in results if r.arm_id == row.arm_id and r.split != "held_out"]
            agent = sum(r.agent_cost_usd for r in cells)
            judge = sum(r.judge_cost_usd for r in cells)
            table.append(
                [
                    climb.target,
                    climb.id,
                    row.arm_id,
                    row.status,
                    f"{row.criteria_passed}/{row.criteria_total}",
                    _number(row.mean_reward),
                    f"{agent:.4f}",
                    f"{judge:.4f}",
                    f"{row.wall_time_s:.0f}",
                    row.reason or row.changes,
                ]
            )
        noise = "not measured" if state.noise_floor is None else f"{state.noise_floor:.4f}"
        proposer = sum(p.cost_usd for p in state.proposals)
        spent = sum(r.cost_usd for r in results) + proposer
        notes.append(
            f"{climb.id}: target {climb.target}, noise {noise}, spend ${spent:.4f} of "
            f"${climb.budget.cap_usd:.2f}, terminal "
            + (state.terminal.kind if state.terminal else "none yet")
        )
    header = (
        "target",
        "climb",
        "arm",
        "status",
        "criteria",
        "reward",
        "agent $",
        "judge $",
        "wall s",
        "note",
    )
    lines = [*_table(header, table), "", *notes]
    lines += ["", "One line per arm. The runs share a task and a judge, not a noise reading:"]
    lines += ["a difference between targets here is a reading, not a result."]
    return "\n".join(lines) + "\n"
