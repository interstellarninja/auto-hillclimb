"""pi's JSON event stream and session file, read into trace records, usage rows and counts.

What ``pi --mode json`` writes on stdout, one JSON object per line (pi's ``docs/json.md``):

    session                          the session header
    message_end {message}            a finished message; an assistant one is one model call,
                                     with ``model``, ``usage`` and ``stopReason``; a system
                                     one holds the prompt in ``content`` and named ``sections``
    tool_execution_start {toolName, args}           one tool call
    tool_execution_end {toolName, result, isError}  what it returned
    turn_end                         one model reply and the tools it called
    agent_end, agent_settled         the run is over

The session file pi writes under ``--session-dir`` holds the same assistant messages, and any
model call that has no message of its own (a ``usage`` entry): the second source of usage.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from auto_hillclimb.adapters.common.trace import TraceWriter
from auto_hillclimb.adapters.common.usage import camel_row, content_text, count, spent, totals
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "StreamReader",
    "count",
    "session_usage",
    "totals",
    "usage_row",
]

#: Stream events that add nothing a trace reader needs: the deltas of a message whose
#: finished form ``message_end`` carries, and the start records of what ends later.
_QUIET = frozenset(
    {"message_start", "message_update", "turn_start", "agent_start", "tool_execution_update"}
)


#: One model call's tokens as pi reports them (`camel_row`).
usage_row = camel_row


def session_usage(folder: Path, fallback_model: str) -> tuple[UsageRow, ...] | None:
    """Every model call pi recorded in the session files under ``folder``, one row each, in
    order. None when there is no session file to read."""
    files = sorted(folder.rglob("*.jsonl")) if folder.is_dir() else []
    if not files:
        return None
    rows: list[UsageRow] = []
    for path in files:
        for line in path.read_text("utf-8", "replace").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            message = entry.get("message")
            if entry.get("type") == "message" and isinstance(message, dict):
                if message.get("role") == "assistant":
                    model = str(message.get("model") or fallback_model)
                    rows.append(usage_row(model, message.get("usage")))
            elif entry.get("type") == "usage":
                rows.append(
                    usage_row(str(entry.get("model") or fallback_model), entry.get("usage"))
                )
    return tuple(row for row in rows if spent(row))


@dataclass
class StreamReader:
    """Reads pi's stdout a line at a time: each record worth keeping goes to the trace in the
    shape `adapters/common/trace.py` reads facts from, and the run's model calls, turns and
    final reply are kept."""

    trace: TraceWriter
    model: str
    #: One row per model call that spent tokens, in order, as the stream reported them.
    calls: list[UsageRow] = field(default_factory=list)
    model_calls: int = 0
    turns: int = 0
    tool_calls: int = 0
    final: dict[str, Any] = field(default_factory=dict)

    def __call__(self, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            if line.strip():
                self.trace.write("stdout", {"text": line})
            return
        kind = event["type"]
        if kind in _QUIET:
            return
        if kind == "session":
            self.trace.write("session", {"id": str(event.get("id", ""))})
        elif kind == "message_end":
            self._message(event.get("message"))
        elif kind == "tool_execution_start":
            self.tool_calls += 1
            self.trace.write(
                "tool_use",
                {
                    "name": str(event.get("toolName", "")),
                    "id": str(event.get("toolCallId", "")),
                    "input": _json(event.get("args")),
                },
            )
        elif kind == "tool_execution_end":
            result = event.get("result")
            content = result.get("content") if isinstance(result, Mapping) else None
            self.trace.write(
                "tool_result",
                {
                    "name": str(event.get("toolName", "")),
                    "id": str(event.get("toolCallId", "")),
                    "is_error": event.get("isError") is True,
                    "output": content_text(content),
                },
            )
        elif kind == "turn_end":
            self.turns += 1
        elif kind in ("agent_end", "agent_settled"):
            self.trace.write(
                kind, {k: _json(v) for k, v in event.items() if k not in ("type", "messages")}
            )
        else:
            self.trace.write(kind, {k: _json(v) for k, v in event.items() if k != "type"})

    def _message(self, message: object) -> None:
        if not isinstance(message, Mapping):
            return
        role = message.get("role")
        text = content_text(message.get("content"))
        if role == "system":
            self.trace.write("system", _system_record(text, message.get("sections")))
        elif role == "user":
            self.trace.write("user", {"text": text})
        elif role == "assistant":
            self.model_calls += 1
            model = str(message.get("model") or self.model)
            row = usage_row(model, message.get("usage"))
            if spent(row):
                self.calls.append(row)
            stop = str(message.get("stopReason") or "")
            error = str(message.get("errorMessage") or "")
            self.trace.write(
                "call",
                {
                    "model": model,
                    "stop_reason": stop,
                    "error": error,
                    **{key: value for key, value in totals((row,)).items()},
                },
            )
            if text:
                self.trace.write("text", {"text": text})
            self.final = {"text": text, "stop_reason": stop, "error": error}


def _system_record(content: str, sections: object) -> dict[str, JsonValue]:
    """One system message as pi sends it: its ``content``, then each named section in order,
    joined by a blank line (pi's ``getSystemMessageText``). pi keeps the prompt in
    ``sections`` and leaves ``content`` empty; a later message replaces sections by name, and
    one it removes (``null``) is named in ``removed_sections``."""
    named = sections if isinstance(sections, Mapping) else {}
    parts = [content, *(value for value in named.values() if isinstance(value, str))]
    record: dict[str, JsonValue] = {"text": "\n\n".join(part for part in parts if part)}
    removed: list[JsonValue] = [str(name) for name, value in named.items() if value is None]
    if removed:
        record["removed_sections"] = removed
    return record


def _json(value: object) -> JsonValue:
    try:
        loaded: JsonValue = json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return str(value)
    return loaded
