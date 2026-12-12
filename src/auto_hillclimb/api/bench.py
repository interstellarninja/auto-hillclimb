"""The ``auto-hillclimb bench`` commands: fetch a benchmark's tasks, and score one stored
run with the real judge under a spend cap.

    bench fetch lab --tag v1.4.0 --tasks banking-finance/<task> ...
    bench score lab --task banking-finance/<task> --run-dir <dir with output/> --cap-usd 1.50
    bench fetch terminal-bench [--commit <40 hex>]
    bench check terminal-bench --task <task> ...
    bench check env-spec --climb <declaration> --answer '<template>' [--limit N]

``bench check`` proves a Terminal-Bench task's scorer with no agent and no model call: the
task's own solution in a fresh container must be marked a pass, and an untouched container a
fail. ``bench check env-spec`` does the same for an environment's code scorer: a known
answer filled from each task's own fields must pass, and an empty reply must fail.

``bench score`` prints an estimate first and makes no call when the estimate is over the cap.
The cap is held by the same budget guard a climb uses: the run is one reservation, the judge
is given what is left as its ceiling, and the true cost is settled at the end.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.env_spec.adapter import EnvSpecBenchmark
from auto_hillclimb.adapters.benchmarks.lab.adapter import LabBenchmark
from auto_hillclimb.adapters.benchmarks.lab.anthropic_judge import AnthropicJudgeModel
from auto_hillclimb.adapters.benchmarks.lab.estimate import JudgeEstimate, estimate_judging
from auto_hillclimb.adapters.benchmarks.lab.factory import DEFAULT_JUDGE_MODEL
from auto_hillclimb.adapters.benchmarks.lab.fetch import DEFAULT_TAG, cache_root, fetch
from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeConfig, JudgeModel, LabJudge
from auto_hillclimb.adapters.benchmarks.lab.scoring import TaskScore
from auto_hillclimb.adapters.benchmarks.terminal_bench import fetch as tb_fetch
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.api.command import SPENDS, WRITES, Commands, ExitCode, UsageError, add_command
from auto_hillclimb.api.compose import compose_benchmark, load_climb
from auto_hillclimb.core.errors import BenchmarkError, BudgetExhausted, ClimbRefused
from auto_hillclimb.core.reward import TASK_CRITERION
from auto_hillclimb.core.status import COMMAND
from auto_hillclimb.core.types import CriterionResult, UsageRow
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.metering import PriceTableMeter

__all__ = [
    "ScoreReport",
    "add_commands",
    "check_env_spec",
    "check_env_spec_climb",
    "check_terminal_bench",
    "fetch_lab",
    "fetch_terminal_bench",
    "score_lab",
]


def fetch_lab(
    tasks: Sequence[str], *, tag: str = DEFAULT_TAG, dest: Path | None = None, also: Sequence[str]
) -> str:
    record = fetch(tasks, tag=tag, dest=dest, also=also)
    where = dest or cache_root(tag)
    return (
        f"LAB {record.tag} at {record.commit}\n"
        f"checkout   {where}\n"
        f"tasks      {', '.join(record.tasks)}\n"
        f"downloaded {record.pack_kib / 1024:.2f} MiB of packed objects\n"
    )


def fetch_terminal_bench(commit: str = tb_fetch.DEFAULT_COMMIT, *, dest: Path | None = None) -> str:
    record = tb_fetch.fetch(commit, dest=dest)
    where = dest or tb_fetch.cache_root(commit)
    return f"Terminal-Bench 2 at {record.commit}\ncheckout   {where}\n"


def check_terminal_bench(
    tasks: Sequence[str],
    *,
    out_dir: Path,
    commit: str = tb_fetch.DEFAULT_COMMIT,
    root: Path | None = None,
    benchmark: TerminalBenchBenchmark | None = None,
) -> tuple[str, bool]:
    """Mark each task twice with no agent: after its own solution, and untouched. Returns the
    report and whether every task's scorer said pass for the first and fail for the second."""
    bench = benchmark or TerminalBenchBenchmark(root or tb_fetch.cache_root(commit), tasks)
    lines: list[str] = []
    sound = True
    errors: dict[str, str] = {}
    unsound: list[str] = []
    for task in tasks:
        verdicts: dict[str, str] = {}
        for name, reference in (("reference", True), ("untouched", False)):
            try:
                score = bench.check(task, out_dir / task / name, reference=reference)
            except BenchmarkError as exc:
                # One task that cannot be built or marked does not stop the others.
                verdicts[name] = "error"
                errors.setdefault(task, " ".join(str(exc).split()))
                lines.append(f"{task:<28} {name:<10} error {errors[task]}")
                continue
            verdict = next(c.verdict for c in score.criteria if c.id == TASK_CRITERION)
            tests = [c for c in score.criteria if c.id != TASK_CRITERION]
            passed = sum(1 for c in tests if c.verdict == "pass")
            verdicts[name] = verdict
            lines.append(f"{task:<28} {name:<10} {verdict:<5} {passed} of {len(tests)} tests")
        sound = sound and verdicts == {"reference": "pass", "untouched": "fail"}
        if task not in errors and verdicts != {"reference": "pass", "untouched": "fail"}:
            unsound.append(task)
    if errors:
        # The scorer was never run on these: an unchecked task says nothing about it.
        lines.append(
            f"scorer     not checked on {', '.join(errors)}: {_unchecked_cause(errors.values())}"
            + (f"; NOT sound on {', '.join(unsound)}" if unsound else "")
        )
    else:
        lines.append("scorer     " + ("sound" if sound else "NOT sound") + " on these tasks")
    lines.append(f"record     {out_dir}")
    return "\n".join(lines) + "\n", sound


def _unchecked_cause(messages: Iterable[str]) -> str:
    """Why a scorer could not be checked, named from the errors' text."""
    text = " ".join(messages)
    if (
        "Docker daemon" in text
        or "docker: command not found" in text
        or "No such file or directory: 'docker'" in text
    ):
        return "no Docker daemon answered; start Docker and check again"
    if "task.toml" in text or "cannot be read" in text:
        return f"a task is not fetched; fetch it first: {COMMAND} bench fetch terminal-bench"
    return "a task could not be built or marked (the error is on its line)"


def check_env_spec(benchmark: EnvSpecBenchmark, answer: str, *, limit: int = 5) -> tuple[str, bool]:
    """Score, with no agent and no model call, a known answer (``answer`` filled from each
    task's fields, as ``<r>{answer}</r>``) and an empty reply for the first ``limit`` search
    cases. Returns the report and whether every known answer passed and every empty one
    failed."""
    cases = benchmark.cases("full")[:limit]

    async def mark() -> list[tuple[str, str, CriterionResult]]:
        rows: list[tuple[str, str, CriterionResult]] = []
        for case in cases:
            for name, reply in (("reference", benchmark.reference(case.id, answer)), ("empty", "")):
                score = await benchmark.check(case.id, reply)
                rows.append((case.id, name, score.criteria[0]))
        return rows

    lines: list[str] = []
    sound = bool(cases)
    for case_id, name, task in asyncio.run(mark()):
        lines.append(f"{case_id:<12} {name:<10} {task.verdict:<5} {task.reason}")
        sound = sound and task.verdict == ("pass" if name == "reference" else "fail")
    verdict = "sound" if sound else "NOT sound"
    lines.append(f"scorer     {verdict} on {len(cases)} cases")
    return "\n".join(lines) + "\n", sound


def check_env_spec_climb(path: Path, answer: str, *, limit: int = 5) -> tuple[str, bool]:
    """`check_env_spec` on the benchmark the declaration at ``path`` names."""
    climb = load_climb(path)
    if climb.benchmark != "env_spec":
        raise ClimbRefused(f"{path} declares benchmark {climb.benchmark!r}, not env_spec")
    benchmark = compose_benchmark(climb)
    if not isinstance(benchmark, EnvSpecBenchmark):
        raise ClimbRefused("the benchmark registered as env_spec is not this package's")
    return check_env_spec(benchmark, answer, limit=limit)


@dataclass(frozen=True)
class ScoreReport:
    text: str
    #: None when the estimate was over the cap and no call was made.
    score: TaskScore | None


def _estimate_lines(estimate: JudgeEstimate, cap_usd: float) -> list[str]:
    return [
        f"estimate   {estimate.calls} judge calls for {estimate.criteria} criteria, "
        f"{estimate.deliverable_chars} characters of deliverable, "
        f"about {estimate.prompt_tokens} prompt tokens in all",
        f"           expected {estimate.expected_usd:.4f} USD with the shared text cached, "
        f"{estimate.uncached_usd:.4f} USD without, at most {estimate.bound_usd:.4f} USD",
        f"cap        {cap_usd:.2f} USD",
    ]


def _agreement(score: TaskScore, stored: Path) -> list[str]:
    """How this judging compares with the verdicts stored for the same deliverable."""
    before: dict[str, str] = {}
    judges: Counter[str] = Counter()
    for line in stored.read_text("utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            before[str(row["criterion_id"])] = str(row["verdict"])
            judges[str(row.get("judge_model", "unknown"))] += 1
    shared = [c for c in score.criteria if c.criterion_id in before]
    differ = [c for c in shared if c.verdict != before[c.criterion_id]]
    lines = [
        f"stored     {len(before)} verdicts by {', '.join(sorted(judges))}: "
        f"{Counter(before.values())['pass']} passed",
        f"agreement  {len(shared) - len(differ)} of {len(shared)} criteria have the same verdict",
    ]
    lines.extend(
        f"           {c.criterion_id}: stored {before[c.criterion_id]}, now {c.verdict}"
        for c in differ
    )
    return lines


def _input_cost(rows: Sequence[UsageRow], meter: PriceTableMeter, *, cached: bool) -> float:
    """What the prompts cost as billed, or would have with every token at the full price."""
    if cached:
        return meter.cost([row.model_copy(update={"output_tokens": 0}) for row in rows])
    return meter.cost(
        [
            UsageRow(
                model=row.model,
                input_tokens=row.input_tokens + row.cached_input_tokens + row.cache_write_tokens,
            )
            for row in rows
        ]
    )


async def score_lab(
    task_id: str,
    run_dir: Path,
    *,
    out_dir: Path,
    cap_usd: float,
    tag: str = DEFAULT_TAG,
    root: Path | None = None,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    effort: str | None = "low",
    compare: Path | None = None,
    model: JudgeModel | None = None,
    meter: PriceTableMeter | None = None,
) -> ScoreReport:
    """Judge the deliverable in ``run_dir/output`` against ``task_id``.

    ``run_dir`` is only read: its ``output/`` is copied to ``out_dir``, where the per-call
    record and the score are written.
    """
    if not (run_dir / "output").is_dir():
        raise ClimbRefused(f"{run_dir} has no output/ folder to score")
    if effort not in (None, "low", "medium", "high", "xhigh", "max"):
        raise ClimbRefused(f"unknown judge effort {effort!r}")
    meter = meter or PriceTableMeter()
    config = JudgeConfig(judge_model=judge_model, effort=effort)
    judge = LabJudge(model or AnthropicJudgeModel(), config, meter)
    benchmark = LabBenchmark(root or cache_root(tag), (task_id,), judge)
    task = benchmark.task(task_id)

    estimate = estimate_judging(task, run_dir, config, meter)
    lines = [f"task       {task_id} ({len(task.criteria)} criteria)", f"judge      {judge_model}"]
    lines.extend(_estimate_lines(estimate, cap_usd))
    if estimate.expected_usd > cap_usd:
        lines.append("not run    the estimate is over the cap")
        return ScoreReport("\n".join(lines) + "\n", None)

    gate = BudgetGuard(cap_usd=cap_usd, cell_estimate_usd=estimate.expected_usd)
    reservation = gate.reserve(("bench-score", task_id, 0))
    if reservation is None:
        raise BudgetExhausted("the spend cap cannot cover the estimated judging cost")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(run_dir / "output", out_dir / "output")
    try:
        score = await benchmark.score_run(task_id, out_dir, max_cost_usd=cap_usd - gate.spent_usd)
    except BaseException:
        gate.release(reservation)
        raise
    gate.settle(reservation, score.cost_usd)

    lines.append("")
    lines.extend(
        f"{c.criterion_id:<7} {c.verdict:<9} {c.cost_usd:.4f}  {c.title}" for c in score.criteria
    )
    lines.append("")
    lines.append(f"result     {score.headline()}")
    usage = score.usage
    billed, full = (
        _input_cost(usage, meter, cached=True),
        _input_cost(usage, meter, cached=False),
    )
    lines.append(
        f"tokens     {len(usage)} calls: {sum(r.input_tokens for r in usage)} fresh input, "
        f"{sum(r.cache_write_tokens for r in usage)} cache writes, "
        f"{sum(r.cached_input_tokens for r in usage)} cache reads, "
        f"{sum(r.output_tokens for r in usage)} output"
    )
    lines.append(
        f"cost       {gate.spent_usd:.4f} USD of {cap_usd:.2f} "
        f"(prompts {billed:.4f}; {full:.4f} with nothing cached, so caching saved "
        f"{full - billed:.4f})"
    )
    if compare is not None:
        lines.extend(_agreement(score, compare))
    lines.append(f"record     {out_dir}")
    return ScoreReport("\n".join(lines) + "\n", score)


def add_commands(commands: Commands) -> None:
    bench = add_command(
        commands,
        "bench",
        "fetch a benchmark's tasks or score one run",
        tag=SPENDS,
        example="auto-hillclimb bench fetch terminal-bench",
    )
    actions = bench.add_subparsers(dest="action", required=True)
    fetch = add_command(
        actions,
        "fetch",
        "fetch only the tasks asked for, at a pinned tag",
        tag=WRITES,
        example="auto-hillclimb bench fetch lab --tasks <area>/<task>",
    )
    fetch.add_argument("benchmark", choices=["lab", "terminal-bench"], help="the benchmark")
    fetch.add_argument("--tag", default=DEFAULT_TAG, help="lab: the release tag")
    fetch.add_argument(
        "--commit", default=tb_fetch.DEFAULT_COMMIT, help="terminal-bench: the commit"
    )
    fetch.add_argument(
        "--tasks", nargs="+", default=[], metavar="AREA/TASK", help="lab: the tasks to fetch"
    )
    fetch.add_argument(
        "--also", nargs="*", default=[], metavar="PATH", help="lab: other paths to fetch"
    )
    fetch.add_argument(
        "--cache-dir", type=Path, default=None, help="where to keep it (default: the cache)"
    )
    fetch.set_defaults(handler=_fetch)
    check = add_command(
        actions,
        "check",
        "prove a scorer with no agent: the solution passes, nothing done fails",
        tag=WRITES,
        example="auto-hillclimb bench check terminal-bench --tasks <task>",
    )
    check.add_argument("benchmark", choices=["terminal-bench", "env-spec"], help="the benchmark")
    check.add_argument(
        "--tasks", nargs="+", default=[], metavar="TASK", help="terminal-bench: the tasks"
    )
    check.add_argument("--climb", type=Path, default=None, help="env-spec: a declaration")
    check.add_argument(
        "--answer", default=None, metavar="TEMPLATE", help="env-spec: e.g. '{answer}'"
    )
    check.add_argument("--limit", type=int, default=5, help="env-spec: cases to check")
    check.add_argument(
        "--commit", default=tb_fetch.DEFAULT_COMMIT, help="terminal-bench: the commit"
    )
    check.add_argument(
        "--cache-dir", type=Path, default=None, help="where the tasks are (default: the cache)"
    )
    check.add_argument(
        "--out", type=Path, default=None, help="where to write (default: runs/bench-check)"
    )
    check.set_defaults(handler=_check)
    score = add_command(
        actions,
        "score",
        "judge one stored run's deliverable under a cap",
        tag=SPENDS,
        example="auto-hillclimb bench score lab --task <area>/<task> --run-dir <dir>",
    )
    score.add_argument("benchmark", choices=["lab"], help="the benchmark")
    score.add_argument("--task", required=True, metavar="AREA/TASK", help="the task")
    score.add_argument("--run-dir", type=Path, required=True, help="a folder holding output/")
    score.add_argument(
        "--out", type=Path, default=None, help="where to write (default: runs/bench-score/...)"
    )
    score.add_argument(
        "--cap-usd", type=float, default=1.50, help="the most the judging may spend, in dollars"
    )
    score.add_argument("--tag", default=DEFAULT_TAG, help="the release tag")
    score.add_argument(
        "--cache-dir", type=Path, default=None, help="where the task is (default: the cache)"
    )
    score.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL, help="the judge's model")
    score.add_argument("--effort", default="low", help="the judge's effort")
    score.add_argument("--compare", type=Path, default=None, help="a stored results.jsonl")
    score.set_defaults(handler=_score)


def _fetch(args: argparse.Namespace) -> int:
    if args.benchmark == "terminal-bench":
        sys.stdout.write(fetch_terminal_bench(args.commit, dest=args.cache_dir))
        return ExitCode.OK
    if not args.tasks:
        raise UsageError("bench fetch lab needs --tasks")
    sys.stdout.write(fetch_lab(args.tasks, tag=args.tag, dest=args.cache_dir, also=args.also))
    return ExitCode.OK


def _check(args: argparse.Namespace) -> int:
    if args.benchmark == "env-spec":
        if args.climb is None or args.answer is None:
            raise UsageError("bench check env-spec needs --climb and --answer")
        text, sound = check_env_spec_climb(args.climb, args.answer, limit=args.limit)
        sys.stdout.write(text)
        return ExitCode.OK if sound else ExitCode.NOT_SOUND
    if not args.tasks:
        raise UsageError("bench check terminal-bench needs --tasks")
    text, sound = check_terminal_bench(
        args.tasks,
        out_dir=args.out or Path("runs") / "bench-check",
        commit=args.commit,
        root=args.cache_dir,
    )
    sys.stdout.write(text)
    return ExitCode.OK if sound else ExitCode.NOT_SOUND


def _score(args: argparse.Namespace) -> int:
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
    return ExitCode.OK if scored.score is not None else ExitCode.NOT_SOUND
