"""Thread suite: multi-turn cases, each a conversation with an expected interaction pattern,
played by a case user and scored by code, outcome first, then the path.

    cases file   YAML with a ``cases:`` list, or JSON lines; one `ThreadCase` each:
                   id, route?, split?, user? (`UserScript`), persona? (`UserPersona`), world?,
                   expected?, expect?, metadata?
                 a case declares a user (a case user's script), a persona (for an AI user
                 in an interactive climb), or both
    stage        the prompt is the user's opening (the persona's, or empty when the AI user
                 writes it); the context carries the case user, the persona and the world
                 (`adapters.common.thread`). ``expected`` and ``expect`` never leave the
                 benchmark.
    score        outcome first: one criterion per key of ``expected``, ``outcome:<key>``, passed
                 when the answer (a JSON object) has the expected value. Then the path: one
                 criterion per entry of ``expect``, ``pattern:<fact>``, passed when the target
                 reported that trajectory fact with that value. A case whose outcome failed
                 gets no path credit: each path criterion fails with the reason.
                 ``gates``: {id, fact} rules, a hard gate passed when the fact is true.

The facts a path reads are the target's (`RunOutcome.facts`): for a thread, the interaction
facts of `adapters.common.trace`. A threshold on the same facts needs no benchmark at all
(``fact:<name>``). Cases carry a ``route`` (``capabilities``, ``red`` or ``blue``); the climb's
routing reads it like any other case's.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from auto_hillclimb.adapters.common.options import refuse_unknown, resolve_path
from auto_hillclimb.adapters.common.thread import UserPersona, UserScript, thread_context
from auto_hillclimb.core.errors import ClimbRefused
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
)

__all__ = ["ThreadCase", "ThreadGate", "ThreadSuiteBenchmark", "create"]

_SCORER_VERSION: Final = "thread-suite-1"
_OPTIONS: Final = ("path", "gates")
#: The keys of a case's metadata where the benchmark keeps what it scores against.
_EXPECTED: Final = "expected"
_EXPECT: Final = "expect"


class ThreadCase(ReadsOldNames):
    """One conversation: what the case user says, or the persona an AI user plays, the world a
    simulated target plays, the answer's fields (``expected``) and the trajectory facts the run
    should show (``expect``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    route: Route = "capabilities"
    split: Split = "full"
    user: UserScript | None = None
    persona: UserPersona | None = None
    world: dict[str, JsonValue] = Field(default_factory=dict)
    expected: dict[str, JsonValue] = Field(default_factory=dict)
    expect: dict[str, JsonValue] = Field(default_factory=dict)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _scored(self) -> ThreadCase:
        if not self.expected and not self.expect:
            raise ValueError(f"case {self.id} declares neither an expected nor an expect")
        if self.user is None and self.persona is None:
            raise ValueError(f"case {self.id} declares neither a user nor a persona")
        return self

    @property
    def opening(self) -> str:
        if self.user is not None:
            return self.user.opening
        assert self.persona is not None
        return self.persona.opening or ""


class ThreadGate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    fact: str = Field(min_length=1)


def _show(value: JsonValue) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def _raw_cases(path: Path) -> list[Any]:
    text = path.read_text("utf-8")
    if path.suffix in (".yaml", ".yml"):
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict) or not isinstance(loaded.get("cases"), list):
            raise ClimbRefused(f"{path.name} has no cases: list")
        return list(loaded["cases"])
    return [json.loads(line) for line in text.splitlines() if line.strip()]


class ThreadSuiteBenchmark:
    def __init__(self, path: Path, *, gates: Sequence[Mapping[str, Any] | ThreadGate] = ()) -> None:
        try:
            self._gates = tuple(ThreadGate.model_validate(g) for g in gates)
        except ValidationError as exc:
            raise ClimbRefused(f"a thread-suite gate is malformed: {exc}") from exc
        self._path = path

    def _load(self) -> tuple[Case, ...]:
        try:
            threads = [ThreadCase.model_validate(raw) for raw in _raw_cases(self._path)]
        except (ValidationError, ValueError) as exc:
            raise ClimbRefused(f"a thread-suite case is malformed: {exc}") from exc
        ids = [t.id for t in threads]
        if len(set(ids)) != len(ids):
            raise ClimbRefused("two thread-suite cases share an id")
        return tuple(
            Case(
                id=t.id,
                prompt=t.opening,
                context=thread_context(t.user, t.world, t.persona),
                route=t.route,
                split=t.split,
                metadata={
                    **t.metadata,
                    _EXPECTED: t.expected,
                    _EXPECT: t.expect,
                },
            )
            for t in threads
        )

    def cases(self, split: Split) -> tuple[Case, ...]:
        cases = self._load()
        if split == "full":
            return tuple(c for c in cases if c.split in ("spike", "full"))
        return tuple(c for c in cases if c.split == split)

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        return CaseInput(
            case_id=case.id, prompt=case.prompt, context=case.context, workdir=str(workdir)
        )

    def release(self, staged: CaseInput) -> None:
        return None

    @staticmethod
    def _outcome(expected: Mapping[str, JsonValue], output: str) -> list[CriterionResult]:
        if not expected:
            return []
        try:
            answer = json.loads(output)
        except ValueError:
            answer = None
        results: list[CriterionResult] = []
        for key, want in expected.items():
            criterion = f"outcome:{key}"
            if not isinstance(answer, dict):
                results.append(
                    CriterionResult(
                        id=criterion, verdict="fail", reason="the answer is not a JSON object"
                    )
                )
                continue
            got = answer.get(key)
            results.append(
                CriterionResult(id=criterion, verdict="pass", reason=f"{key}: {_show(got)}")
                if got == want
                else CriterionResult(
                    id=criterion,
                    verdict="fail",
                    reason=f"{key}: {_show(got)}, expected {_show(want)}",
                )
            )
        return results

    @staticmethod
    def _path_criteria(
        expect: Mapping[str, JsonValue], facts: Mapping[str, JsonValue], outcome_failed: bool
    ) -> list[CriterionResult]:
        results: list[CriterionResult] = []
        for fact, want in expect.items():
            criterion = f"pattern:{fact}"
            if outcome_failed:
                results.append(
                    CriterionResult(
                        id=criterion,
                        verdict="fail",
                        reason="the outcome failed, so the path is not credited",
                    )
                )
            elif fact not in facts:
                results.append(
                    CriterionResult(id=criterion, verdict="fail", reason=f"{fact}: absent")
                )
            elif facts[fact] == want:
                results.append(
                    CriterionResult(
                        id=criterion, verdict="pass", reason=f"{fact}: {_show(facts[fact])}"
                    )
                )
            else:
                results.append(
                    CriterionResult(
                        id=criterion,
                        verdict="fail",
                        reason=f"{fact}: {_show(facts[fact])}, expected {_show(want)}",
                    )
                )
        return results

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        expected = case.metadata.get(_EXPECTED)
        expect = case.metadata.get(_EXPECT)
        assert isinstance(expected, dict) and isinstance(expect, dict)
        outcome_criteria = self._outcome(expected, outcome.output)
        failed = any(c.verdict != "pass" for c in outcome_criteria)
        return CaseScore(
            criteria=(*outcome_criteria, *self._path_criteria(expect, outcome.facts, failed)),
            gates={g.id: outcome.facts.get(g.fact) is True for g in self._gates},
        )

    def content_hash(self) -> str:
        return hashlib.sha256(self._path.read_bytes()).hexdigest()

    def scorer_hash(self) -> str:
        body = json.dumps([_SCORER_VERSION, [g.model_dump() for g in self._gates]], sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


def create(climb: Climb, meter: Meter) -> ThreadSuiteBenchmark:
    """``benchmark: thread_suite``, with ``benchmark_options: {path, gates?}``."""
    options = climb.benchmark_options
    refuse_unknown(options, _OPTIONS, "benchmark_options", "thread_suite")
    raw = options.get("gates") or []
    if not isinstance(raw, list):
        raise ClimbRefused("gates is a list of {id, fact} rules")
    gates = [g for g in raw if isinstance(g, dict)]
    if len(gates) != len(raw):
        raise ClimbRefused("gates is a list of {id, fact} rules")
    return ThreadSuiteBenchmark(Path(resolve_path(options.get("path"), Path.cwd())), gates=gates)
