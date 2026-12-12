"""The ``auto-hillclimb`` command. A runs folder is ``--runs-dir`` everywhere; ``halt``,
``window`` and ``priors`` still take it as their first argument and ``arms-race`` as
``--races-dir``.

auto-hillclimb run <climb.yaml | run_dir> [--runs-dir runs] [--max-cells N]
                                                     run or resume a climb; with --max-cells,
                                                     pause after N new cells (no terminal)
        [--review]                                   pause once an epoch's arms are built and
                                                     before any is run, to read their diffs
        [--refuse ARM=REASON ...]                    refuse an arm after reading its diff
        [--last-epoch N]                             end the climb after epoch N
auto-hillclimb halt --runs-dir DIR --reason TEXT | --clear
                                                     stop every new climb under a folder until
                                                     a person clears it
auto-hillclimb window --runs-dir DIR --usd X --days D  the most the climbs declared there in D
                                                     days may be capped at together
auto-hillclimb status [<run_dir> | --runs-dir DIR]   where a climb is, or one line per climb
                                                     under a runs folder (api/status.py)
auto-hillclimb doctor [--target T] [--benchmark B]   what this machine lacks for a climb, each
                                                     fix named; read only (api/doctor.py)
auto-hillclimb target fetch <hermes|pi|openclaw> [--ref REF] [--from PATH|URL] [--container]
                                                     a target, pinned, where its adapter looks
                                                     for it (api/target.py)
auto-hillclimb report <run_dir>                      print the scoreboard again
auto-hillclimb report --compare <run_dir> <run_dir>  several runs side by side, one line per arm
auto-hillclimb replay <run_dir> ...                  recompute a climb's decisions from its
                                                     ledger under the rule it was run with and
                                                     the rule of today; no inference
        [--verifier CLASS]                           how the reward was verified, for climbs
                                                     that declared none
        [--declare FILE]                             thresholds and goal the current rule
                                                     reads as declared
auto-hillclimb triage <run_dir>                      how a climb's failed cases route (harness,
                                                     context, case_defect, train) before each
                                                     proposer call and at the end; no inference
auto-hillclimb priors --runs-dir DIR [--out FILE]    what the climbs under a folder tried,
                                                     kept and lost; no inference
auto-hillclimb outcome <run_dir> --arm A [--case C --trial T] --reward R --source S [--at ISO]
        [--reverted] [--clears]                      attach what became of a cell, or of an
                                                     arm (no --case), after the climb; no row
                                                     is changed
auto-hillclimb release-check <run_dir> [<earlier_run_dir> ...]
                                                     what became of the winner's lineage: clear
                                                     or blocked (exit 5); no inference
auto-hillclimb import-traces <traces.jsonl> <out_dir>  deployed-agent traces with outcomes as a
                                                     frozen case set, with its hash
auto-hillclimb capture <run_dir> <out.jsonl> [--cell ARM:CASE:TRIAL ...]
                                                     chosen cells (default: every failed one)
                                                     as trace lines for import-traces
auto-hillclimb import-issues <owner/repo> <out.jsonl> [--pick N ...] [--since DATE]
        [--label L ...] [--limit N] [--fact NAME]    a repository's public issues as trace
                                                     lines for import-traces (api/issues.py)
auto-hillclimb interactive | asks | decide | tell | arm | try | release | redirect ...
                                                     interactive steering (api/interactive.py)
auto-hillclimb widen <run_dir> --id NEW [--case ID ...]
                                                     a child climb checking a narrowed climb's
                                                     winner on a wider case set (api/widen.py)
auto-hillclimb propose <run_dir>                     hand in the epoch the operator proposed
                                                     (api/propose.py)
auto-hillclimb auto <goal.yaml> --driver NAME:ARG    auto steering: a driver runs climbs toward a
                                                     goal (api/auto.py)
auto-hillclimb arms-race <race.yaml> --runs-dir DIR   run or resume an arms race: red and blue
                                                     climbs alternating, each freezing what
                                                     the other produced
auto-hillclimb bench fetch lab --tasks <area>/<task> ...   fetch LAB tasks at a pinned tag
auto-hillclimb bench score lab --task T --run-dir D        judge one stored run under a cap
auto-hillclimb bench fetch terminal-bench                  Terminal-Bench 2 at its pinned commit
auto-hillclimb bench check terminal-bench --tasks T ...    mark each task's own solution and an
                                                           untouched container, with no agent
auto-hillclimb bench check env-spec --climb C --answer A
                                                           mark a known answer and an empty
                                                           reply per case, with no agent
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from auto_hillclimb import __version__
from auto_hillclimb.api import (
    arms_race,
    auto,
    bench,
    doctor,
    interactive,
    issues,
    propose,
    status,
    target,
    widen,
)
from auto_hillclimb.api.command import (
    READ_ONLY,
    SPENDS,
    WRITES,
    Commands,
    ExitCode,
    Handler,
    UsageError,
    add_command,
    add_json_flag,
    write_json,
)
from auto_hillclimb.api.compose import compose, compose_benchmark, load_to_run
from auto_hillclimb.core.carry import carry_over_estimate
from auto_hillclimb.core.errors import (
    AutoHillclimbError,
    ClimbPaused,
    ClimbRefused,
    ProposalWaiting,
)
from auto_hillclimb.core.legacy import RENAMED
from auto_hillclimb.core.ports import BenchmarkAdapter
from auto_hillclimb.core.status import COMMAND
from auto_hillclimb.core.types import DEFAULT_VERIFIER_MARGINS, Climb, LateOutcome
from auto_hillclimb.services.capture import capture_lines, write_capture
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.priors import read_priors, render_priors
from auto_hillclimb.services.release import release_check, render_release
from auto_hillclimb.services.report import compare_runs, report_document, report_run
from auto_hillclimb.services.routing import render_routing, route_run
from auto_hillclimb.services.standing import (
    SpendWindow,
    check_start,
    clear_halt,
    climb_lock,
    halt,
    set_window,
)
from auto_hillclimb.services.traces import import_traces
from auto_hillclimb.steering.replay import render_replay, replay_run
from auto_hillclimb.steering.workflow import run_workflow

__all__ = ["build_parser", "main"]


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
    runs_given: Path | None,
    max_cells: int | None,
    *,
    review: bool = False,
    refuse: Sequence[str] = (),
    last_epoch: int | None = None,
) -> int:
    climb, runs_dir = load_to_run(declaration, runs_given)
    run_dir = runs_dir / climb.id
    # A halt flag or a spend window under the runs folder refuses a new climb, and a halt a
    # paused one, before anything is built or written.
    check_start(runs_dir, climb)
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
                    **built.adapters(),
                    max_new_cells=max_cells,
                    review=review,
                    owner_refusals=_refusals(refuse),
                    last_epoch=last_epoch,
                )
            )
        kind = terminal.kind
    except ClimbPaused as exc:
        paused = exc
    sys.stdout.write(report_run(run_dir))
    if isinstance(paused, ProposalWaiting):
        sys.stdout.write(
            f"\n{paused}\nhand in: {COMMAND} propose {run_dir}, then {COMMAND} run {run_dir}\n"
            f"\nrun directory: {run_dir}\n"
        )
        return ExitCode.WAITING
    if paused is not None:
        sys.stdout.write(f"\n{paused}; run again to resume\n")
    sys.stdout.write(f"\nrun directory: {run_dir}\n")
    return ExitCode.OK if paused is not None or kind == "reported" else ExitCode.ENDED_UNREPORTED


def _run_command(args: argparse.Namespace) -> int:
    return _run(
        args.climb,
        args.runs_dir,
        args.max_cells,
        review=args.review,
        refuse=args.refuse,
        last_epoch=args.last_epoch,
    )


def _replay(args: argparse.Namespace) -> int:
    declared = yaml.safe_load(args.declare.read_text("utf-8")) if args.declare else None
    if declared is not None and not isinstance(declared, dict):
        raise ClimbRefused(f"{args.declare} is not a mapping of climb fields")
    replays = [replay_run(run_dir, args.verifier, declared) for run_dir in args.run_dirs]
    reproduces = all(r.reproduces_record for r in replays)
    if args.json:
        write_json(
            {
                "reproduces_record": reproduces,
                "replays": [
                    {
                        "run_dir": str(run_dir),
                        **r.model_dump(mode="json"),
                        "reproduces_record": r.reproduces_record,
                        "changed": r.changed,
                    }
                    for run_dir, r in zip(args.run_dirs, replays, strict=True)
                ],
            }
        )
        return ExitCode.OK if reproduces else ExitCode.NOT_REPRODUCED
    sys.stdout.write("\n\n".join(render_replay(r) for r in replays) + "\n")
    return ExitCode.OK if reproduces else ExitCode.NOT_REPRODUCED


def _outcome(args: argparse.Namespace) -> int:
    added = FileLedger(args.run_dir).add_outcome(
        LateOutcome(
            arm_id=args.arm,
            case_id=args.case,
            trial=args.trial,
            reward=args.reward,
            source=args.source,
            at=args.at or datetime.now(UTC).isoformat(),
            note=args.note,
            reverted=args.reverted,
            cleared=args.clears,
            request_id=args.request_id,
        )
    )
    if not added:
        sys.stdout.write(
            f"already recorded under --request-id {args.request_id}; nothing changed\n"
        )
    return ExitCode.OK


def _runs_root(args: argparse.Namespace) -> Path:
    """The runs folder, given as ``--runs-dir`` or, as before, as the positional argument."""
    given = [p for p in (args.runs_root, args.runs_dir) if p is not None]
    if len(given) != 1:
        raise UsageError(f"{args.command} takes the runs folder once: --runs-dir DIR")
    folder: Path = given[0]
    return folder


def _halt(args: argparse.Namespace) -> int:
    if args.clear:
        cleared = clear_halt(_runs_root(args))
        sys.stdout.write("halt cleared\n" if cleared else "no halt was set\n")
    else:
        flag = halt(_runs_root(args), args.reason)
        sys.stdout.write(f"halted at {flag.at}: {flag.reason}\n")
    return ExitCode.OK


def _window(args: argparse.Namespace) -> int:
    set_window(_runs_root(args), SpendWindow(usd=args.usd, days=args.days))
    sys.stdout.write(f"spend window: {args.usd:.2f} USD in {args.days:g} days\n")
    return ExitCode.OK


def _release_check(args: argparse.Namespace) -> int:
    verdict = release_check(args.run_dir, args.earlier)
    sys.stdout.write(render_release(verdict))
    return ExitCode.BLOCKED if verdict.blocked and verdict.winner is not None else ExitCode.OK


def _import_traces(args: argparse.Namespace) -> int:
    made = import_traces(args.source, args.out_dir)
    sys.stdout.write(
        f"{made.cases} cases ({made.skipped} trace"
        f"{'' if made.skipped == 1 else 's'} without an outcome skipped), case set "
        f"{made.case_set_hash}\n"
    )
    return ExitCode.OK


def _capture(args: argparse.Namespace) -> int:
    climb = FileLedger(args.run_dir).load_climb()
    benchmark = compose_benchmark(climb)
    cases = {
        case.id: case for split in ("spike", "full", "held_out") for case in benchmark.cases(split)
    }
    count = write_capture(capture_lines(args.run_dir, cases, _cells(args.cell)), args.out)
    sys.stdout.write(f"{count} cell(s) written to {args.out}; review them, then import-traces\n")
    return ExitCode.OK


def _priors(args: argparse.Namespace) -> int:
    text = render_priors(read_priors(_runs_root(args)))
    if args.out is not None:
        args.out.write_text(text, "utf-8")
    else:
        sys.stdout.write(text)
    return ExitCode.OK


def _triage(args: argparse.Namespace) -> int:
    climb_id = FileLedger(args.run_dir).load_climb().id
    sys.stdout.write(render_routing(climb_id, route_run(args.run_dir)) + "\n")
    return ExitCode.OK


def _report(args: argparse.Namespace) -> int:
    if args.compare:
        run_dirs = [*([args.run_dir] if args.run_dir else []), *args.compare]
        if args.json:
            write_json({"runs": [report_document(d) for d in run_dirs]})
        else:
            sys.stdout.write(compare_runs(run_dirs))
        return ExitCode.OK
    if args.run_dir is None:
        raise UsageError("report needs a run directory, or --compare with two or more")
    if args.json:
        write_json(report_document(args.run_dir))
    else:
        sys.stdout.write(report_run(args.run_dir))
    return ExitCode.OK


def add_commands(commands: Commands) -> None:
    """The commands with no module of their own: running a climb and reading run
    directories."""
    run = add_command(
        commands,
        "run",
        "run or resume the climb a YAML file declares",
        tag=SPENDS,
        example="auto-hillclimb run examples/fake_climb.yaml --runs-dir /tmp/runs",
    )
    run.add_argument(
        "climb",
        type=Path,
        help="the climb declaration (YAML), its relative paths read against its folder; or a "
        "run directory, to resume from its climb.json",
    )
    run.add_argument(
        "--runs-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="the folder run directories are made in (default: runs; with a run directory, "
        "its parent)",
    )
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
        help="pause, with no terminal, once an epoch's arms are built and before any is run",
    )
    run.add_argument(
        "--refuse",
        action="append",
        default=[],
        metavar="ARM=REASON",
        help="refuse this arm, with the reason, after reading its diff; kept for later runs",
    )
    run.add_argument(
        "--last-epoch",
        type=int,
        default=None,
        metavar="N",
        help="end the climb after epoch N though more epochs were declared",
    )
    stop = add_command(
        commands,
        "halt",
        "stop every new climb under a runs folder until a person clears it",
        tag=WRITES,
        example='auto-hillclimb halt --runs-dir /tmp/runs --reason "a key leaked"',
    )
    stop.add_argument(
        "runs_root",
        type=Path,
        nargs="?",
        metavar="RUNS_DIR",
        help="the runs folder; the same as --runs-dir",
    )
    stop.add_argument(
        "--runs-dir", type=Path, default=None, help="the runs folder the run directories are in"
    )
    which = stop.add_mutually_exclusive_group(required=True)
    which.add_argument("--reason", default=None, help="why; kept in the flag")
    which.add_argument("--clear", action="store_true", help="a person clears the flag")
    window = add_command(
        commands,
        "window",
        "the most the climbs declared under a runs folder may be capped at",
        tag=WRITES,
        example="auto-hillclimb window --runs-dir /tmp/runs --usd 20 --days 7",
    )
    window.add_argument(
        "runs_root",
        type=Path,
        nargs="?",
        metavar="RUNS_DIR",
        help="the runs folder; the same as --runs-dir",
    )
    window.add_argument(
        "--runs-dir", type=Path, default=None, help="the runs folder the run directories are in"
    )
    window.add_argument("--usd", type=float, required=True, help="the most, in US dollars")
    window.add_argument("--days", type=float, required=True, help="over how many days")
    report = add_command(
        commands,
        "report",
        "print the scoreboard of a run directory",
        tag=READ_ONLY,
        example="auto-hillclimb report /tmp/runs/fake-climb",
    )
    report.add_argument(
        "run_dir", type=Path, nargs="?", help="a run directory, <runs-dir>/<climb id>"
    )
    report.add_argument(
        "--compare",
        type=Path,
        nargs="+",
        default=None,
        metavar="RUN_DIR",
        help="print these run directories side by side instead: one line per arm",
    )
    add_json_flag(report)
    replay = add_command(
        commands,
        "replay",
        "recompute recorded climbs' decisions under the current rule, no inference",
        tag=READ_ONLY,
        example="auto-hillclimb replay /tmp/runs/fake-climb",
    )
    replay.add_argument(
        "run_dirs", type=Path, nargs="+", metavar="RUN_DIR", help="one or more run directories"
    )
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
    add_json_flag(replay)
    triage = add_command(
        commands,
        "triage",
        "how a recorded climb's failed cases route, with no inference",
        tag=READ_ONLY,
        example="auto-hillclimb triage /tmp/runs/fake-climb",
    )
    triage.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    priors = add_command(
        commands,
        "priors",
        "what the climbs under a folder tried, kept and lost, with no inference",
        tag=READ_ONLY,
        example="auto-hillclimb priors --runs-dir /tmp/runs",
    )
    priors.add_argument(
        "runs_root",
        type=Path,
        nargs="?",
        metavar="RUNS_DIR",
        help="the runs folder; the same as --runs-dir",
    )
    priors.add_argument(
        "--runs-dir", type=Path, default=None, help="the runs folder the run directories are in"
    )
    priors.add_argument("--out", type=Path, default=None, help="write the text here")
    late = add_command(
        commands,
        "outcome",
        "attach a late outcome to a recorded cell",
        tag=WRITES,
        example=(
            "auto-hillclimb outcome /tmp/runs/fake-climb --arm e2-a1 --reward 0 --source review"
        ),
    )
    late.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    late.add_argument("--arm", required=True, help="the arm the outcome is about")
    late.add_argument("--case", default=None, help="the cell's case; leave out for the arm")
    late.add_argument("--trial", type=int, default=None, help="the cell's trial, with --case")
    late.add_argument("--reward", type=float, required=True, help="what became of it, 0 to 1")
    late.add_argument("--source", required=True, help="who or what reported it")
    late.add_argument("--at", default=None, help="ISO 8601; default now, in UTC")
    late.add_argument("--note", default="", help="a free note kept with it")
    late.add_argument(
        "--reverted", action="store_true", help="the arm's change was taken back out (arm only)"
    )
    late.add_argument(
        "--clears",
        action="store_true",
        help="a person clears the arm's lineage for release again (arm only)",
    )
    late.add_argument(
        "--request-id",
        dest="request_id",
        default=None,
        metavar="ID",
        help="an idempotency id: a repeat with the same id writes nothing and says so",
    )
    checked = add_command(
        commands,
        "release-check",
        "whether a climb's winner may be released, from its late outcomes",
        tag=READ_ONLY,
        example="auto-hillclimb release-check /tmp/runs/fake-climb",
    )
    checked.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    checked.add_argument(
        "earlier",
        type=Path,
        nargs="*",
        metavar="EARLIER_RUN_DIR",
        help="the run directories of the climbs this climb's base descends from",
    )
    traces = add_command(
        commands,
        "import-traces",
        "turn traces with outcomes into a frozen case set",
        tag=WRITES,
        example="auto-hillclimb import-traces traces.jsonl /tmp/cases",
    )
    traces.add_argument("source", type=Path, help="a JSON-lines file of traces with outcomes")
    traces.add_argument("out_dir", type=Path, help="the folder the case set is written to")
    capture = add_command(
        commands,
        "capture",
        "write chosen cells of a recorded climb as trace lines, no inference",
        tag=WRITES,
        example="auto-hillclimb capture /tmp/runs/fake-climb /tmp/failed.jsonl",
    )
    capture.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    capture.add_argument(
        "out", type=Path, help="the JSON-lines file the trace lines are written to"
    )
    capture.add_argument(
        "--cell",
        action="append",
        default=[],
        metavar="ARM:CASE:TRIAL",
        help="a cell to capture; repeat it; default: every scored cell with a reward below one",
    )
    run.set_defaults(handler=_run_command)
    stop.set_defaults(handler=_halt)
    window.set_defaults(handler=_window)
    report.set_defaults(handler=_report)
    replay.set_defaults(handler=_replay)
    triage.set_defaults(handler=_triage)
    priors.set_defaults(handler=_priors)
    late.set_defaults(handler=_outcome)
    checked.set_defaults(handler=_release_check)
    traces.set_defaults(handler=_import_traces)
    capture.set_defaults(handler=_capture)


#: Every command module's registration, in the order its commands are listed in ``--help``.
_REGISTRATIONS: tuple[Callable[[Commands], None], ...] = (
    add_commands,
    issues.add_commands,
    status.add_commands,
    doctor.add_commands,
    target.add_commands,
    arms_race.add_commands,
    bench.add_commands,
    interactive.add_commands,
    widen.add_commands,
    propose.add_commands,
    auto.add_commands,
)


def build_parser() -> argparse.ArgumentParser:
    """The ``auto-hillclimb`` parser, every command module registered on it."""
    parser = argparse.ArgumentParser(
        prog="auto-hillclimb",
        description=(
            "An auto hill-climb loop for agent harnesses: declare a climb, score the baseline\n"
            "twice, then epochs of propose, check, build, score and select, under a hard spend\n"
            "cap. Each command's help starts with what it does:\n"
            "  [spends money]  may call a model and charge a cap\n"
            "  [writes]        writes files, calls no model\n"
            "  [read-only]     neither"
        ),
        epilog="example:\n  auto-hillclimb run examples/fake_climb.yaml --runs-dir /tmp/runs\n\n"
        "Run any command with --help for its flags and an example.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}", help="print the version"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for register in _REGISTRATIONS:
        register(commands)
    return parser


def _renamed(argv: Sequence[str]) -> list[str]:
    """``argv`` with a renamed command or flag (`core.legacy.RENAMED`) under its new name,
    saying so once for each."""
    given = list(argv)
    for r in RENAMED:
        if r.kind != "flag":
            continue
        for n, word in enumerate(given):
            if word.partition("=")[0] == r.old:
                given[n] = r.new + word[len(r.old) :]
                sys.stderr.write(_said(r.old, r.new))
                break
    for r in RENAMED:
        old = r.old.split()
        if r.kind == "command" and given[: len(old)] == old:
            sys.stderr.write(_said(r.old, r.new))
            return [*r.new.split(), *given[len(old) :]]
    return given


def _said(old: str, new: str) -> str:
    return f"auto-hillclimb: {old} is now {new}; the old name will go\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(_renamed(sys.argv[1:] if argv is None else argv))
    handler: Handler = args.handler
    try:
        return handler(args)
    except UsageError as exc:
        parser.error(str(exc))
    except (AutoHillclimbError, ValidationError, OSError) as exc:
        sys.stderr.write(f"auto-hillclimb: {type(exc).__name__}: {exc}\n")
        return ExitCode.REFUSED
