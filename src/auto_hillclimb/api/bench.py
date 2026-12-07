"""The ``auto-hillclimb bench`` commands: fetch a benchmark's tasks, and score one stored
run with the real judge under a spend cap.

    bench fetch lab --tag v1.4.0 --tasks banking-finance/<task> ...
    bench score lab --task banking-finance/<task> --run-dir <dir with output/> --cap-usd 1.50
    bench fetch terminal-bench [--commit <40 hex>]
    bench check terminal-bench --task <task> ...

``bench check`` proves a Terminal-Bench task's scorer with no agent and no model call: the
task's own solution in a fresh container must be marked a pass, and an untouched container a
fail.

``bench score`` prints an estimate first and makes no call when the estimate is over the cap.
The cap is held by the same budget guard a climb uses: the run is one reservation, the judge
is given what is left as its ceiling, and the true cost is settled at the end.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.lab.adapter import LabBenchmark
from auto_hillclimb.adapters.benchmarks.lab.anthropic_judge import AnthropicJudgeModel
from auto_hillclimb.adapters.benchmarks.lab.estimate import JudgeEstimate, estimate_judging
from auto_hillclimb.adapters.benchmarks.lab.factory import DEFAULT_JUDGE_MODEL
from auto_hillclimb.adapters.benchmarks.lab.fetch import DEFAULT_TAG, cache_root, fetch
from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeConfig, JudgeModel, LabJudge
from auto_hillclimb.adapters.benchmarks.lab.scoring import TaskScore
from auto_hillclimb.adapters.benchmarks.terminal_bench import fetch as tb_fetch
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.core.errors import BenchmarkError, BudgetExhausted, ClimbRefused
from auto_hillclimb.core.reward import TASK_CRITERION
from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.metering import PriceTableMeter

__all__ = [
    "ScoreReport",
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
    for task in tasks:
        verdicts: dict[str, str] = {}
        for name, reference in (("reference", True), ("untouched", False)):
            try:
                score = bench.check(task, out_dir / task / name, reference=reference)
            except BenchmarkError as exc:
                # One task that cannot be built or marked does not stop the others.
                verdicts[name] = "error"
                lines.append(f"{task:<28} {name:<10} error {str(exc)[:160]}")
                continue
            verdict = next(c.verdict for c in score.criteria if c.id == TASK_CRITERION)
            tests = [c for c in score.criteria if c.id != TASK_CRITERION]
            passed = sum(1 for c in tests if c.verdict == "pass")
            verdicts[name] = verdict
            lines.append(f"{task:<28} {name:<10} {verdict:<5} {passed} of {len(tests)} tests")
        sound = sound and verdicts == {"reference": "pass", "untouched": "fail"}
    lines.append("scorer     " + ("sound" if sound else "NOT sound") + " on these tasks")
    lines.append(f"record     {out_dir}")
    return "\n".join(lines) + "\n", sound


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
