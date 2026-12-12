"""Traces of a deployed agent, with the outcome each one had, as a frozen case set.

    traces.jsonl  {"id"?, "prompt", "completion"?, "outcome", "context"?, "metadata"?,
         │         "expected"?, "outcome_kind"?, "origin"?, "split"?}
         │        one per line; a line with no outcome is not a case and is skipped, unless
         │        its outcome is ``derived`` and it has an expected answer. ``prompt`` and
         │        ``completion`` may also be chat messages (``[{role, content}]``), and a
         │        rollout record's ``reward`` and ``info`` stand for ``outcome`` and
         │        ``metadata``, so `queues/train-rollouts.jsonl` imports as it is
         ▼
    <out>/cases.jsonl     one `Case` per line, split ``full``; its metadata holds the outcome
                          (a number from 0 to 1; ``pass`` and true are 1, ``fail`` and false
                          0), the completion the deployed agent gave, and the source line
    <out>/manifest.json   how many cases, how many skipped, and the case set's hash

The episode roles, each optional and copied into the metadata only when given (so lines
without them keep the hash they had):

    expected      the fields a correct answer has (an `episodes` benchmark compares to them)
    outcome_kind  ``measured`` (what followed, observed), ``derived`` (a label computed from
                  the record, not observed) or ``override`` (a person's correction)
    origin        ``recorded``, ``synthetic`` (written to fill a gap; never held out) or
                  ``override``
    split         ``full`` or ``held_out``; without it a case is ``full``

The hash is over the case lines, so the same traces give the same hash. It is taken over the
roles' first names (``target``, ``provenance``; `core.legacy.old_spelling`), so a set imported
before they were renamed keeps its hash, and a trace line may still use them. A set once written is
frozen: importing different traces into the same folder is refused. A case without an id is
named from its prompt.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import CASE_METADATA, ReadsOldNames, old_spelling
from auto_hillclimb.core.task import Case

__all__ = ["TraceLine", "TraceSetManifest", "import_traces"]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    role: str
    content: str


def _text(value: str | list[_Message] | None, role: str) -> str | None:
    """A string as it is; chat messages as the contents of the ``role`` ones, in order."""
    if value is None or isinstance(value, str):
        return value
    return "\n\n".join(m.content for m in value if m.role == role)


class TraceLine(ReadsOldNames):
    """One line of a traces file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str | None = Field(default=None, min_length=1)
    prompt: str | list[_Message]
    completion: str | list[_Message] | None = None
    outcome: float | bool | str | None = None
    #: A rollout record's reward: the outcome when ``outcome`` is not given.
    reward: float | None = None
    #: A rollout record's info: merged under ``metadata``.
    info: dict[str, JsonValue] | None = None
    context: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    expected: dict[str, JsonValue] | None = None
    outcome_kind: Literal["measured", "derived", "override"] | None = None
    origin: Literal["recorded", "synthetic", "override"] | None = None
    split: Literal["full", "held_out"] | None = None

    @model_validator(mode="after")
    def _roles(self) -> TraceLine:
        if not _text(self.prompt, "user"):
            raise ValueError("a trace needs a prompt")
        if self.origin == "synthetic" and self.split == "held_out":
            raise ValueError("a synthetic case is never held out")
        if self.outcome_kind == "derived" and self.expected is None:
            raise ValueError("a derived outcome is read from an expected answer, and there is none")
        return self


class TraceSetManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_set_hash: str
    cases: int
    #: Traces with no outcome.
    skipped: int
    source_sha256: str


def _outcome(value: float | bool | str) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, str):
        if value in ("pass", "fail"):
            return 1.0 if value == "pass" else 0.0
        raise ValueError(f"an outcome is a number from 0 to 1, pass or fail, not {value!r}")
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"an outcome is a number from 0 to 1, not {value}")
    return float(value)


def _rollout_id(info: dict[str, JsonValue] | None) -> str | None:
    """A rollout record's cell, as an id: several cells of one case share its prompt."""
    parts = [(info or {}).get(k) for k in ("climb_id", "case_id", "arm_id", "trial")]
    if any(p is None or isinstance(p, dict | list) for p in parts):
        return None
    return ".".join(str(p) for p in parts)


def import_traces(source: Path, out: Path) -> TraceSetManifest:
    cases: list[Case] = []
    skipped = 0
    seen: set[str] = set()
    raw = source.read_bytes()
    for number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            trace = TraceLine.model_validate(json.loads(line))
            given = trace.reward if trace.outcome is None else trace.outcome
            if given is None and trace.outcome_kind != "derived":
                skipped += 1
                continue
            outcome = None if given is None else _outcome(given)
        except (ValueError, ValidationError) as exc:
            raise ClimbRefused(f"{source} line {number}: {exc}") from exc
        prompt = _text(trace.prompt, "user") or ""
        completion = _text(trace.completion, "assistant")
        case_id = (
            trace.id
            or _rollout_id(trace.info)
            or "t-" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8]
        )
        if case_id in seen:
            raise ClimbRefused(f"{source} line {number}: the case id {case_id} is used twice")
        seen.add(case_id)
        metadata: dict[str, Any] = {**(trace.info or {}), **trace.metadata, "source_line": number}
        if outcome is not None:
            metadata["outcome"] = outcome
        for role in ("expected", "outcome_kind", "origin"):
            if (value := getattr(trace, role)) is not None:
                metadata[role] = value
        if completion is not None:
            metadata["reference_completion"] = completion
        cases.append(
            Case(
                id=case_id,
                prompt=prompt,
                context=trace.context,
                split=trace.split or "full",
                metadata=dict(sorted(metadata.items())),
            )
        )
    text = "".join(case.model_dump_json() + "\n" for case in cases)
    first_names = "".join(
        case.model_copy(
            update={"metadata": dict(sorted(old_spelling(CASE_METADATA, case.metadata).items()))}
        ).model_dump_json()
        + "\n"
        for case in cases
    )
    manifest = TraceSetManifest(
        case_set_hash=hashlib.sha256(first_names.encode("utf-8")).hexdigest(),
        cases=len(cases),
        skipped=skipped,
        source_sha256=hashlib.sha256(raw).hexdigest(),
    )
    existing = out / "manifest.json"
    if existing.exists():
        old = TraceSetManifest.model_validate_json(existing.read_text("utf-8"))
        if old.case_set_hash != manifest.case_set_hash:
            raise ClimbRefused(
                f"{out} is frozen with case set {old.case_set_hash[:12]}; these traces make "
                f"{manifest.case_set_hash[:12]}: import them into a new folder"
            )
        return old
    out.mkdir(parents=True, exist_ok=True)
    for name, body in (
        ("cases.jsonl", text),
        ("manifest.json", manifest.model_dump_json(indent=1)),
    ):
        tmp = out / f"{name}.tmp"
        tmp.write_text(body, "utf-8")
        os.replace(tmp, out / name)
    return manifest
