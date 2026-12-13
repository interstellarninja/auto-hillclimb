"""Episodes: a frozen case set, as the trace importer writes it, scored by code.

    cases.jsonl   one `Case` per line (``import-traces``); an episode's metadata holds its
                  ``expected`` (the fields a correct answer has), its ``outcome_kind`` and its
                  ``origin``, beside any keys it is grouped by
    cases(split)  the cases as written, or, with ``held_out_share``, cut again by whole groups
                  of the climb's ``split_by`` disjoint keys (`core.splits.assign_splits`); the
                  spike run is the search cases ``spike_cases`` names, none when it names none
    stage         the prompt and the context, and the case's input files (the metadata role
                  ``files``: a relative path to its text) written into the cell's folder, and
                  the files the run is to update (the role ``existing_files``: a path under
                  ``output/`` to its text) written where the run may write; the expected
                  answer never reaches it
    score         each declared rule is a criterion (``success``) or a hard gate (``gates``):
                    {id, match: <field>}  the answer, a JSON object, has the expected value
                    {id, fact: <name>}    the target reported the fact true about the run
                    {id, file: <field>}   the file the expected ``<field>`` names (a path in
                                          the cell's folder) was written and is not empty;
                                          with ``contains: <field>`` it also holds every
                                          phrase the expected ``<field>`` lists, with
                                          ``excludes: <field>`` none of them (a phrase is a
                                          string, or a list of strings any one of which
                                          will do; matched ignoring case and runs of space);
                                          with ``section: <heading>`` it reads only the part
                                          of the file under that markdown heading, so a
                                          deliverable may name what it left out elsewhere

The decision a climb is about is then declared in one place: what the case gives
(``prompt``/``context``), what the answer must carry (``expected``) and the rule that decides
whether it was right (``success`` and ``gates``). The scorer hash covers the rules.

A case set imported before the roles were renamed holds ``target`` and ``provenance``; both
are read (`core.legacy.role`).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from auto_hillclimb.adapters.common.deliverables import OUTPUT_DIR
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, resolve_path
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import role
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
_OPTIONS = ("path", "success", "gates", "held_out_share", "seed", "spike_cases")


class EpisodeRule(BaseModel):
    """One criterion or gate: ``match`` an expected field, a ``fact`` the target reported, or
    a ``file`` the run wrote (with what it ``contains`` or ``excludes``, in the whole file or
    in one ``section`` of it)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    match: str | None = None
    fact: str | None = None
    file: str | None = None
    contains: str | None = None
    excludes: str | None = None
    section: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _one(self) -> EpisodeRule:
        if sum(x is not None for x in (self.match, self.fact, self.file)) != 1:
            raise ValueError(f"rule {self.id}: give one of match, fact or file")
        if self.file is None and (self.contains is not None or self.excludes is not None):
            raise ValueError(f"rule {self.id}: contains and excludes read a file rule's file")
        if self.file is None and self.section is not None:
            raise ValueError(f"rule {self.id}: section reads a file rule's file")
        if self.contains is not None and self.excludes is not None:
            raise ValueError(f"rule {self.id}: give contains or excludes, not both")
        return self

    def hashed(self) -> dict[str, str | None]:
        """What the scorer hash covers: a ``match`` or ``fact`` rule as it was before file
        rules existed, so a declared climb keeps its hash; a file rule with the keys it gives
        (one without ``section`` hashes as it did before ``section`` existed)."""
        if self.file is None:
            return {"id": self.id, "match": self.match, "fact": self.fact}
        return self.model_dump(exclude_none=True)


def _input_files(case: Case) -> dict[str, str]:
    """The case's input files (the metadata role ``files``), each a relative path inside the
    cell's folder and outside ``output/``, where the run's deliverables go."""
    given = role(case.metadata, "files")
    if given is None:
        return {}
    if not isinstance(given, dict) or not all(isinstance(t, str) for t in given.values()):
        raise ClimbRefused(f"case {case.id}: files maps a relative path to its text")
    for name in given:
        path = Path(name)
        if not name or path.is_absolute() or ".." in path.parts or path.parts[0] == OUTPUT_DIR:
            raise ClimbRefused(
                f"case {case.id}: input file {name!r} is not a relative path inside the case "
                f"folder and outside {OUTPUT_DIR}/"
            )
    return {name: str(text) for name, text in given.items()}


def _existing_files(case: Case) -> dict[str, str]:
    """The files the run is asked to update (the metadata role ``existing_files``), each a
    relative path under ``output/``: the one folder a confined target may write, so a file a
    case wants changed in place starts there."""
    given = role(case.metadata, "existing_files")
    if given is None:
        return {}
    if not isinstance(given, dict) or not all(isinstance(t, str) for t in given.values()):
        raise ClimbRefused(f"case {case.id}: existing_files maps a relative path to its text")
    for name in given:
        path = Path(name)
        inside = bool(name) and not path.is_absolute() and ".." not in path.parts
        if not inside or len(path.parts) < 2 or path.parts[0] != OUTPUT_DIR:
            raise ClimbRefused(
                f"case {case.id}: existing file {name!r} is not a relative path under {OUTPUT_DIR}/"
            )
    return {name: str(text) for name, text in given.items()}


def _phrases(case: Case, field: str, value: object) -> tuple[tuple[str, ...], ...]:
    """An expected list of phrases: each a string, or a list of strings any one of which will
    do. Absent: none."""
    if value is None:
        return ()
    if isinstance(value, list):
        out: list[tuple[str, ...]] = []
        for entry in value:
            if isinstance(entry, str) and entry.strip():
                out.append((entry,))
            elif (
                isinstance(entry, list)
                and entry
                and all(isinstance(x, str) and x.strip() for x in entry)
            ):
                out.append(tuple(entry))
            else:
                break
        else:
            return tuple(out)
    raise ClimbRefused(
        f"case {case.id}: expected {field} is a list of phrases, each a string or a list of strings"
    )


def _deliverable(case: Case, field: str, value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ClimbRefused(f"case {case.id}: expected {field} names the file a file rule reads")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ClimbRefused(
            f"case {case.id}: expected {field} {value!r} is not a path inside the case folder"
        )
    return value


def _flat(text: str) -> str:
    return " ".join(text.lower().split())


_HEADING = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?$")
_FENCE = ("```", "~~~")


def _headings(lines: Sequence[str]) -> list[tuple[int, int, str]]:
    """Each markdown heading outside a fenced block: its line, its level and its text
    (flattened, without emphasis marks or a closing colon)."""
    found: list[tuple[int, int, str]] = []
    fenced = False
    for n, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(_FENCE):
            fenced = not fenced
            continue
        heading = None if fenced else _HEADING.match(stripped)
        if heading:
            text = heading.group(2).strip().strip("*_ ").rstrip(":").strip("*_ ")
            found.append((n, len(heading.group(1)), _flat(text)))
    return found


def _section(text: str, name: str) -> str | None:
    """The text under the first heading named ``name`` (matched ignoring case, emphasis and a
    closing colon), down to the next heading of the same or a higher level; None when no
    heading has that name."""
    lines = text.splitlines()
    headings = _headings(lines)
    for at, (start, level, heading) in enumerate(headings):
        if heading == _flat(name):
            end = next((n for n, lv, _ in headings[at + 1 :] if lv <= level), len(lines))
            return "\n".join(lines[start + 1 : end])
    return None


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
        spike_cases: Sequence[str] = (),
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
        self._spike = tuple(spike_cases)

    def _load(self) -> tuple[Case, ...]:
        cases = tuple(
            Case.model_validate_json(line)
            for line in self._path.read_text("utf-8").splitlines()
            if line.strip()
        )
        rules = (*self._success, *self._gates)
        matched = any(r.match for r in rules)
        filed = [r for r in rules if r.file]
        for case in cases:
            expected = role(case.metadata, "expected")
            if (matched or filed) and not isinstance(expected, dict):
                what = "a match" if matched else "a file rule"
                raise ClimbRefused(f"case {case.id} has no expected answer, which {what} reads")
            for rule in filed:
                assert isinstance(expected, dict) and rule.file is not None
                _deliverable(case, rule.file, expected.get(rule.file))
                for field in (rule.contains, rule.excludes):
                    if field is not None:
                        _phrases(case, field, expected.get(field))
            _input_files(case)
            _existing_files(case)
        if self._share is not None and self._split_by is not None:
            cases = assign_splits(
                cases, self._split_by, held_out_share=self._share, seed=self._seed
            )
        return cases

    def cases(self, split: Split) -> tuple[Case, ...]:
        cases = self._load()
        if split == "spike":
            searched = {c.id for c in cases if c.split != "held_out"}
            stray = [i for i in self._spike if i not in searched]
            if stray:
                raise ClimbRefused(
                    "spike_cases names a case that is not a search case: " + ", ".join(stray)
                )
            return tuple(c for c in cases if c.id in self._spike)
        return tuple(c for c in cases if (c.split == "held_out") == (split == "held_out"))

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        inputs = {**_input_files(case), **_existing_files(case)}
        for name, text in inputs.items():
            path = workdir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
        return CaseInput(
            case_id=case.id,
            prompt=case.prompt,
            context=case.context,
            workdir=str(workdir),
            files=tuple(sorted(inputs)),
        )

    def release(self, staged: CaseInput) -> None:
        return None

    def _file_verdict(self, rule: EpisodeRule, case: Case, outcome: RunOutcome) -> CriterionResult:
        expected = role(case.metadata, "expected")
        assert isinstance(expected, dict) and rule.file is not None
        name = _deliverable(case, rule.file, expected.get(rule.file))
        if outcome.workdir is None:
            return CriterionResult(id=rule.id, verdict="fail", reason="the cell has no folder")
        folder = Path(outcome.workdir).resolve()
        path = (folder / name).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            return CriterionResult(id=rule.id, verdict="fail", reason=f"{name} was not written")
        text = _flat(path.read_text("utf-8", errors="replace"))
        if not text:
            return CriterionResult(id=rule.id, verdict="fail", reason=f"{name} is empty")
        if rule.section is not None:
            part = _section(path.read_text("utf-8", errors="replace"), rule.section)
            if part is None:
                return CriterionResult(
                    id=rule.id, verdict="fail", reason=f"{name} has no {rule.section} section"
                )
            name = f"the {rule.section} section of {name}"
            text = _flat(part)
            if not text:
                return CriterionResult(id=rule.id, verdict="fail", reason=f"{name} is empty")
        field = rule.contains or rule.excludes
        if field is None:
            done = "was written" if rule.section is None else "is not empty"
            return CriterionResult(id=rule.id, verdict="pass", reason=f"{name} {done}")
        phrases = _phrases(case, field, expected.get(field))
        found = [p for p in phrases if any(_flat(x) in text for x in p)]
        if rule.contains is not None:
            lacking = [" or ".join(p) for p in phrases if p not in found]
            if lacking:
                return CriterionResult(
                    id=rule.id, verdict="fail", reason=f"{name} lacks: " + "; ".join(lacking)
                )
            return CriterionResult(
                id=rule.id, verdict="pass", reason=f"{name} holds every phrase of {field}"
            )
        if found:
            shown = "; ".join(" or ".join(p) for p in found)
            return CriterionResult(id=rule.id, verdict="fail", reason=f"{name} holds: {shown}")
        return CriterionResult(
            id=rule.id, verdict="pass", reason=f"{name} holds no phrase of {field}"
        )

    def _verdict(self, rule: EpisodeRule, case: Case, outcome: RunOutcome) -> CriterionResult:
        if rule.file is not None:
            return self._file_verdict(rule, case, outcome)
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
        expected = role(case.metadata, "expected")
        assert isinstance(expected, dict)
        want, got = expected.get(rule.match), answer.get(rule.match)
        if got == want:
            return CriterionResult(id=rule.id, verdict="pass", reason=f"{rule.match}: {_show(got)}")
        return CriterionResult(
            id=rule.id,
            verdict="fail",
            reason=f"{rule.match}: {_show(got)}, expected {_show(want)}",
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
                *([list(self._spike)] if self._spike else []),
            ]
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def scorer_hash(self) -> str:
        body = json.dumps(
            [
                _SCORER_VERSION,
                [r.hashed() for r in self._success],
                [r.hashed() for r in self._gates],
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
    held_out_share?, seed?, spike_cases?}``; the split keys are the climb's ``split_by``."""
    options = climb.benchmark_options
    refuse_unknown(options, _OPTIONS, "benchmark_options", "episodes")
    share = number_option(options.get("held_out_share"), "held_out_share")
    seed = options.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ClimbRefused("seed must be a whole number")
    spike = options.get("spike_cases", [])
    if not isinstance(spike, list) or not all(isinstance(i, str) and i for i in spike):
        raise ClimbRefused("spike_cases is a list of case ids")
    return EpisodesBenchmark(
        Path(resolve_path(options.get("path"), Path.cwd())),
        success=_rules(options.get("success"), "success"),
        gates=_rules(options.get("gates"), "gates"),
        split_by=climb.split_by,
        held_out_share=share,
        seed=seed,
        spike_cases=[str(i) for i in spike],
    )
