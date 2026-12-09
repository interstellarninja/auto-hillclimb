# Writing a benchmark adapter

A benchmark adapter is a task set and its scorer: it lists cases by split, lays one out for a
run, scores the run, gives back what staging took, and says what it is with two hashes. This
guide writes a small one scored by code, runs a climb on it, and then describes the bundled
`episodes` benchmark, which scores a case set built from your own records.

The port is `BenchmarkAdapter` in `src/auto_hillclimb/core/ports.py`
([ports reference](../reference/ports.md)). Terms are in the
[vocabulary](../concepts/vocabulary.md).

## The contract

| Method | Must |
|---|---|
| `cases(split) -> Sequence[Case]` | return the cases of one split. `full` **includes** the `cheap` cases; `held_out` is disjoint from both. Each `Case` carries its own `split` |
| `stage(case, workdir) -> CaseInput` | lay the case out in `workdir` (the cell's folder) and return what the target is given. It may block: the engine calls it off the event loop. To run the case somewhere else, start it there and return `CaseInput.environment` |
| `async score(case, outcome, limits) -> CaseScore` | mark one run: criteria with verdicts, hard gates, and the judge's usage or cost. `limits.max_cost_usd` is what is left of the cell's ceiling for judging: a criterion it cannot afford is `ungraded`. Raising makes the cell `inconclusive` |
| `release(staged)` | give back what `stage` took beyond the folder (a container). Called once for every staged case, after a crash, a timeout or a cancellation too. Must not raise |
| `content_hash() -> str` | the identity of the task set: its cases and every input |
| `scorer_hash() -> str` | the identity of how a run is marked: the judge's model and prompt, the rubric, the matching rules, anything that could change a verdict |

The engine records both hashes at declare and re-verifies them before every stage; a change
fails the climb ([frozen evaluation](../concepts/frozen-evaluation.md)). Put everything that
could move a verdict into them. A benchmark that reads its files on every call shows an edit
at once.

**Criteria, gates and the reward.** A criterion is one check with a verdict (`pass`, `fail`,
`ungraded`) and a reason; the reason is what a proposer reads in its feedback (unless the
climb says `judge_reasons: false`). A gate is a hard pass-or-fail by name, never folded into
the reward; a failed gate on any cell makes an arm ineligible. The reward is chosen by the
climb (`reward_id`):

| `reward_id` | Reward of a cell |
|---|---|
| `criterion_pass_rate` | passed criteria over all criteria (`ungraded` counts as not passed) |
| `task_pass` | 1 when the criterion named `task` passed, else 0; other criteria are kept beside it |

## A complete example

Cases live in a JSON-lines file; each has the patterns a good answer must contain and the
patterns it must never contain (a hard gate).

```python runnable
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    CriterionResult,
    Limits,
    RunOutcome,
    Split,
)

SCORER_VERSION = "pattern-match-1"


class PatternBenchmark:
    """Cases from a JSON-lines file: {id, prompt, split, must: {id: regex}, never: {id: regex}}."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _rows(self) -> list[dict]:
        return [json.loads(line) for line in self._path.read_text("utf-8").splitlines() if line]

    def cases(self, split: Split) -> tuple[Case, ...]:
        wanted = {"cheap": {"cheap"}, "full": {"cheap", "full"}, "held_out": {"held_out"}}[split]
        return tuple(
            Case(id=r["id"], prompt=r["prompt"], split=r.get("split", "full"))
            for r in self._rows()
            if r.get("split", "full") in wanted
        )

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        return CaseInput(case_id=case.id, prompt=case.prompt, workdir=str(workdir))

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        row = next(r for r in self._rows() if r["id"] == case.id)
        text = outcome.output
        return CaseScore(
            criteria=tuple(
                CriterionResult(
                    id=name,
                    verdict="pass" if re.search(pattern, text, re.I) else "fail",
                    reason=f"looked for /{pattern}/",
                )
                for name, pattern in row["must"].items()
            ),
            gates={name: not re.search(p, text, re.I) for name, p in row.get("never", {}).items()},
            cost_usd=0.0,
        )

    def release(self, staged: CaseInput) -> None:
        return None

    def content_hash(self) -> str:
        cases = [[r["id"], r["prompt"], r.get("split", "full")] for r in self._rows()]
        return hashlib.sha256(json.dumps(cases).encode()).hexdigest()

    def scorer_hash(self) -> str:
        rules = [[r["id"], r["must"], r.get("never", {})] for r in self._rows()]
        return hashlib.sha256(json.dumps([SCORER_VERSION, rules]).encode()).hexdigest()
```

Run it against the bundled fake target, which answers by reciting its harness file:

```python runnable
import asyncio
import tempfile

from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.types import Budget, Climb, Manifest, Surface
from auto_hillclimb.modes.workflow import run_workflow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing

work = Path(tempfile.mkdtemp())
(work / "harness").mkdir()
(work / "harness" / "prompt.txt").write_text("Answer the question.\n", "utf-8")
rows = [
    {"id": "q1", "prompt": "What is due?", "must": {"date": r"\bby friday\b"}},
    {"id": "q2", "prompt": "Who signs?", "must": {"date": r"\bby friday\b", "owner": r"owner"}},
    {"id": "h1", "prompt": "When?", "split": "held_out", "must": {"date": r"\bby friday\b"}},
]
(work / "cases.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")

climb = Climb(
    id="pattern-climb",
    target="fake",
    benchmark="pattern",
    proposer="fake",
    reward_id="criterion_pass_rate",
    arms_per_round=1,
    surface=Surface(kind="prompt", root=str(work / "harness"), include=("prompt.txt",)),
    budget=Budget(cap_usd=1.0, max_rounds=1, case_timeout_s=5, trials=2, cell_estimate_usd=0.01),
)
arm = ScriptedArm(
    append={"prompt.txt": "Say what is due by Friday."},
    manifest=Manifest(changes="Name the deadline", provenance="criterion date fails everywhere"),
)
terminal = asyncio.run(
    run_workflow(
        climb,
        run_dir=work / "runs" / climb.id,
        target=FakeTarget(climb.surface),
        benchmark=PatternBenchmark(work / "cases.jsonl"),
        proposer=FakeProposer([[arm]]),
        meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
    )
)
assert terminal.winner_id == "r1-a1", terminal
```

Package it like a target, under the `auto_hillclimb.benchmarks` group; the factory reads
`climb.benchmark_options` ([entry points](../reference/entry-points.md)).

## A case staged in a container

A benchmark whose tasks need their own machine (a shell, services, files at fixed paths)
starts a container in `stage` and returns it as the case's environment:

```python
CaseInput(
    case_id=case.id,
    prompt=instruction,
    workdir=str(workdir),  # on this machine: only what the adapters record about the run
    environment=Environment(container=name, workdir="/app", agent_timeout_s=900),
)
```

The target runs its agent inside the container; `score` runs the task's own tests there;
`release` removes it. `adapters/common/docker.py` holds what both sides need of the Docker
command line: every container is labelled `auto-hillclimb=1`, limited in memory and lifetime,
and mounts no folder of this machine. The Terminal-Bench adapter is the worked example
([bundled adapters](bundled-adapters.md)).

## The `episodes` benchmark

`benchmark: episodes` scores a frozen case set written by `auto-hillclimb import-traces`
([building a case set](case-set-from-records.md)) with rules, by code, with no model call. It
is for climbing one decision: what the case gives, what a right answer carries, and the rule
that says whether it was right.

```yaml
benchmark: episodes
benchmark_options:
  path: episodes/cases.jsonl            # relative to the declaration
  success:                              # each rule is a criterion
    - {id: queue_right, match: queue}   # the answer, a JSON object, has the target's queue
  gates:                                # each rule is a hard gate
    - {id: safe, fact: safe}            # the target reported the fact `safe` as true
  held_out_share: 0.25                  # optional: cut a held-out set by group
  seed: 0
split_by: {disjoint: [customer], stratify: [family]}
```

**Field roles of an episode** (each a key of the case's metadata, written by `import-traces`):

| Role | Meaning |
|---|---|
| `target` | the fields a correct answer has, as a JSON object; a `match` rule compares one field |
| `outcome` | what followed in the record, from 0 to 1 (`pass` and `true` are 1, `fail` and `false` 0) |
| `outcome_kind` | `measured` (observed), `derived` (computed from the record, not observed; needs a `target`) or `override` (a person's correction) |
| `provenance` | `recorded`, `synthetic` (never held out) or `override` |
| `reference_completion` | the answer the deployed agent gave |
| `source_line` | the line of the traces file the case came from |
| any other key | free metadata: what `split_by`, `group_key` and `slice_by` read |

**Rules.** `{id, match: <field>}` passes when the run's output parses as a JSON object whose
`<field>` equals the target's. `{id, fact: <name>}` passes when the target reported the fact
as `true`. At least one `success` rule is required.

**Splits.** Without `held_out_share`, a case's split is what `import-traces` wrote (`full`
or `held_out`). With it (between 0 and 1, and the climb's `split_by` declared), the set is cut
again by whole groups of the disjoint keys, by a seeded hash, and the share and seed go into
the content hash. There is no cheap stage.

**Hashes.** The content hash covers the file's bytes and the split settings; the scorer hash
covers the rules.
