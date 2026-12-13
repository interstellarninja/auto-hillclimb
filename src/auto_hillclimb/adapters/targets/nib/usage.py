"""nib's ``--json`` stream (JSON Lines on stdout), read into trace records and usage.

content_delta {text}     streamed text; ignored (``response`` carries the whole)
reasoning {text}         the model's reasoning text
tool_call {...}          one tool call (field names read leniently: not yet seen in a run)
tool_result {...}        what it returned
response {text}          the final answer
error {message}          nib could not finish
usage {prompt_tokens, completion_tokens, total_tokens, turns}   the last line; one total
                         for the whole run, so usage rows are ``per_run``
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import JsonValue

from auto_hillclimb.adapters.common.trace import TraceWriter
from auto_hillclimb.adapters.common.usage import count, totals
from auto_hillclimb.core.types import UsageRow

__all__ = ["StreamReader", "totals"]


def _first(event: Mapping[str, Any], *names: str) -> Any:
    return next((event[n] for n in names if n in event), None)


def _json(value: object) -> JsonValue:
    try:
        loaded: JsonValue = json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return str(value)
    return loaded


@dataclass
class StreamReader:
    trace: TraceWriter
    model: str
    tool_calls: int = 0
    turns: int = 0
    response: str | None = None
    errors: list[str] = field(default_factory=list)
    usage: UsageRow | None = None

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
        if kind == "content_delta":
            return
        if kind == "tool_call":
            self.tool_calls += 1
            self.trace.write(
                "tool_use",
                {
                    "name": str(_first(event, "name", "tool") or ""),
                    "id": str(_first(event, "id", "tool_call_id") or self.tool_calls),
                    "input": _json(_first(event, "args", "arguments", "input")),
                },
            )
        elif kind == "tool_result":
            output = _first(event, "output", "result", "content", "text")
            self.trace.write(
                "tool_result",
                {
                    "name": str(_first(event, "name", "tool") or ""),
                    "id": str(_first(event, "id", "tool_call_id") or self.tool_calls),
                    "is_error": bool(_first(event, "is_error", "error")),
                    "output": output if isinstance(output, str) else json.dumps(_json(output)),
                },
            )
        elif kind == "reasoning":
            if str(event.get("text", "")).strip():
                self.trace.write("reasoning", {"text": str(event["text"])})
        elif kind == "response":
            self.response = str(event.get("text", ""))
            self.trace.write("text", {"text": self.response})
        elif kind == "error":
            self.errors.append(str(event.get("message", ""))[:300])
            self.trace.write("error", {"message": self.errors[-1]})
        elif kind == "usage":
            self.turns = count(event.get("turns"))
            self.usage = UsageRow(
                model=self.model,
                input_tokens=count(event.get("prompt_tokens")),
                output_tokens=count(event.get("completion_tokens")),
            )
            self.trace.write(
                "call",
                {"model": self.model, "stop_reason": "", "error": "", **totals((self.usage,))},
            )
        else:
            self.trace.write(kind, {k: _json(v) for k, v in event.items() if k != "type"})
