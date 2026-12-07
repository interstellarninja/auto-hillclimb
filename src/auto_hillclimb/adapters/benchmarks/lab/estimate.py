"""What judging one run is expected to cost, worked out before any call is made.

The estimate builds the same prompts the scorer would send and prices them three ways:

    expected   the first call for each deliverable writes the shared part to the provider's
               cache and the rest read it; replies of `EXPECTED_OUTPUT_TOKENS` each
    uncached   the same calls with every prompt token at the full input price
    bound      every prompt token at the full price, counted at a pessimistic rate, and
               every output token the judge's cap allows, for one attempt per criterion

Token counts come from character counts: `CHARS_PER_TOKEN` was measured on the pinned
task's stored judge calls (about 18,000 characters of memo for about 7,600 prompt tokens).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.benchmarks.lab.deliverables import resolve_deliverables
from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeConfig, split_prompt
from auto_hillclimb.adapters.benchmarks.lab.reading import OutputReader, PackageReader
from auto_hillclimb.adapters.benchmarks.lab.scoring import (
    NO_OUTPUT,
    CriterionScore,
    gather_output,
    load_all_output,
)
from auto_hillclimb.adapters.benchmarks.lab.task import LabTask
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import UsageRow

__all__ = ["CHARS_PER_TOKEN", "EXPECTED_OUTPUT_TOKENS", "JudgeEstimate", "estimate_judging"]

CHARS_PER_TOKEN: Final = 2.4
_CHARS_PER_TOKEN_BOUND: Final = 2.0
#: A reply's reasoning and verdict, with a little thinking, at low effort.
EXPECTED_OUTPUT_TOKENS: Final = 500


@dataclass(frozen=True)
class JudgeEstimate:
    criteria: int
    #: Criteria that will be judged; the rest are decided without a call.
    calls: int
    deliverable_chars: int
    prompt_tokens: int
    expected_usd: float
    uncached_usd: float
    bound_usd: float


def estimate_judging(
    task: LabTask,
    run_dir: Path,
    config: JudgeConfig,
    meter: Meter,
    *,
    reader: OutputReader | None = None,
) -> JudgeEstimate:
    output_dir = run_dir / "output"
    reader = reader or PackageReader()
    resolution = resolve_deliverables(task.deliverables, output_dir)
    needs_everything = any(not c.deliverables for c in task.criteria)
    all_output = load_all_output(output_dir, reader) if needs_everything else NO_OUTPUT
    head, tail = split_prompt(config.prompt)
    model = config.judge_model
    seen: set[str] = set()
    expected: list[UsageRow] = []
    uncached: list[UsageRow] = []
    bound: list[UsageRow] = []
    for criterion in task.criteria:
        gathered = gather_output(criterion, output_dir, resolution, reader, all_output)
        if isinstance(gathered, CriterionScore):
            continue
        variables = {
            "task_description": task.title,
            "agent_output": gathered,
            "criterion_title": criterion.title,
            "match_criteria": criterion.match_criteria,
        }
        shared_chars = len(head.format(**variables))
        question_chars = len(tail.format(**variables))
        shared = int(shared_chars / CHARS_PER_TOKEN) + 1
        question = int(question_chars / CHARS_PER_TOKEN) + 1
        first = gathered not in seen
        seen.add(gathered)
        expected.append(
            UsageRow(
                model=model,
                role="judge",
                input_tokens=question,
                cache_write_tokens=shared if first else 0,
                cached_input_tokens=0 if first else shared,
                output_tokens=EXPECTED_OUTPUT_TOKENS,
            )
        )
        uncached.append(
            UsageRow(
                model=model,
                role="judge",
                input_tokens=shared + question,
                output_tokens=EXPECTED_OUTPUT_TOKENS,
            )
        )
        bound.append(
            UsageRow(
                model=model,
                role="judge",
                input_tokens=int((shared_chars + question_chars) / _CHARS_PER_TOKEN_BOUND) + 1,
                output_tokens=config.max_tokens,
            )
        )
    return JudgeEstimate(
        criteria=len(task.criteria),
        calls=len(expected),
        deliverable_chars=sum(len(text) for text in seen),
        prompt_tokens=sum(row.input_tokens for row in uncached),
        expected_usd=meter.cost(expected),
        uncached_usd=meter.cost(uncached),
        bound_usd=meter.cost(bound),
    )
