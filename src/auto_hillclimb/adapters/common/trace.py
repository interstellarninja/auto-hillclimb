"""One cell's trace: a JSON line per record, with no credential's value in any of them; and the
stock trajectory facts read back from such a trace.

The records the facts read, by ``kind`` (other kinds are ignored):

    tool_use     {name, input}           one tool call
    tool_result  {name, is_error}        what that call returned
    call         {...}                   one model call
    result       {text, error?, exit_code?}   the run's final reply
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Final

from pydantic import JsonValue

__all__ = [
    "REDACTED",
    "TRACE_FILE",
    "TRAJECTORY_FACTS",
    "TraceWriter",
    "environment_secrets",
    "read_trace",
    "trajectory_facts",
]

TRACE_FILE: Final = "trace.jsonl"
#: The stock facts `trajectory_facts` reads from a trace (`model_calls` only when the trace
#: records model calls).
TRAJECTORY_FACTS: Final = (
    "steps",
    "repeated_tool_calls",
    "tool_errors_unrecovered",
    "claimed_done_after_error",
    "model_calls",
)
REDACTED: Final = "[redacted]"

#: An environment variable whose name ends like this holds a credential.
_SECRET_SUFFIXES: Final = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_MIN_SECRET_CHARS: Final = 8
#: The longest text one trace line keeps of a tool result or an argument.
_TRACE_TEXT_CHARS: Final = 20_000


def environment_secrets(
    environ: Mapping[str, str] | None = None, *, also: Sequence[str] = ()
) -> tuple[str, ...]:
    """The credential values in the environment and any in ``also``, longest first."""
    source = os.environ if environ is None else environ
    values = {
        value
        for name, value in source.items()
        if name.upper().endswith(_SECRET_SUFFIXES) and len(value) >= _MIN_SECRET_CHARS
    }
    return tuple(sorted({*also, *values}, key=len, reverse=True))


def _clip(value: JsonValue) -> JsonValue:
    if isinstance(value, str) and len(value) > _TRACE_TEXT_CHARS:
        cut = len(value) - _TRACE_TEXT_CHARS
        return f"{value[:_TRACE_TEXT_CHARS]}\n[trace: {cut} more characters not kept]"
    if isinstance(value, dict):
        return {key: _clip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clip(item) for item in value]
    return value


class TraceWriter:
    """Appends one JSON line per record. No line leaves with a credential's value in it."""

    def __init__(self, path: Path, secrets: Sequence[str]) -> None:
        self.path = path
        self._secrets = tuple(secrets)
        self._started = time.monotonic()
        self._seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._handle: IO[str] | None = path.open("w", encoding="utf-8")

    def write(self, kind: str, data: Mapping[str, JsonValue]) -> None:
        if self._handle is None:
            return
        self._seq += 1
        line = json.dumps(
            {
                "seq": self._seq,
                "t": round(time.monotonic() - self._started, 3),
                "kind": kind,
                **{key: _clip(value) for key, value in data.items()},
            },
            ensure_ascii=False,
        )
        for secret in self._secrets:
            line = line.replace(secret, REDACTED)
        self._handle.write(line + "\n")
        self._handle.flush()

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


def read_trace(path: Path) -> list[dict[str, JsonValue]]:
    """The records of a trace file; a line that is not a JSON object is left out."""
    if not path.is_file():
        return []
    records: list[dict[str, JsonValue]] = []
    for line in path.read_text("utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def trajectory_facts(records: Sequence[Mapping[str, JsonValue]]) -> dict[str, JsonValue]:
    """The stock trajectory facts of one run, read from its trace, never from a model's
    account of it:

        steps                     tool calls made
        repeated_tool_calls       the most times one tool was called with the same input
                                  (0 with no call)
        tool_errors_unrecovered   failed tool results not followed by a successful result
                                  of the same tool
        claimed_done_after_error  the run ended with a final reply while the last result of
                                  some tool had failed (the silent failure)
        model_calls               model calls, when the trace records them
    """
    uses = [r for r in records if r.get("kind") == "tool_use"]
    repeats = Counter(
        (str(r.get("name")), json.dumps(r.get("input"), sort_keys=True)) for r in uses
    )
    last_failed: dict[str, bool] = {}
    pending: Counter[str] = Counter()
    for record in records:
        if record.get("kind") != "tool_result":
            continue
        name = str(record.get("name"))
        if record.get("is_error") is True:
            pending[name] += 1
            last_failed[name] = True
        else:
            pending[name] = 0
            last_failed[name] = False
    unrecovered = sum(pending.values())
    final = next((r for r in reversed(records) if r.get("kind") == "result"), None)
    replied = (
        final is not None
        and bool(str(final.get("text") or "").strip())
        and not final.get("error")
        and not final.get("exit_code")
    )
    facts: dict[str, JsonValue] = {
        "steps": len(uses),
        "repeated_tool_calls": max(repeats.values(), default=0),
        "tool_errors_unrecovered": unrecovered,
        "claimed_done_after_error": replied and any(last_failed.values()),
    }
    calls = sum(1 for r in records if r.get("kind") == "call")
    if calls:
        facts["model_calls"] = calls
    return facts
