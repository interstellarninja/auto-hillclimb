"""Score one run against its task's rubric: every criterion, then the two figures.

LAB grades a task 1.0 only when every criterion passes, and the pinned task has 49 of them, so
the headline is nearly always zero. Two figures are therefore kept and reported together:

``all_passed``           LAB's own grade, the one comparable with a published figure.
``criterion_pass_rate``  The share of criteria passed: the figure that moves.

An ``ungraded`` criterion counts as not passed in both, and is counted on its own.

How a run is scored:

- Each criterion's judge tokens and cost are recorded.
- Judging stops at a cost ceiling: a criterion that cannot be afforded is ``ungraded``.
- The first call for a deliverable runs alone and the rest follow it, so a provider that
  caches the shared part of the prompt serves them from that cache.
- Two rules follow upstream's scorer at ``v1.4.0``. A criterion whose deliverables are all
  missing, or that finds no output at all, fails with no judge call: a judge shown "file not
  found" can pass a criterion that only checks something is absent. A criterion scoped to a
  file that cannot be read is ``ungraded`` with no judge call (upstream's ``error`` verdict):
  a placeholder is not the agent's work.
- Upstream's own scorer is not run from a checkout: it needs upstream's dependencies and the
  ``pandoc`` binary.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.benchmarks.lab.deliverables import (
    DeliverableResolution,
    resolve_deliverables,
)
from auto_hillclimb.adapters.benchmarks.lab.judge import CostCeiling, JudgeResult, RubricJudge
from auto_hillclimb.adapters.benchmarks.lab.reading import (
    OutputReader,
    PackageReader,
    looks_unreadable,
)
from auto_hillclimb.adapters.benchmarks.lab.task import Criterion, LabTask
from auto_hillclimb.core.types import UsageRow, Verdict

__all__ = [
    "DEFAULT_PARALLEL",
    "NO_OUTPUT",
    "CriterionScore",
    "TaskScore",
    "gather_output",
    "load_all_output",
    "score_task",
]

#: Judge calls in flight at once. The limit is the provider's rate limit, not this machine.
DEFAULT_PARALLEL: Final = 4

NO_OUTPUT: Final = "(No agent output found)"

_SKIP_DIRS: Final = frozenset({"node_modules", ".npm", "__pycache__", ".git", "venv", ".venv"})
_SKIP_SUFFIXES: Final = frozenset({".lock", ".map"})


@dataclass(frozen=True)
class CriterionScore:
    """One rubric line's outcome and what judging it cost."""

    criterion_id: str
    title: str
    verdict: Verdict
    reasoning: str
    deliverables: tuple[str, ...] = ()
    judge_model: str | None = None
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    attempts: int = 0
    ungraded_reason: str | None = None

    @property
    def passed(self) -> bool:
        return self.verdict == "pass"

    @classmethod
    def from_judge(cls, criterion: Criterion, result: JudgeResult) -> CriterionScore:
        return cls(
            criterion_id=criterion.id,
            title=criterion.title,
            verdict=result.verdict,
            reasoning=result.reasoning,
            deliverables=criterion.deliverables,
            judge_model=result.judge_model,
            usage=result.usage,
            cost_usd=result.cost_usd,
            latency_ms=result.latency_ms,
            attempts=result.attempts,
            ungraded_reason=result.ungraded_reason,
        )

    @classmethod
    def unjudged(cls, criterion: Criterion, verdict: Verdict, why: str) -> CriterionScore:
        """An outcome decided without a judge call."""
        return cls(
            criterion_id=criterion.id,
            title=criterion.title,
            verdict=verdict,
            reasoning=why if verdict == "fail" else "",
            deliverables=criterion.deliverables,
            ungraded_reason=why if verdict == "ungraded" else None,
        )

    def as_dict(self) -> dict[str, object]:
        """One row of the per-call record."""
        return {
            "criterion_id": self.criterion_id,
            "title": self.title,
            "verdict": self.verdict,
            "reasoning": self.reasoning,
            "deliverables": list(self.deliverables),
            "judge_model": self.judge_model,
            "attempts": self.attempts,
            "input_tokens": sum(row.input_tokens for row in self.usage),
            "cached_input_tokens": sum(row.cached_input_tokens for row in self.usage),
            "cache_write_tokens": sum(row.cache_write_tokens for row in self.usage),
            "output_tokens": sum(row.output_tokens for row in self.usage),
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
            "ungraded_reason": self.ungraded_reason,
        }


@dataclass(frozen=True)
class TaskScore:
    """A whole task's result: LAB's all-pass grade and the detail that explains it."""

    task_id: str
    criteria: tuple[CriterionScore, ...] = ()
    #: Set when the run failed before judging, for example no deliverable was written.
    failure_reason: str | None = None
    resolution: DeliverableResolution = field(default_factory=DeliverableResolution)

    @property
    def n_criteria(self) -> int:
        return len(self.criteria)

    @property
    def n_passed(self) -> int:
        return sum(1 for c in self.criteria if c.passed)

    @property
    def n_failed(self) -> int:
        return sum(1 for c in self.criteria if c.verdict == "fail")

    @property
    def n_ungraded(self) -> int:
        """Criteria with no verdict. Not passed; a judging problem, not an agent result."""
        return sum(1 for c in self.criteria if c.verdict == "ungraded")

    @property
    def all_passed(self) -> bool:
        """LAB's grade: every criterion passed, and there was at least one."""
        return self.n_criteria > 0 and self.n_passed == self.n_criteria

    @property
    def score(self) -> float:
        return 1.0 if self.all_passed else 0.0

    @property
    def criterion_pass_rate(self) -> float:
        return self.n_passed / self.n_criteria if self.n_criteria else 0.0

    @property
    def usage(self) -> tuple[UsageRow, ...]:
        return tuple(row for c in self.criteria for row in c.usage)

    @property
    def cost_usd(self) -> float:
        return round(sum(c.cost_usd for c in self.criteria), 6)

    def headline(self) -> str:
        """Both figures in one line."""
        parts = [
            f"{self.task_id}: all_passed={'yes' if self.all_passed else 'no'} "
            f"({self.score:.1f}), criteria {self.n_passed}/{self.n_criteria} "
            f"({self.criterion_pass_rate:.1%}), failed {self.n_failed}, "
            f"ungraded {self.n_ungraded}"
        ]
        if self.failure_reason:
            parts.append(f"; {self.failure_reason}")
        return "".join(parts)

    def as_dict(self) -> dict[str, object]:
        usage = self.usage
        return {
            "task_id": self.task_id,
            "score": self.score,
            "all_passed": self.all_passed,
            "n_criteria": self.n_criteria,
            "n_passed": self.n_passed,
            "n_failed": self.n_failed,
            "n_ungraded": self.n_ungraded,
            "criterion_pass_rate": self.criterion_pass_rate,
            "judge_calls": len(usage),
            "judge_input_tokens": sum(row.input_tokens for row in usage),
            "judge_cached_input_tokens": sum(row.cached_input_tokens for row in usage),
            "judge_cache_write_tokens": sum(row.cache_write_tokens for row in usage),
            "judge_output_tokens": sum(row.output_tokens for row in usage),
            "judge_cost_usd": self.cost_usd,
            "failure_reason": self.failure_reason,
            "deliverables_resolved": dict(self.resolution.resolved),
            "deliverables_unresolved": list(self.resolution.unresolved),
            "deliverables_inexact": {k: list(v) for k, v in self.resolution.inexact.items()},
            "deliverables_extra": list(self.resolution.extra),
        }


def _read_named(output_dir: Path, filename: str, reader: OutputReader) -> str | None:
    for candidate in sorted(output_dir.rglob(filename)):
        if candidate.is_file():
            return reader.read_as_text(candidate)
    return None


def load_all_output(output_dir: Path, reader: OutputReader) -> str:
    """Every file the agent wrote, concatenated: what an unscoped criterion is judged on."""
    if not output_dir.is_dir():
        return NO_OUTPUT
    sections = [
        f"## {path.relative_to(output_dir)}\n{reader.read_as_text(path)}"
        for path in sorted(output_dir.rglob("*"))
        if path.is_file()
        and not (set(path.relative_to(output_dir).parts) & _SKIP_DIRS)
        and path.suffix not in _SKIP_SUFFIXES
        and path.name != "package-lock.json"
    ]
    return "\n\n".join(sections) if sections else NO_OUTPUT


def gather_output(
    criterion: Criterion,
    output_dir: Path,
    resolution: DeliverableResolution,
    reader: OutputReader,
    all_output: str,
) -> str | CriterionScore:
    """The text this criterion is judged on, or its outcome when no judge call is due."""
    if not criterion.deliverables:
        if all_output == NO_OUTPUT:
            return CriterionScore.unjudged(criterion, "fail", "no agent output found")
        return all_output
    sections: list[str] = []
    missing: list[str] = []
    for name in criterion.deliverables:
        actual = resolution.resolved.get(name)
        text = None if actual is None else _read_named(output_dir, actual, reader)
        if text is None:
            missing.append(name)
            sections.append(f"## Agent Output: {name}\n(File not found: {name})")
        elif looks_unreadable(text):
            return CriterionScore.unjudged(criterion, "ungraded", f"deliverable read error: {text}")
        else:
            sections.append(f"## Agent Output: {name}\n{text}")
    if len(missing) == len(criterion.deliverables):
        return CriterionScore.unjudged(
            criterion, "fail", f"deliverable not found: {', '.join(missing)}"
        )
    return "\n\n".join(sections)


async def score_task(
    task: LabTask,
    run_dir: Path,
    judge: RubricJudge,
    *,
    parallel: int = DEFAULT_PARALLEL,
    reader: OutputReader | None = None,
    max_cost_usd: float | None = None,
) -> TaskScore:
    """Score the run in ``run_dir`` (its ``output/`` folder) against ``task``.

    One judge call per criterion that has something to be judged on. Does not raise for a bad
    run: an agent that wrote nothing scores zero with a ``failure_reason``.
    """
    output_dir = run_dir / "output"
    reader = reader or PackageReader()
    resolution = resolve_deliverables(task.deliverables, output_dir)
    needs_everything = any(not c.deliverables for c in task.criteria)
    all_output = load_all_output(output_dir, reader) if needs_everything else NO_OUTPUT
    ceiling = CostCeiling(max_cost_usd)
    semaphore = asyncio.Semaphore(max(parallel, 1))
    #: One event per distinct output text: set when the first call for it has ended.
    warmed: dict[str, asyncio.Event] = {}

    async def judge_one(criterion: Criterion) -> CriterionScore:
        gathered = gather_output(criterion, output_dir, resolution, reader, all_output)
        if isinstance(gathered, CriterionScore):
            return gathered
        first = gathered not in warmed
        if first:
            warmed[gathered] = asyncio.Event()
        else:
            await warmed[gathered].wait()
        try:
            async with semaphore:
                result = await judge.grade(
                    {
                        "task_description": task.title,
                        "agent_output": gathered,
                        "criterion_title": criterion.title,
                        "match_criteria": criterion.match_criteria,
                    },
                    ceiling,
                )
        finally:
            if first:
                warmed[gathered].set()
        return CriterionScore.from_judge(criterion, result)

    scores = await asyncio.gather(*(judge_one(c) for c in task.criteria))
    failure: str | None = None
    if task.deliverables and not resolution.resolved:
        failure = (
            f"no deliverable produced; expected {list(task.expected_filenames)}, "
            f"found {list(resolution.extra) or 'nothing'}"
        )
    return TaskScore(
        task_id=task.task_id, criteria=tuple(scores), failure_reason=failure, resolution=resolution
    )
