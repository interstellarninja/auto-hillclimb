"""One cell's trace: a JSON line per record, with no credential's value in any of them."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Final

from pydantic import JsonValue

__all__ = ["REDACTED", "TRACE_FILE", "TraceWriter", "environment_secrets"]

TRACE_FILE: Final = "trace.jsonl"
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
