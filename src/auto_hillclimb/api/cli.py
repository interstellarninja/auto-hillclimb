"""The ``auto-hillclimb`` command.

auto-hillclimb run <climb.yaml> [--runs-dir runs] [--max-cells N]
                                                     run or resume a climb; with --max-cells,
                                                     pause after N new cells (no terminal)
        [--review]                                   pause once a round's arms are built and
                                                     before any is run, to read their diffs
        [--refuse ARM=REASON ...]                    refuse an arm after reading its diff
        [--last-round N]                             end the climb after round N
auto-hillclimb halt <runs_root> --reason TEXT | --clear
                                                     stop every new climb under a folder until
                                                     a person clears it
auto-hillclimb window <runs_root> --usd X --days D   the most the climbs declared there in D
                                                     days may be capped at together
auto-hillclimb report <run_dir>                      print the scoreboard again
auto-hillclimb report --compare <run_dir> <run_dir>  several runs side by side, one line per arm
auto-hillclimb replay <run_dir> ...                  recompute a climb's decisions from its
                                                     ledger under the rule it was run with and
                                                     the rule of today; no inference
        [--verifier CLASS]                           how the reward was verified, for climbs
                                                     that declared none
        [--declare FILE]                             thresholds and goal the current rule
                                                     reads as declared
auto-hillclimb route <run_dir>                       how a climb's failed cases route (harness,
                                                     context, case_defect, train) before each
                                                     proposer call and at the end; no inference
auto-hillclimb priors <runs_root> [--out FILE]       what the climbs under a folder tried,
                                                     kept and lost; no inference
auto-hillclimb outcome <run_dir> --arm A [--case C --trial T] --reward R --source S [--at ISO]
        [--reverted] [--clears]                      attach what became of a cell, or of an
                                                     arm (no --case), after the climb; no row
                                                     is changed
auto-hillclimb promotion <run_dir> [<earlier_run_dir> ...]
                                                     what became of the winner's lineage: clear
                                                     or blocked (exit 5); no inference
auto-hillclimb import-traces <traces.jsonl> <out_dir>  deployed-agent traces with outcomes as a
                                                     frozen case set, with its hash
auto-hillclimb capture <run_dir> <out.jsonl> [--cell ARM:CASE:TRIAL ...]
                                                     chosen cells (default: every failed one)
                                                     as trace lines for import-traces
auto-hillclimb bench fetch lab --tasks <area>/<task> ...   fetch LAB tasks at a pinned tag
auto-hillclimb bench score lab --task T --run-dir D        judge one stored run under a cap
auto-hillclimb bench fetch terminal-bench                  Terminal-Bench 2 at its pinned commit
auto-hillclimb bench check terminal-bench --tasks T ...    mark each task's own solution and an
                                                           untouched container, with no agent
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from auto_hillclimb.adapters.benchmarks.lab.factory import DEFAULT_JUDGE_MODEL
from auto_hillclimb.adapters.benchmarks.lab.fetch import DEFAULT_TAG
from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import DEFAULT_COMMIT
from auto_hillclimb.api.bench import (
    check_terminal_bench,
    fetch_lab,
    fetch_terminal_bench,
    score_lab,
)
from auto_hillclimb.api.compose import compose, compose_benchmark, load_climb
from auto_hillclimb.core.carry import carry_over_estimate
from auto_hillclimb.core.errors import AutoHillclimbError, ClimbPaused, ClimbRefused
from auto_hillclimb.core.ports import BenchmarkAdapter
from auto_hillclimb.core.types import DEFAULT_VERIFIER_MARGINS, Climb, LateOutcome
from auto_hillclimb.modes.replay import render_replay, render_routing, replay_run, route_run
from auto_hillclimb.modes.workflow import run_workflow
from auto_hillclimb.services.capture import capture_lines, write_capture
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.priors import read_priors, render_priors
from auto_hillclimb.services.promotion import promotion_check, render_promotion
from auto_hillclimb.services.report import compare_runs, report_run
from auto_hillclimb.services.standing import (
    SpendWindow,
    check_new_climb,
    clear_halt,
    climb_lock,
    halt,
    set_window,
)
from auto_hillclimb.services.traces import import_traces

__all__ = ["main"]


def _refusals(pairs: Sequence[str]) -> dict[str, str]:
    refusals: dict[str, str] = {}
    for pair in pairs:
        arm, _, reason = pair.partition("=")
        if not arm.strip() or not reason.strip():
            raise ClimbRefused(f"--refuse takes ARM=REASON, not {pair!r}")
        refusals[arm.strip()] = reason.strip()
    return refusals


def _cells(given: Sequence[str]) -> list[tuple[str, str, int]]:
    cells: list[tuple[str, str, int]] = []
    for text in given:
        arm, case, trial = [*text.split(":"), "", "", ""][:3]
        if not arm or not case or not trial.isdigit() or text.count(":") != 2:
            raise ClimbRefused(f"--cell takes ARM:CASE:TRIAL, not {text!r}")
        cells.append((arm, case, int(trial)))
    return cells


def _carry_plan(climb: Climb, benchmark: BenchmarkAdapter) -> str:
    """What the carry-over stage would cost if a winner is kept, printed before the climb."""
    assert climb.carry_over is not None
    wanted = set(climb.case_ids)
    split = climb.carry_over.split
    cases = [
        c
        for c in benchmark.cases(split)
        if (not wanted or c.id in wanted) and c.id not in climb.quarantine
    ]
    estimate = carry_over_estimate(climb, len(cases))
    return (
        f"carry-over plan: ${sum(estimate.values()):.4f} if a winner is kept ("
        f"2 arms x {len(cases)} cases x {climb.budget.trials} trial(s) x cell estimate; "
        + ", ".join(f"{label} ${usd:.4f}" for label, usd in estimate.items())
        + ")"
    )


def _run(
    declaration: Path,
    runs_dir: Path,
    max_cells: int | None,
    *,
    review: bool = False,
    refuse: Sequence[str] = (),
    last_round: int | None = None,
) -> int:
    climb = load_climb(declaration)
    run_dir = runs_dir / climb.id
    if not FileLedger(run_dir).exists():
        # A halt flag or a spend window under the runs folder refuses a new climb before
        # anything is built or written.
        check_new_climb(runs_dir, climb)
    built = compose(climb)
    if climb.carry_over is not None:
        sys.stdout.write(_carry_plan(climb, built.benchmark) + "\n")
    paused: ClimbPaused | None = None
    kind = ""
    try:
        with climb_lock(runs_dir, climb):
            terminal = asyncio.run(
                run_workflow(
                    climb,
                    run_dir=run_dir,
                    target=built.target,
                    benchmark=built.benchmark,
                    proposer=built.proposer,
                    meter=built.meter,
                    max_new_cells=max_cells,
                    review=review,
                    owner_refusals=_refusals(refuse),
                    last_round=last_round,
                    classifier=built.classifier,
                    carry_targets=built.carry_targets,
                )
            )
        kind = terminal.kind
    except ClimbPaused as exc:
        paused = exc
    sys.stdout.write(report_run(run_dir))
    if paused is not None:
        sys.stdout.write(f"\n{paused}; run again to resume\n")
    sys.stdout.write(f"\nrun directory: {run_dir}\n")
    return 0 if paused is not None or kind == "reported" else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="auto-hillclimb")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run or resume the climb a YAML file declares")
    run.add_argument("climb", type=Path)
    run.add_argument("--runs-dir", type=Path, default=Path("runs"))
    run.add_argument(
        "--max-cells",
        type=int,
        default=None,
        metavar="N",
        help="pause, with no terminal, once N new cells have run; the next run resumes",
    )
    run.add_argument(
        "--review",
        action="store_true",
        help="pause, with no terminal, once a round's arms are built and before any is run",
    )
    run.add_argument(
        "--refuse",
        action="append",
        default=[],
        metavar="ARM=REASON",
        help="refuse this arm, with the reason, after reading its diff; kept for later runs",
    )
    run.add_argument(
        "--last-round",
        type=int,
        default=None,
        metavar="N",
        help="end the climb after round N though more rounds were declared",
    )
    stop = commands.add_parser(
        "halt", help="stop every new climb under a runs folder until a person clears it"
    )
    stop.add_argument("runs_root", type=Path)
    which = stop.add_mutually_exclusive_group(required=True)
    which.add_argument("--reason", default=None, help="why; kept in the flag")
    which.add_argument("--clear", action="store_true", help="a person clears the flag")
    window = commands.add_parser(
        "window", help="the most the climbs declared under a runs folder may be capped at"
    )
    window.add_argument("runs_root", type=Path)
    window.add_argument("--usd", type=float, required=True)
    window.add_argument("--days", type=float, required=True)
    report = commands.add_parser("report", help="print the scoreboard of a run directory")
    report.add_argument("run_dir", type=Path, nargs="?")
    report.add_argument(
        "--compare",
        type=Path,
        nargs="+",
        default=None,
        metavar="RUN_DIR",
        help="print these run directories side by side instead: one line per arm",
    )
    replay = commands.add_parser(
        "replay", help="recompute recorded climbs' decisions under the current rule, no inference"
    )
    replay.add_argument("run_dirs", type=Path, nargs="+", metavar="RUN_DIR")
    replay.add_argument(
        "--verifier",
        choices=sorted(DEFAULT_VERIFIER_MARGINS),
        default=None,
        help="how the rewards were verified, for climbs that declared none",
    )
    replay.add_argument(
        "--declare",
        type=Path,
        default=None,
        help="a YAML mapping of climb fields (thresholds, goal) the current rule reads as declared",
    )
    route = commands.add_parser(
        "route", help="how a recorded climb's failed cases route, with no inference"
    )
    route.add_argument("run_dir", type=Path)
    priors = commands.add_parser(
        "priors", help="what the climbs under a folder tried, kept and lost, with no inference"
    )
    priors.add_argument("runs_root", type=Path)
    priors.add_argument("--out", type=Path, default=None, help="write the text here")
    late = commands.add_parser("outcome", help="attach a late outcome to a recorded cell")
    late.add_argument("run_dir", type=Path)
    late.add_argument("--arm", required=True)
    late.add_argument("--case", default=None, help="the cell's case; leave out for the arm")
    late.add_argument("--trial", type=int, default=None)
    late.add_argument("--reward", type=float, required=True)
    late.add_argument("--source", required=True)
    late.add_argument("--at", default=None, help="ISO 8601; default now, in UTC")
    late.add_argument("--note", default="")
    late.add_argument(
        "--reverted", action="store_true", help="the arm's change was taken back out (arm only)"
    )
    late.add_argument(
        "--clears",
        action="store_true",
        help="a person clears the arm's lineage for promotion again (arm only)",
    )
    promotion = commands.add_parser(
        "promotion", help="whether a climb's winner may be promoted, from its late outcomes"
    )
    promotion.add_argument("run_dir", type=Path)
    promotion.add_argument("earlier", type=Path, nargs="*", metavar="EARLIER_RUN_DIR")
    traces = commands.add_parser(
        "import-traces", help="turn traces with outcomes into a frozen case set"
    )
    traces.add_argument("source", type=Path)
    traces.add_argument("out_dir", type=Path)
    capture = commands.add_parser(
        "capture", help="write chosen cells of a recorded climb as trace lines, no inference"
    )
    capture.add_argument("run_dir", type=Path)
    capture.add_argument("out", type=Path)
    capture.add_argument(
        "--cell",
        action="append",
        default=[],
        metavar="ARM:CASE:TRIAL",
        help="a cell to capture; repeat it; default: every scored cell with a reward below one",
    )
    bench = commands.add_parser("bench", help="fetch a benchmark's tasks or score one run")
    actions = bench.add_subparsers(dest="action", required=True)
    fetch = actions.add_parser("fetch", help="fetch only the tasks asked for, at a pinned tag")
    fetch.add_argument("benchmark", choices=["lab", "terminal-bench"])
    fetch.add_argument("--tag", default=DEFAULT_TAG)
    fetch.add_argument("--commit", default=DEFAULT_COMMIT, help="terminal-bench: the commit")
    fetch.add_argument("--tasks", nargs="+", default=[], metavar="AREA/TASK")
    fetch.add_argument("--also", nargs="*", default=[], metavar="PATH")
    fetch.add_argument("--cache-dir", type=Path, default=None)
    check = actions.add_parser(
        "check", help="prove a scorer with no agent: the solution passes, nothing done fails"
    )
    check.add_argument("benchmark", choices=["terminal-bench"])
    check.add_argument("--tasks", nargs="+", required=True, metavar="TASK")
    check.add_argument("--commit", default=DEFAULT_COMMIT)
    check.add_argument("--cache-dir", type=Path, default=None)
    check.add_argument("--out", type=Path, default=None)
    score = actions.add_parser("score", help="judge one stored run's deliverable under a cap")
    score.add_argument("benchmark", choices=["lab"])
    score.add_argument("--task", required=True, metavar="AREA/TASK")
    score.add_argument("--run-dir", type=Path, required=True, help="a folder holding output/")
    score.add_argument("--out", type=Path, default=None)
    score.add_argument("--cap-usd", type=float, default=1.50)
    score.add_argument("--tag", default=DEFAULT_TAG)
    score.add_argument("--cache-dir", type=Path, default=None)
    score.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    score.add_argument("--effort", default="low")
    score.add_argument("--compare", type=Path, default=None, help="a stored results.jsonl")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(
                args.climb,
                args.runs_dir,
                args.max_cells,
                review=args.review,
                refuse=args.refuse,
                last_round=args.last_round,
            )
        if args.command == "replay":
            declared = yaml.safe_load(args.declare.read_text("utf-8")) if args.declare else None
            if declared is not None and not isinstance(declared, dict):
                raise ClimbRefused(f"{args.declare} is not a mapping of climb fields")
            replays = [replay_run(run_dir, args.verifier, declared) for run_dir in args.run_dirs]
            sys.stdout.write("\n\n".join(render_replay(r) for r in replays) + "\n")
            return 0 if all(r.reproduces_record for r in replays) else 4
        if args.command == "outcome":
            FileLedger(args.run_dir).add_outcome(
                LateOutcome(
                    arm_id=args.arm,
                    case_id=args.case,
                    trial=args.trial,
                    reward=args.reward,
                    source=args.source,
                    at=args.at or datetime.now(UTC).isoformat(),
                    note=args.note,
                    reverted=args.reverted,
                    clears=args.clears,
                )
            )
            return 0
        if args.command == "halt":
            if args.clear:
                cleared = clear_halt(args.runs_root)
                sys.stdout.write("halt cleared\n" if cleared else "no halt was set\n")
            else:
                flag = halt(args.runs_root, args.reason)
                sys.stdout.write(f"halted at {flag.at}: {flag.reason}\n")
            return 0
        if args.command == "window":
            set_window(args.runs_root, SpendWindow(usd=args.usd, days=args.days))
            sys.stdout.write(f"spend window: {args.usd:.2f} USD in {args.days:g} days\n")
            return 0
        if args.command == "promotion":
            verdict = promotion_check(args.run_dir, args.earlier)
            sys.stdout.write(render_promotion(verdict))
            return 5 if verdict.blocked and verdict.winner is not None else 0
        if args.command == "import-traces":
            made = import_traces(args.source, args.out_dir)
            sys.stdout.write(
                f"{made.cases} cases ({made.skipped} trace"
                f"{'' if made.skipped == 1 else 's'} without an outcome skipped), case set "
                f"{made.case_set_hash}\n"
            )
            return 0
        if args.command == "capture":
            climb = FileLedger(args.run_dir).load_climb()
            benchmark = compose_benchmark(climb)
            cases = {
                case.id: case
                for split in ("cheap", "full", "held_out")
                for case in benchmark.cases(split)
            }
            count = write_capture(capture_lines(args.run_dir, cases, _cells(args.cell)), args.out)
            sys.stdout.write(
                f"{count} cell(s) written to {args.out}; review them, then import-traces\n"
            )
            return 0
        if args.command == "priors":
            text = render_priors(read_priors(args.runs_root))
            if args.out is not None:
                args.out.write_text(text, "utf-8")
            else:
                sys.stdout.write(text)
            return 0
        if args.command == "route":
            climb_id = FileLedger(args.run_dir).load_climb().id
            sys.stdout.write(render_routing(climb_id, route_run(args.run_dir)) + "\n")
            return 0
        if args.command == "bench" and args.action == "check":
            text, sound = check_terminal_bench(
                args.tasks,
                out_dir=args.out or Path("runs") / "bench-check",
                commit=args.commit,
                root=args.cache_dir,
            )
            sys.stdout.write(text)
            return 0 if sound else 3
        if args.command == "bench" and args.action == "fetch":
            if args.benchmark == "terminal-bench":
                sys.stdout.write(fetch_terminal_bench(args.commit, dest=args.cache_dir))
                return 0
            if not args.tasks:
                parser.error("bench fetch lab needs --tasks")
            sys.stdout.write(
                fetch_lab(args.tasks, tag=args.tag, dest=args.cache_dir, also=args.also)
            )
            return 0
        if args.command == "bench":
            out = args.out or Path("runs") / "bench-score" / args.task.replace("/", "__")
            scored = asyncio.run(
                score_lab(
                    args.task,
                    args.run_dir,
                    out_dir=out,
                    cap_usd=args.cap_usd,
                    tag=args.tag,
                    root=args.cache_dir,
                    judge_model=args.judge_model,
                    effort=args.effort,
                    compare=args.compare,
                )
            )
            sys.stdout.write(scored.text)
            return 0 if scored.score is not None else 3
        if args.compare:
            sys.stdout.write(
                compare_runs([*([args.run_dir] if args.run_dir else []), *args.compare])
            )
            return 0
        if args.run_dir is None:
            parser.error("report needs a run directory, or --compare with two or more")
        sys.stdout.write(report_run(args.run_dir))
        return 0
    except (AutoHillclimbError, ValidationError, OSError) as exc:
        sys.stderr.write(f"auto-hillclimb: {type(exc).__name__}: {exc}\n")
        return 2
