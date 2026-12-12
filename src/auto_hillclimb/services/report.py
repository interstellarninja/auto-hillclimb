"""The scoreboard, generated from the run directory alone."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import mean

import yaml

from auto_hillclimb.core.aggregate import aggregate_reward, single_run
from auto_hillclimb.core.carry import overall_verdict
from auto_hillclimb.core.routes import on_route, route_scores
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    CaseResult,
    Climb,
    ClimbState,
    LateOutcome,
    LedgerRow,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import (
    READ_THE_EVALUATION,
    harness_versions,
    operator_arms,
    versioned,
)

__all__ = [
    "calls_table",
    "compare_runs",
    "group_table",
    "paired_difference",
    "render_report",
    "report_document",
    "report_run",
    "run_table",
    "widened_to",
]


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


def _fact(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ",".join(str(item) for item in value) or "none"
    return str(value) if value != "" else "none"


def run_table(results: Sequence[CaseResult]) -> list[str]:
    """One line per run, with what the target observed about it (`CaseResult.facts`) as
    columns of their own, sorted by arm, split, case and trial. Empty when no run reported a
    fact."""
    names: list[str] = []
    for result in results:
        names += [name for name in result.facts if name not in names]
    if not names:
        return []
    # Cells land in the order they finish; the table reads in a fixed one: arm (as first
    # recorded), then split, case and trial.
    arms = list(dict.fromkeys(r.arm_id for r in results))
    splits = ("spike", "full", "held_out")
    results = sorted(
        results, key=lambda r: (arms.index(r.arm_id), splits.index(r.split), r.case_id, r.trial)
    )
    table = [
        [
            r.arm_id,
            r.case_id.rsplit("/", 1)[-1],
            str(r.trial),
            r.split,
            *[_fact(r.facts.get(name)) for name in names],
            f"{sum(1 for c in r.criteria if c.verdict == 'pass')}/{len(r.criteria)}",
            f"{r.cost_usd:.4f}",
            f"{r.wall_time_s:.0f}",
            r.status,
        ]
        for r in results
    ]
    header = ("arm", "case", "trial", "split", *names, "criteria", "cost $", "wall s", "status")
    return ["", "runs (what the target observed, one line per run):", *_table(header, table)]


def group_table(
    climb: Climb,
    groups: Mapping[str, str],
    arm_ids: Sequence[str],
    results: Sequence[CaseResult],
) -> list[str]:
    """Per group (`Climb.group_key`), each arm's score as the climb aggregates it, then its
    single-run rate (the mean over cells), over the development cells."""
    arms = list(dict.fromkeys(a for a in arm_ids if any(r.arm_id == a for r in results)))
    by_arm = {a: [r for r in results if r.arm_id == a] for a in arms}
    names = sorted(set(groups.values()))
    rows: list[list[str]] = []
    for name in [*names, "all"]:
        row = [name]
        for arm in arms:
            cells = [r for r in by_arm[arm] if name == "all" or groups.get(r.case_id) == name]
            row.append(
                f"{_number(aggregate_reward(cells, climb.aggregate), '.3f')} / "
                f"{_number(single_run(cells), '.3f')}"
            )
        rows.append(row)
    label = "pass^k" if climb.aggregate == "pass_hat_k" else "mean"
    return [
        "",
        f"by {climb.group_key} ({label} / single-run rate, development cells):",
        *_table(("group", *arms), rows),
    ]


def route_table(climb: Climb, arm_ids: Sequence[str], results: Sequence[CaseResult]) -> list[str]:
    """Each arm's score on each route, every route over its own cells. Never averaged across
    routes: the ``reward`` column above is the climb's own route alone."""
    routes = sorted({r.route for r in results})
    if len(routes) < 2:
        return []
    arms = list(dict.fromkeys(a for a in arm_ids if any(r.arm_id == a for r in results)))
    scores = {a: route_scores([r for r in results if r.arm_id == a], climb.aggregate) for a in arms}
    rows = [
        [
            route + (" (own)" if route == climb.route else " (floor)"),
            *(_number(scores[a].get(route), ".3f") for a in arms),
        ]
        for route in routes
    ]
    return [
        "",
        f"by route (development cells; never averaged: 'reward' is the {climb.route} route "
        "alone, and an arm below the incumbent on a floor is not eligible):",
        *_table(("route", *arms), rows),
    ]


#: The fact a target reports a run's model calls under (`adapters.common.trace`).
CALLS_FACT = "model_calls"


def _mean_calls(results: Sequence[CaseResult], arm_id: str) -> float | None:
    calls: list[float] = []
    for r in results:
        value = r.facts.get(CALLS_FACT)
        if r.arm_id != arm_id or r.status != "scored" or isinstance(value, bool):
            continue
        if isinstance(value, int | float):
            calls.append(float(value))
    return mean(calls) if calls else None


def calls_table(
    adds_calls: Sequence[str], rows: Sequence[LedgerRow], results: Sequence[CaseResult]
) -> list[str]:
    """Each selected arm's lead over the base per model call it added: shown when the climb
    opens a component whose cost class says it can add calls. Read on the ``model_calls``
    fact of the scored development cells; empty when there is nothing to show."""
    selected = [r.arm_id for r in rows if r.selected and r.stage not in ("finalise", "carry_over")]
    base = _mean_calls(results, BASE_ARM_ID)
    if not adds_calls or not selected:
        return []
    table: list[list[str]] = []
    for arm_id in dict.fromkeys(selected):
        paired = paired_difference(results, arm_id, BASE_ARM_ID)
        calls = _mean_calls(results, arm_id)
        added = None if calls is None or base is None else calls - base
        per = "-" if paired is None or added is None or added <= 0 else f"{paired[0] / added:+.4f}"
        table.append(
            [
                arm_id,
                "-" if paired is None else f"{paired[0]:+.4f}",
                _number(calls, ".2f"),
                "-" if added is None else f"{added:+.2f}",
                per,
            ]
        )
    return [
        "",
        f"calls per cell ({', '.join(adds_calls)} can add model calls; base "
        f"{_number(base, '.2f')}):",
        *_table(("arm", "vs base", "calls", "added", "lead per added call"), table),
    ]


def render_report(
    climb: Climb,
    state: ClimbState,
    rows: Sequence[LedgerRow],
    results: Sequence[CaseResult],
    outcomes: Sequence[LateOutcome] = (),
    lost_usd: float = 0.0,
    adds_calls: Sequence[str] = (),
    widened: Sequence[str] = (),
) -> str:
    """``lost_usd``: what calls in flight when a process died were charged
    (``reservations.jsonl``). ``adds_calls``: the opened components whose cost class says
    they can add model calls (the ``components`` event). ``widened``: the climbs widened
    from this one, as `widened_to` lists them."""
    agent = sum(r.agent_cost_usd for r in results)
    judge = sum(r.judge_cost_usd for r in results)
    proposer = sum(p.cost_usd for p in state.proposals)
    classifier = sum(c.cost_usd for c in state.classifications)
    extra = (f", classifier ${classifier:.4f}" if classifier else "") + (
        f", lost in flight ${lost_usd:.4f}" if lost_usd else ""
    )
    terminal = state.terminal
    by_operator = operator_arms(rows)
    versions = harness_versions(state)
    winner = terminal.winner_id if terminal else None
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
        f"winner     {versioned(winner, versions) if winner else 'none'}",
        *(
            [
                f"leader     {versioned(terminal.leader_id, versions)}   (promoted by an epoch, "
                "not confirmed: not a winner)"
            ]
            if terminal is not None and terminal.leader_id
            else []
        ),
        *(
            ["versions   " + ", ".join(versioned(arm, versions) for arm in versions)]
            if len(versions) > 1
            else []
        ),
        *(
            [
                f"widened    from {climb.widened_from.climb} {climb.widened_from.arm_id} on "
                f"{len(climb.widened_from.case_ids)} case(s), to "
                + (f"{len(climb.case_ids)} case(s)" if climb.case_ids else "every case")
            ]
            if climb.widened_from is not None
            else []
        ),
        *([f"widened    to {', '.join(widened)}"] if widened else []),
        f"noise      {_number(state.noise_reading)}   (case-by-case, base vs base-repeat)"
        if climb.noise_reading == "repeat"
        else "noise      not measured   (the base arm was scored once; no arm can be selected)",
        *(
            [
                f"verifier   {climb.verifier}   (the keep rule adds "
                f"{climb.verifier_margin():.4f} to the noise reading and the minimum effect)"
            ]
            if climb.verifier
            else []
        ),
        *(
            [
                f"win rule   {climb.win_rule}; thresholds "
                + ", ".join(
                    f"{t.metric} {t.op} {t.value:g}{' (hard)' if t.hard else ''}"
                    for t in climb.thresholds
                )
            ]
            if climb.thresholds or climb.win_rule != "beat_incumbent"
            else []
        ),
        f"spend      ${agent + judge + proposer + classifier + lost_usd:.4f} of "
        f"${climb.budget.cap_usd:.2f}"
        f"   (agent ${agent:.4f}, judge ${judge:.4f}, proposer ${proposer:.4f}{extra})",
        *(
            [
                f"origin     operator: {', '.join(by_operator)}; {READ_THE_EVALUATION}, so a "
                "winner from them is released only after a held-out confirmation; the "
                "operator's own work is outside the meter and nothing was charged for it"
            ]
            if by_operator
            else []
        ),
        *(
            [
                f"cases      set {climb.case_set_hash(climb.benchmark_hash)[:12]}, "
                f"benchmark {climb.benchmark_hash[:12]} less the quarantined: "
                + "; ".join(f"{case} ({why})" for case, why in sorted(climb.quarantine.items()))
            ]
            if climb.quarantine
            else []
        ),
        "",
    ]
    held_out = {r.arm_id for r in rows if r.stage == "finalise"}
    # A carry-over cell is the base or the winner on another model: not part of the race.
    development = [r for r in results if r.split != "held_out" and "@" not in r.arm_id]
    own = list(on_route(development, climb.route))
    table: list[list[str]] = []
    # The column is there only when a target checked an arm of its own accord.
    checked = any(row.checks for row in rows)
    for row in rows:
        if row.stage in ("finalise", "carry_over"):
            continue
        paired = paired_difference(own, row.arm_id, BASE_ARM_ID)
        table.append(
            [
                row.arm_id,
                row.parent_id or "-",
                str(row.epoch),
                row.stage,
                row.status + ("*" if row.selected else ""),
                str(row.cells),
                _number(row.mean_reward),
                "-" if paired is None or row.arm_id == BASE_ARM_ID else f"{paired[0]:+.4f}",
                f"{row.criteria_passed}/{row.criteria_total}",
                f"{row.cost_usd:.4f}",
                *([row.checks or "-"] if checked else []),
                ("[operator] " if row.origin == "operator" else "") + (row.reason or row.changes),
            ]
        )
    lines += _table(
        (
            "arm",
            "parent",
            "epoch",
            "stage",
            "status",
            "cells",
            "reward",
            "vs base",
            "criteria",
            "cost $",
            *(["checks"] if checked else []),
            "note",
        ),
        table,
    )
    lines += ["", "* promoted: the epoch's winner, the next harness. 'vs base' is the paired"]
    lines += ["  difference in reward over the cells both arms scored."]
    for selection in state.selections:
        lines += ["", f"epoch {selection.epoch}: {selection.reason}"]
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
    lines += calls_table(adds_calls, rows, own)
    if state.groups:
        lines += group_table(climb, state.groups, [r.arm_id for r in rows], development)
    lines += route_table(climb, [r.arm_id for r in rows], development)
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
    if state.carry_over:
        verdict, why = overall_verdict(state.carry_over)
        lines += ["", f"carry-over: {verdict} ({why})"]
        lines += _table(
            ("model", "base", "winner", "lead", "verdict", "note"),
            [
                [
                    r.model,
                    _number(r.base_reward),
                    _number(r.winner_reward),
                    "-" if r.lead is None else f"{r.lead:+.4f}",
                    r.verdict,
                    r.reason,
                ]
                for r in state.carry_over
            ],
        )
    if outcomes:
        by_key = {r.key: r for r in results}
        lines += ["", "late outcomes (after the climb; the rows above are unchanged):"]
        lines += _table(
            ("arm", "case", "trial", "reward", "late", "source", "at", "note"),
            [
                [
                    o.arm_id,
                    o.case_id or "(arm)",
                    "" if o.trial is None else str(o.trial),
                    ""
                    if o.arm_level
                    else _number(by_key[o.key].reward if o.key in by_key else None),
                    f"{o.reward:.4f}"
                    + (" reverted" if o.reverted else "")
                    + (" cleared" if o.cleared else ""),
                    o.source,
                    o.at,
                    o.note,
                ]
                for o in outcomes
            ],
        )
    lines += run_table(results)
    return "\n".join(lines) + "\n"


def report_run(run_dir: Path) -> str:
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise FileNotFoundError(f"{run_dir} is not a run directory: it has no climb.json")
    return render_report(
        ledger.load_climb(),
        ledger.load_state(),
        ledger.rows(),
        ledger.case_results(),
        ledger.outcomes(),
        sum(e.amount for e in ledger.reservations() if e.event == "lost"),
        _adds_calls(ledger),
        widened_to(run_dir),
    )


def widened_to(run_dir: Path) -> list[str]:
    """The climbs widened from the one in ``run_dir``: each run directory beside it whose
    declaration names it (``widened_from``), then each child ``widen`` wrote under it that
    has not been run there, marked ``(declared)``."""
    climb_id = FileLedger(run_dir).load_climb().id
    found: list[str] = []
    for sibling in sorted(p for p in run_dir.parent.iterdir() if p != run_dir):
        try:
            body = json.loads((sibling / "climb.json").read_text("utf-8"))
        except (OSError, ValueError):
            continue
        source = body.get("widened_from") if isinstance(body, dict) else None
        if isinstance(source, dict) and source.get("climb") == climb_id:
            found.append(str(body["id"]))
    declared = []
    for path in sorted((run_dir / "widen").glob("*/climb.yaml")):
        child = str((yaml.safe_load(path.read_text("utf-8")) or {}).get("id", path.parent.name))
        if child not in found:
            declared.append(f"{child} (declared)")
    return found + declared


def _adds_calls(ledger: FileLedger) -> tuple[str, ...]:
    """The opened components that can add model calls, from the last ``components`` event."""
    opened: list[str] = []
    for event in ledger.events():
        listed = event.get("opened")
        if event.get("event") == "components" and isinstance(listed, list):
            opened = [
                str(c["name"])
                for c in listed
                if isinstance(c, dict) and c.get("cost_class") == "adds_calls"
            ]
    return tuple(opened)


def report_document(run_dir: Path) -> dict[str, object]:
    """What the scoreboard is made from, as one JSON-ready mapping (``report --json``): the
    declaration, the state, one ledger row per attempt, the late outcomes and the spend by
    role against the cap. Each cell is left out; ``cases.jsonl`` holds them."""
    ledger = FileLedger(run_dir)
    if not ledger.exists():
        raise FileNotFoundError(f"{run_dir} is not a run directory: it has no climb.json")
    climb, state, results = ledger.load_climb(), ledger.load_state(), ledger.case_results()
    spend = {
        "agent_usd": sum(r.agent_cost_usd for r in results),
        "judge_usd": sum(r.judge_cost_usd for r in results),
        "proposer_usd": sum(p.cost_usd for p in state.proposals),
        "classifier_usd": sum(c.cost_usd for c in state.classifications),
        "lost_usd": sum(e.amount for e in ledger.reservations() if e.event == "lost"),
    }
    return {
        "run_dir": str(run_dir),
        "climb": climb.model_dump(mode="json"),
        "state": state.model_dump(mode="json"),
        "attempts": [row.model_dump(mode="json") for row in ledger.rows()],
        "outcomes": [o.model_dump(mode="json") for o in ledger.outcomes()],
        "operator_arms": operator_arms(ledger.rows()),
        "versions": [
            {"version": version, "arm_id": arm} for arm, version in harness_versions(state).items()
        ],
        "spend": {
            **{k: round(float(v), 6) for k, v in spend.items()},
            "total_usd": round(float(sum(spend.values())), 6),
            "cap_usd": climb.budget.cap_usd,
        },
    }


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
        noise = "not measured" if state.noise_reading is None else f"{state.noise_reading:.4f}"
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
