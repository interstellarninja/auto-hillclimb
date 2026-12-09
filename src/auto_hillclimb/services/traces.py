"""Traces of a deployed agent, with the outcome each one had, as a frozen case set.

    traces.jsonl  {"id"?, "prompt", "completion"?, "outcome", "context"?, "metadata"?}
         │        one per line; a line with no outcome is not a case and is skipped
         ▼
    <out>/cases.jsonl     one `Case` per line, split ``full``; its metadata holds the outcome
                          (a number from 0 to 1; ``pass`` and true are 1, ``fail`` and false
                          0), the completion the deployed agent gave, and the source line
    <out>/manifest.json   how many cases, how many skipped, and the case set's hash

The hash is over the case lines, so the same traces give the same hash. A set once written is
frozen: importing different traces into the same folder is refused. A case without an id is
named from its prompt.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.task import Case

__all__ = ["TraceSetManifest", "import_traces"]


class _Trace(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str | None = Field(default=None, min_length=1)
    prompt: str = Field(min_length=1)
    completion: str | None = None
    outcome: float | bool | str | None = None
    context: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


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


def import_traces(source: Path, out: Path) -> TraceSetManifest:
    cases: list[Case] = []
    skipped = 0
    seen: set[str] = set()
    raw = source.read_bytes()
    for number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            trace = _Trace.model_validate(json.loads(line))
            if trace.outcome is None:
                skipped += 1
                continue
            outcome = _outcome(trace.outcome)
        except (ValueError, ValidationError) as exc:
            raise ClimbRefused(f"{source} line {number}: {exc}") from exc
        case_id = trace.id or "t-" + hashlib.sha256(trace.prompt.encode("utf-8")).hexdigest()[:8]
        if case_id in seen:
            raise ClimbRefused(f"{source} line {number}: the case id {case_id} is used twice")
        seen.add(case_id)
        metadata: dict[str, Any] = {**trace.metadata, "outcome": outcome, "source_line": number}
        if trace.completion is not None:
            metadata["reference_completion"] = trace.completion
        cases.append(
            Case(
                id=case_id,
                prompt=trace.prompt,
                context=trace.context,
                split="full",
                metadata=dict(sorted(metadata.items())),
            )
        )
    text = "".join(case.model_dump_json() + "\n" for case in cases)
    manifest = TraceSetManifest(
        case_set_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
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
