"""The interactive steering's commands: a person, with an agent, drives a climb.

interactive <climb.yaml> [--owner NAME:ARG]  run or resume (or <run_dir>, to resume); pause
                                             with one batch to answer
asks <run_dir> [--log]                       the batch to answer; --log: who decided what
decide <run_dir> ASK=approve|ASK=refuse:WHY  answer asks (I-3, I-5)
tell <run_dir> TEXT [--enqueue|--interrupt]  a message to the climb while it runs
arm <run_dir> DIR --changes T --provenance P the owner's arm joins the next epoch (I-2)
try <climb.yaml> --arm DIR ...               did this change help? one epoch, no proposer
release <run_dir> [EARLIER ...]              the winner's patch, once a person approved
redirect <run_dir> --id NEW [--last-epoch N] end the climb, then write a child climb (I-4)
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from auto_hillclimb.api.command import (
    READ_ONLY,
    SPENDS,
    WRITES,
    Commands,
    ExitCode,
    add_command,
    add_json_flag,
    write_json,
)
from auto_hillclimb.api.compose import compose, compose_owner, load_climb, load_to_run
from auto_hillclimb.core.decisions import Ask, Message
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import Terminal
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.report import report_run
from auto_hillclimb.services.standing import check_start, climb_lock
from auto_hillclimb.steering.interactive import (
    DriveResult,
    NoProposer,
    check_decide,
    decide,
    drive,
    give_arm,
    owner_log,
    redirect,
    release,
    render_asks,
    simulate,
    tell,
    try_answer,
    try_climb,
)

__all__ = ["add_commands"]


def add_commands(commands: Commands) -> None:
    run = add_command(
        commands,
        "interactive",
        "run or resume a climb with its owner in the loop",
        tag=SPENDS,
        example=("auto-hillclimb interactive examples/fake_climb.yaml --runs-dir /tmp/runs"),
    )
    run.add_argument(
        "climb",
        type=Path,
        help="the climb declaration (YAML); or a run directory, to resume from its climb.json",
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
        "--max-cells", type=int, default=None, metavar="N", help="pause after N new cells"
    )
    run.add_argument(
        "--ask-ttl",
        type=float,
        default=None,
        metavar="HOURS",
        help="an ask with no answer after this long is recorded as expired",
    )
    run.add_argument(
        "--owner",
        default=None,
        metavar="NAME:ARG",
        help="a simulated owner in the person's seat, e.g. scripted:owner.yaml",
    )
    asks = add_command(
        commands,
        "asks",
        "the batch of asks waiting for an answer",
        tag=READ_ONLY,
        example="auto-hillclimb asks /tmp/runs/fake-climb",
    )
    asks.add_argument(
        "run_dir",
        type=Path,
        help="a run directory, <runs-dir>/<climb id>, or a goal's folder, <runs-dir>/goals/<id>",
    )
    asks.add_argument(
        "--log", action="store_true", help="every decision and message, and who made it"
    )
    add_json_flag(asks)
    answer = add_command(
        commands,
        "decide",
        "answer asks: ASK=approve or ASK=refuse:REASON",
        tag=WRITES,
        example="auto-hillclimb decide /tmp/runs/fake-climb epoch-1.e1-a1=approve",
    )
    answer.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    answer.add_argument(
        "answers",
        nargs="+",
        metavar="ASK=ANSWER",
        help="one answer per ask: ASK=approve or ASK=refuse:REASON; all are recorded or none",
    )
    answer.add_argument(
        "--request-id",
        dest="request_id",
        default=None,
        metavar="ID",
        help="an idempotency id: a repeat with the same id writes nothing and says so",
    )
    say = add_command(
        commands,
        "tell",
        "a message to a climb: note, last-epoch or pause",
        tag=WRITES,
        example='auto-hillclimb tell /tmp/runs/fake-climb "note prefer short answers"',
    )
    say.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    say.add_argument("text", help='the message: "note TEXT", "last-epoch N" or "pause"')
    policy = say.add_mutually_exclusive_group()
    policy.add_argument(
        "--enqueue", action="store_true", help="apply at the next epoch boundary (default)"
    )
    policy.add_argument(
        "--interrupt",
        action="store_true",
        help="pause once the cells in flight finish; applied on the next run",
    )
    say.add_argument(
        "--request-id",
        dest="request_id",
        default=None,
        metavar="ID",
        help="an idempotency id: a repeat with the same id writes nothing and says so",
    )
    own = add_command(
        commands,
        "arm",
        "the owner's own arm joins the next epoch",
        tag=WRITES,
        example=(
            "auto-hillclimb arm /tmp/runs/fake-climb /tmp/mine --changes cite --provenance me"
        ),
    )
    own.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    own.add_argument(
        "source",
        type=Path,
        metavar="DIR",
        help="the folder with the arm's files, laid out as the surface",
    )
    own.add_argument("--changes", required=True, help="the manifest's one line on what changed")
    own.add_argument("--provenance", required=True, help="where the idea came from")
    own.add_argument(
        "--request-id",
        dest="request_id",
        default=None,
        metavar="ID",
        help="an idempotency id: a repeat with the same id writes nothing and says so",
    )
    attempt = add_command(
        commands,
        "try",
        "did this change help? one epoch with the owner's arm and no proposer",
        tag=SPENDS,
        example=(
            "auto-hillclimb try examples/fake_climb.yaml --arm /tmp/mine"
            " --changes cite --provenance me"
        ),
    )
    attempt.add_argument("climb", type=Path, help="the climb declaration (YAML)")
    attempt.add_argument(
        "--arm", type=Path, required=True, metavar="DIR", help="the folder with the arm's files"
    )
    attempt.add_argument("--changes", required=True, help="the manifest's one line on what changed")
    attempt.add_argument("--provenance", required=True, help="where the idea came from")
    attempt.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("runs"),
        metavar="DIR",
        help="the folder run directories are made in (default: runs)",
    )
    release = add_command(
        commands,
        "release",
        "ask to release the confirmed winner, or write its patch once a person approved",
        tag=WRITES,
        example="auto-hillclimb release /tmp/runs/fake-climb",
    )
    release.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    release.add_argument(
        "earlier",
        type=Path,
        nargs="*",
        metavar="EARLIER_RUN_DIR",
        help="the run directories of the climbs this climb's base descends from",
    )
    child = add_command(
        commands,
        "redirect",
        "end the climb, then write a child climb from its incumbent's files",
        tag=WRITES,
        example="auto-hillclimb redirect /tmp/runs/fake-climb --id fake-climb-2",
    )
    child.add_argument("run_dir", type=Path, help="a run directory, <runs-dir>/<climb id>")
    child.add_argument("--id", required=True, dest="new_id", help="the child climb's id")
    child.add_argument(
        "--last-epoch", type=int, default=None, metavar="N", help="end the climb after epoch N"
    )
    run.set_defaults(handler=_interactive)
    asks.set_defaults(handler=_asks)
    answer.set_defaults(handler=_decide)
    say.set_defaults(handler=_tell)
    own.set_defaults(handler=_arm)
    attempt.set_defaults(handler=_try)
    release.set_defaults(handler=_release)
    child.set_defaults(handler=_redirect)


def _now() -> datetime:
    return datetime.now(UTC)


def _pairs(given: list[str]) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for pair in given:
        ask, sep, answer = pair.partition("=")
        verdict, _, reason = answer.partition(":")
        if not sep or not ask.strip() or verdict not in ("approve", "refuse"):
            raise ClimbRefused(f"decide takes ASK=approve or ASK=refuse:REASON, not {pair!r}")
        found.append((ask.strip(), verdict, reason.strip()))
    return found


def _climb_code(terminal: Terminal | None, pending: Sequence[Ask]) -> ExitCode:
    """A terminal's code; with none, `ExitCode.WAITING` when an ask waits for a person. A
    reported climb whose person-only ask (the release) is open waits on a person too."""
    if terminal is None:
        return ExitCode.WAITING if pending else ExitCode.OK
    if terminal.kind != "reported":
        return ExitCode.ENDED_UNREPORTED
    return ExitCode.WAITING if any(a.person_only for a in pending) else ExitCode.OK


def _print_drive(run_dir: Path, result: DriveResult) -> int:
    sys.stdout.write(report_run(run_dir))
    if result.paused:
        sys.stdout.write(f"\n{result.paused}\n")
    sys.stdout.write("\n" + render_asks(run_dir, result.pending))
    sys.stdout.write(f"\nrun directory: {run_dir}\n")
    return _climb_code(result.terminal, result.pending)


def _interactive(args: argparse.Namespace) -> int:
    climb, runs_dir = load_to_run(args.climb, args.runs_dir)
    run_dir = runs_dir / climb.id
    check_start(runs_dir, climb)
    built = compose(climb)
    ttl = None if args.ask_ttl is None else timedelta(hours=args.ask_ttl)
    with climb_lock(runs_dir, climb):
        if args.owner:
            owner = compose_owner(args.owner, climb, built.meter)
            simulated = asyncio.run(
                simulate(
                    climb,
                    owner,
                    run_dir=run_dir,
                    runs_dir=runs_dir,
                    **built.adapters(),
                )
            )
            sys.stdout.write(report_run(run_dir))
            sys.stdout.write("\n" + "\n".join(simulated.log) + "\n")
            sys.stdout.write("\n" + owner_log(run_dir))
            sys.stdout.write("\n" + render_asks(run_dir, simulated.pending))
            sys.stdout.write(
                f"\nsimulated owner {owner.instruction.name}: {simulated.turns} turn(s), "
                f"goal {'met' if simulated.goal_met else 'not met'}\n"
                f"run directory: {run_dir}\n"
            )
            return _climb_code(simulated.terminal, simulated.pending)
        result = asyncio.run(
            drive(
                climb,
                run_dir=run_dir,
                **built.adapters(),
                max_new_cells=args.max_cells,
                ask_ttl=ttl,
            )
        )
    return _print_drive(run_dir, result)


def _try(args: argparse.Namespace) -> int:
    climb = try_climb(load_climb(args.climb), args.arm)
    run_dir = args.runs_dir / climb.id
    check_start(args.runs_dir, climb)
    built = compose(climb, proposer=NoProposer())
    if not OwnerRecord(run_dir).messages():
        give_arm(
            run_dir,
            args.arm,
            changes=args.changes,
            provenance=args.provenance,
            now=_now(),
            declared=False,
        )
    with climb_lock(args.runs_dir, climb):
        result = asyncio.run(
            drive(
                climb,
                run_dir=run_dir,
                **built.adapters(),
            )
        )
    code = _print_drive(run_dir, result)
    sys.stdout.write("\n" + try_answer(run_dir))
    return code


def _owner_folder(path: Path) -> Path:
    """A folder asks are kept in: a run directory (``climb.json``) or a goal's folder
    (``goal.json``). Anything else is refused, so a wrong path never reads as nothing to
    decide."""
    if not (path / "climb.json").exists() and not (path / "goal.json").exists():
        raise FileNotFoundError(
            f"{path} is not a run directory or a goal folder: it has no climb.json or goal.json"
        )
    return path


def _asks(args: argparse.Namespace) -> int:
    record = OwnerRecord(_owner_folder(args.run_dir))
    if args.json:
        document: dict[str, object] = {
            "run_dir": str(args.run_dir),
            "asks": [a.model_dump(mode="json") for a in record.pending()],
        }
        if args.log:
            document["decisions"] = [d.model_dump(mode="json") for d in record.decisions()]
            document["messages"] = [m.model_dump(mode="json") for m in record.messages()]
            document["admissions"] = [a.model_dump(mode="json") for a in record.admissions()]
            document["invalid_answers"] = [i.model_dump(mode="json") for i in record.invalid()]
        write_json(document)
        return ExitCode.OK
    sys.stdout.write(render_asks(args.run_dir, record.pending()))
    if args.log:
        sys.stdout.write("\n" + owner_log(args.run_dir))
    return ExitCode.OK


def _decide(args: argparse.Namespace) -> int:
    pairs = _pairs(args.answers)
    if args.request_id is not None:
        _, earlier = OwnerRecord(args.run_dir).by_request(args.request_id)
        if earlier:
            for done in earlier:
                sys.stdout.write(
                    f"{done.ask_id}: already recorded {done.answer} under --request-id "
                    f"{args.request_id}; nothing changed\n"
                )
            return ExitCode.OK
    now = _now()
    # Every answer is checked before any is written: all of them are recorded, or none.
    fresh = [
        check_decide(args.run_dir, ask, verdict, reason, now=now) for ask, verdict, reason in pairs
    ]
    for (ask, verdict, reason), new in zip(pairs, fresh, strict=True):
        made = (
            decide(args.run_dir, ask, verdict, reason, now=now, request_id=args.request_id)
            if new
            else None
        )
        sys.stdout.write(
            f"{ask}: recorded {made.answer}\n"
            if made is not None
            else f"{ask}: already answered; nothing changed\n"
        )
    return ExitCode.OK


def _repeat(run_dir: Path, request_id: str | None) -> Message | None:
    """The message an earlier call with the same ``--request-id`` recorded, if any."""
    if request_id is None:
        return None
    earlier, _ = OwnerRecord(run_dir).by_request(request_id)
    return earlier[0] if earlier else None


def _said(message: Message, queued: str, repeat: bool) -> int:
    if repeat:
        sys.stdout.write(
            f"{message.id} already recorded ({message.status}) under --request-id "
            f"{message.request_id}; nothing changed\n"
        )
    elif message.status == "rejected":
        sys.stdout.write(f"{message.id} rejected and recorded: {message.reason}\n")
    else:
        sys.stdout.write(f"{message.id} {queued}\n")
    # A repeat exits as the first call did, so a retried call reads the same.
    return ExitCode.REFUSED if message.status == "rejected" else ExitCode.OK


def _tell(args: argparse.Namespace) -> int:
    earlier = _repeat(args.run_dir, args.request_id)
    message = earlier or tell(
        args.run_dir,
        args.text,
        "interrupt" if args.interrupt else "enqueue",
        now=_now(),
        request_id=args.request_id,
    )
    return _said(message, f"queued ({message.policy})", earlier is not None)


def _arm(args: argparse.Namespace) -> int:
    earlier = _repeat(args.run_dir, args.request_id)
    message = earlier or give_arm(
        args.run_dir,
        args.source,
        changes=args.changes,
        provenance=args.provenance,
        now=_now(),
        request_id=args.request_id,
    )
    return _said(message, "queued: the arm joins the next epoch", earlier is not None)


def _release(args: argparse.Namespace) -> int:
    outcome = release(args.run_dir, args.earlier, now=_now())
    sys.stdout.write(outcome.text)
    return ExitCode.BLOCKED if outcome.status == "refused" else ExitCode.OK


def _redirect(args: argparse.Namespace) -> int:
    text, _ = redirect(args.run_dir, args.new_id, last_epoch=args.last_epoch, now=_now())
    sys.stdout.write(text)
    return ExitCode.OK
