"""Episodes: a frozen case set, as the trace importer writes it, scored by code.

    cases.jsonl   one `Case` per line (``import-traces``); an episode's metadata holds its
                  ``target`` (the fields a correct answer has), its ``outcome_kind`` and its
                  ``provenance``, beside any keys it is grouped by
    cases(split)  the cases as written, or, with ``held_out_share``, cut again by whole groups
                  of the climb's ``split_by`` disjoint keys (`core.splits.assign_splits`); there
                  is no cheap stage
    stage         the prompt and the context; the target never reaches the cell's folder
    score         each declared rule is a criterion (``success``) or a hard gate (``gates``):
                    {id, match: <field>}  the answer, a JSON object, has the target's value
                    {id, fact: <name>}    the target reported the fact true about the run

The decision a climb is about is then declared in one place: what the case gives
(``prompt``/``context``), what the answer must carry (``target``) and the rule that decides
whether it was right (``success`` and ``gates``). The scorer hash covers the rules.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, resolve_path
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.splits import assign_splits
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    Climb,
    CriterionResult,
    Limits,
    RunOutcome,
    Split,
    SplitBy,
)

__all__ = ["EpisodeRule", "EpisodesBenchmark", "create"]

_SCORER_VERSION = "episodes-1"
_OPTIONS = ("path", "success", "gates", "held_out_share", "seed")


class EpisodeRule(BaseModel):
    """One criterion or gate: ``match`` a target field, or a ``fact`` the target reported."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    match: str | None = None
    fact: str | None = None

    @model_validator(mode="after")
    def _one(self) -> EpisodeRule:
        if (self.match is None) == (self.fact is None):
            raise ValueError(f"rule {self.id}: give one of match or fact")
        return self


def _show(value: JsonValue) -> str:
    return value if isinstance(value, str) else json.dumps(value)


class EpisodesBenchmark:
    def __init__(
        self,
        path: Path,
        *,
        success: Sequence[Mapping[str, Any] | EpisodeRule],
        gates: Sequence[Mapping[str, Any] | EpisodeRule] = (),
        split_by: SplitBy | None = None,
        held_out_share: float | None = None,
        seed: int = 0,
    ) -> None:
        try:
            self._success = tuple(EpisodeRule.model_validate(r) for r in success)
            self._gates = tuple(EpisodeRule.model_validate(r) for r in gates)
        except ValidationError as exc:
            raise ClimbRefused(f"an episodes rule is malformed: {exc}") from exc
        if not self._success:
            raise ClimbRefused("an episodes benchmark declares at least one success rule")
        if held_out_share is not None and (split_by is None or not 0 < held_out_share < 1):
            raise ClimbRefused("held_out_share is between 0 and 1 and needs the climb's split_by")
        self._path = path
        self._split_by = split_by
        self._share = held_out_share
        self._seed = seed

    def _load(self) -> tuple[Case, ...]:
        cases = tuple(
            Case.model_validate_json(line)
            for line in self._path.read_text("utf-8").splitlines()
            if line.strip()
        )
        matched = any(r.match for r in (*self._success, *self._gates))
        for case in cases:
            if matched and not isinstance(case.metadata.get("target"), dict):
                raise ClimbRefused(f"case {case.id} has no target, which a match reads")
        if self._share is not None and self._split_by is not None:
            cases = assign_splits(
                cases, self._split_by, held_out_share=self._share, seed=self._seed
            )
        return cases

    def cases(self, split: Split) -> tuple[Case, ...]:
        if split == "cheap":
            return ()
        return tuple(c for c in self._load() if (c.split == "held_out") == (split == "held_out"))

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        return CaseInput(
            case_id=case.id, prompt=case.prompt, context=case.context, workdir=str(workdir)
        )

    def release(self, staged: CaseInput) -> None:
        return None

    def _verdict(self, rule: EpisodeRule, case: Case, outcome: RunOutcome) -> CriterionResult:
        if rule.fact is not None:
            seen = outcome.facts.get(rule.fact)
            return CriterionResult(
                id=rule.id,
                verdict="pass" if seen is True else "fail",
                reason=f"{rule.fact}: {_show(seen) if rule.fact in outcome.facts else 'absent'}",
            )
        assert rule.match is not None
        try:
            answer = json.loads(outcome.output)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            return CriterionResult(
                id=rule.id, verdict="fail", reason="the answer is not a JSON object"
            )
        target = case.metadata["target"]
        assert isinstance(target, dict)
        want, got = target.get(rule.match), answer.get(rule.match)
        if got == want:
            return CriterionResult(id=rule.id, verdict="pass", reason=f"{rule.match}: {_show(got)}")
        return CriterionResult(
            id=rule.id,
            verdict="fail",
            reason=f"{rule.match}: {_show(got)}, the target is {_show(want)}",
        )

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        return CaseScore(
            criteria=tuple(self._verdict(r, case, outcome) for r in self._success),
            gates={r.id: self._verdict(r, case, outcome).verdict == "pass" for r in self._gates},
        )

    def content_hash(self) -> str:
        body = json.dumps(
            [
                hashlib.sha256(self._path.read_bytes()).hexdigest(),
                self._split_by.model_dump() if self._share is not None and self._split_by else None,
                self._share,
                self._seed,
            ]
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def scorer_hash(self) -> str:
        body = json.dumps(
            [
                _SCORER_VERSION,
                [r.model_dump() for r in self._success],
                [r.model_dump() for r in self._gates],
            ],
            sort_keys=True,
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _rules(value: object, what: str) -> list[Mapping[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        raise ClimbRefused(f"{what} is a list of rules")
    return list(value)


def create(climb: Climb, meter: Meter) -> EpisodesBenchmark:
    """``benchmark: episodes``, with ``benchmark_options: {path, success, gates?,
    held_out_share?, seed?}``; the split keys are the climb's ``split_by``."""
    options = climb.benchmark_options
    refuse_unknown(options, _OPTIONS, "episodes benchmark option")
    share = number_option(options.get("held_out_share"), "held_out_share")
    seed = options.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ClimbRefused("seed must be a whole number")
    return EpisodesBenchmark(
        Path(resolve_path(options.get("path"), Path.cwd())),
        success=_rules(options.get("success"), "success"),
        gates=_rules(options.get("gates"), "gates"),
        split_by=climb.split_by,
        held_out_share=share,
        seed=seed,
    )
