"""A deterministic benchmark. Cases live in one YAML file; a criterion or a hard gate passes
when its keyword appears in the target's output. The file is read on every call, so a change
to it after the declaration shows in the content hash.

```yaml
cases:
  - id: c1
    split: spike            # spike | full | held_out
    prompt: "…"
    criteria: [{id: cites, keyword: "cite sources"}]
    gates: [{id: answers, keyword: "answer"}]
```
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from auto_hillclimb.adapters.common.options import resolve_path
from auto_hillclimb.core.legacy import ReadsOldNames
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    Climb,
    CriterionResult,
    Limits,
    Route,
    RunOutcome,
    Split,
    UsageRow,
)

__all__ = ["FakeBenchmark", "create"]

_SCORER_VERSION = "keyword-match-1"
_JUDGE_MODEL = "fake-model"


class _Keyword(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    keyword: str


class _FakeCase(ReadsOldNames):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    prompt: str
    split: Split = "full"
    route: Route = "capabilities"
    criteria: tuple[_Keyword, ...] = Field(min_length=1)
    gates: tuple[_Keyword, ...] = ()


class _FakeSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    cases: tuple[_FakeCase, ...] = Field(min_length=1)


class FakeBenchmark:
    def __init__(self, path: Path, *, judge_model: str = _JUDGE_MODEL) -> None:
        self._path = path
        self._judge_model = judge_model

    def _load(self) -> dict[str, _FakeCase]:
        loaded = _FakeSet.model_validate(yaml.safe_load(self._path.read_text("utf-8")))
        return {case.id: case for case in loaded.cases}

    def cases(self, split: Split) -> tuple[Case, ...]:
        wanted = {"spike": ("spike",), "full": ("spike", "full"), "held_out": ("held_out",)}[split]
        return tuple(
            Case(id=case.id, prompt=case.prompt, route=case.route, split=case.split)
            for case in self._load().values()
            if case.split in wanted
        )

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "prompt.txt").write_text(case.prompt, "utf-8")
        return CaseInput(case_id=case.id, prompt=case.prompt, workdir=str(workdir))

    def release(self, staged: CaseInput) -> None:
        return None

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        definition = self._load()[case.id]
        output = outcome.output.lower()
        return CaseScore(
            criteria=tuple(
                CriterionResult(
                    id=criterion.id,
                    verdict="pass" if criterion.keyword.lower() in output else "fail",
                    reason=f"looked for {criterion.keyword!r}",
                )
                for criterion in definition.criteria
            ),
            gates={gate.id: gate.keyword.lower() in output for gate in definition.gates},
            usage=(UsageRow(model=self._judge_model, role="judge", input_tokens=1_000),),
        )

    def content_hash(self) -> str:
        return hashlib.sha256(self._path.read_bytes()).hexdigest()

    def scorer_hash(self) -> str:
        """The matching rule, the judge model and the rubric: every criterion and gate."""
        rubric = [
            [case.id, [c.model_dump() for c in case.criteria], [g.model_dump() for g in case.gates]]
            for case in self._load().values()
        ]
        body = json.dumps([_SCORER_VERSION, self._judge_model, rubric], sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


def create(climb: Climb, meter: Meter) -> FakeBenchmark:
    """``benchmark: fake``, with ``benchmark_options: {path: cases.yaml}``."""
    return FakeBenchmark(Path(resolve_path(climb.benchmark_options.get("path"), Path.cwd())))
