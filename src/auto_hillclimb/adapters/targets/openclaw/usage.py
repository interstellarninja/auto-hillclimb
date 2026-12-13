"""What one openclaw run spent and did, read from two places it writes on its own:

    envelope    the JSON ``agent exec --json`` prints when the turn ends: the final reply, the
                status, and the run's token totals (``usage``: input, output, cacheRead,
                cacheWrite), its assistant turns and its tool summary
    transcript  the agent's SQLite store under the state folder
                (``agents/<id>/agent/openclaw-agent.sqlite``, table ``transcript_events``):
                one ``message`` event per user, assistant and tool-result message, each
                assistant message with the ``usage`` of its own model call

The transcript gives one usage row per model call, so a model priced by the length of each
prompt is priced call by call, and the cell's trace. The envelope's totals are the
cross-check, and the fallback when the store cannot be read. An event openclaw stored
compressed (``event_zstd``: a large tool result, for one) is read with the first zstd reader
this machine has (`zstd_reader`): Python's own ``compression.zstd`` (3.14), the ``zstandard``
package when it is installed, else the ``zstd`` command on ``PATH``. None is a dependency of
this package. A message event that cannot be read is counted, never guessed at, and the trace
says how to read the next one (`ZSTD_FIX`). Events that are not messages (openclaw
marks messages in ``message_role``) are not read: the system prompt, stored compressed on every
run, is one.
"""

from __future__ import annotations

import functools
import importlib
import json
import shutil
import sqlite3
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from pydantic import JsonValue

from auto_hillclimb.adapters.common.usage import camel_row, content_text, spent, totals
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "AGENT_DB",
    "ZSTD_FIX",
    "Transcript",
    "call_rows",
    "count",
    "envelope_row",
    "provider_error",
    "read_transcript",
    "totals",
    "trace_records",
    "unreadable_fix",
    "zstd_reader",
]

AGENT_DB: Final = "openclaw-agent.sqlite"
#: What a trace says when it lacks events for want of a zstd reader (`unreadable_fix`).
ZSTD_FIX: Final = (
    "events openclaw stored compressed were not read, so this trace lacks them: before the "
    "next run put the zstd command on PATH, or install the zstandard package, or run on "
    "Python 3.14 or later"
)
#: The longest the ``zstd`` command may take over one event.
_ZSTD_TIMEOUT_S: Final = 10.0


def count(value: object) -> int:
    """A token count as a whole number; anything else is 0."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, float) and value.is_integer():
        return max(int(value), 0)
    return 0


@dataclass
class Transcript:
    """The ``message`` events of every session in the store, in the order written."""

    messages: list[dict[str, Any]] = field(default_factory=list)
    #: Events that were stored compressed and could not be read here.
    unreadable: int = 0
    #: Whether a store was found and read at all.
    found: bool = False
    #: The zstd reader this machine has (`zstd_reader`); "" for none.
    reader: str = ""


@functools.cache
def zstd_reader() -> tuple[str, Callable[[bytes], bytes]] | None:
    """What reads a zstd frame here, and its name: Python's own module (3.14), the
    ``zstandard`` package, else the ``zstd`` command on ``PATH`` (one short process per
    event, given the bytes on its input and nothing else). None when this machine has none."""
    try:
        own: Callable[[bytes], bytes] = importlib.import_module("compression.zstd").decompress
        return "compression.zstd", own
    except ImportError:
        pass
    try:
        package = importlib.import_module("zstandard")
    except ImportError:
        pass
    else:
        # A stream, so a frame that does not state its size is read too.
        return "the zstandard package", lambda data: bytes(
            package.ZstdDecompressor().decompressobj().decompress(data)
        )
    command = shutil.which("zstd")
    if command is None:
        return None

    @functools.lru_cache(maxsize=256)
    def unpack(data: bytes) -> bytes:
        # Cached: the cost ceiling's watch reads the same store many times in one run.
        return subprocess.run(
            [command, "--decompress", "--stdout", "--quiet"],
            input=data,
            capture_output=True,
            check=True,
            timeout=_ZSTD_TIMEOUT_S,
        ).stdout

    return "the zstd command", unpack


def unreadable_fix(transcripts: Sequence[Transcript]) -> str:
    """`ZSTD_FIX` when a transcript left an event unread and this machine has no zstd reader;
    "" otherwise (with a reader, an unread event is one that was not zstd or not JSON)."""
    return ZSTD_FIX if any(t.unreadable and not t.reader for t in transcripts) else ""


def _events(path: Path) -> Iterator[tuple[str | None, bytes | None]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
    try:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(transcript_events)")}
        packed = "event_zstd" if "event_zstd" in columns else "NULL"
        # Only message events; openclaw stores others (its system prompt among them) compressed
        # too, and one this Python cannot read is no usage missed.
        only = " WHERE message_role IS NOT NULL" if "message_role" in columns else ""
        yield from connection.execute(
            f"SELECT event_json, {packed} FROM transcript_events{only} ORDER BY session_id, seq"
        )
    finally:
        connection.close()


def read_transcript(state_dir: Path) -> Transcript:
    """The transcript of every agent store under ``state_dir``. Empty when there is none yet
    or it cannot be read (a run still writing may hold it locked)."""
    reader = zstd_reader()
    transcript = Transcript(reader=reader[0] if reader else "")
    unpack = reader[1] if reader else None
    for path in sorted(state_dir.glob(f"agents/*/agent/{AGENT_DB}")):
        try:
            rows = list(_events(path))
        except sqlite3.Error:
            continue
        transcript.found = True
        for text, packed in rows:
            if text is None and packed is not None and unpack is not None:
                try:
                    text = unpack(bytes(packed)).decode("utf-8")
                except Exception:
                    text = None
            if text is None:
                transcript.unreadable += 1
                continue
            try:
                event = json.loads(text)
            except ValueError:
                transcript.unreadable += 1
                continue
            if (
                isinstance(event, dict)
                and event.get("type") == "message"
                and isinstance(event.get("message"), dict)
            ):
                transcript.messages.append(event["message"])
    return transcript


def _row(model: str, usage: Mapping[str, Any]) -> UsageRow:
    return camel_row(model, usage, count)


def call_rows(messages: Sequence[Mapping[str, Any]], model: str) -> tuple[UsageRow, ...]:
    """One row per assistant message that carries usage: one per model call. Rows are named
    for ``model``, the model this climb prices; what openclaw called it is in the trace."""
    rows = [
        _row(model, message["usage"])
        for message in messages
        if message.get("role") == "assistant" and isinstance(message.get("usage"), dict)
    ]
    return tuple(row for row in rows if spent(row))


def envelope_row(envelope: Mapping[str, Any], model: str) -> UsageRow | None:
    usage = envelope.get("usage")
    if not isinstance(usage, dict):
        return None
    row = _row(model, usage)
    return row if spent(row) else None


def provider_error(messages: Sequence[Mapping[str, Any]]) -> str:
    """What the provider itself answered to the last model call that failed, as openclaw stored
    it on that assistant message (``errorMessage``, e.g. ``401: {...}``); "" when none failed.
    The envelope carries only openclaw's own rewording of it."""
    for message in reversed(messages):
        if message.get("role") == "assistant" and message.get("stopReason") == "error":
            said = message.get("errorMessage")
            return said.strip() if isinstance(said, str) else ""
    return ""


def trace_records(messages: Sequence[Mapping[str, Any]]) -> list[tuple[str, dict[str, JsonValue]]]:
    """The transcript as trace records, in order: ``user``, then for each model call a
    ``call``, its ``text`` and one ``tool_use`` per tool call, and a ``tool_result`` per
    result: the kinds `trajectory_facts` reads."""
    records: list[tuple[str, dict[str, JsonValue]]] = []
    for message in messages:
        role = message.get("role")
        if role == "user":
            records.append(("user", {"text": content_text(message.get("content"))}))
        elif role == "assistant":
            usage = message.get("usage")
            records.append(
                (
                    "call",
                    {
                        "model": str(message.get("model") or ""),
                        "provider": str(message.get("provider") or ""),
                        "stop_reason": str(message.get("stopReason") or ""),
                        "usage": {
                            key: count(usage.get(key))
                            for key in ("input", "output", "cacheRead", "cacheWrite")
                        }
                        if isinstance(usage, dict)
                        else {},
                    },
                )
            )
            text = content_text(message.get("content"))
            if text.strip():
                records.append(("text", {"text": text}))
            content = message.get("content")
            for part in content if isinstance(content, list) else []:
                if isinstance(part, dict) and part.get("type") == "toolCall":
                    arguments = part.get("arguments")
                    records.append(
                        (
                            "tool_use",
                            {
                                "name": str(part.get("name") or ""),
                                "tool_call_id": str(part.get("id") or ""),
                                "input": json.loads(json.dumps(arguments, default=str))
                                if isinstance(arguments, dict)
                                else {},
                            },
                        )
                    )
        elif role == "toolResult":
            records.append(
                (
                    "tool_result",
                    {
                        "name": str(message.get("toolName") or ""),
                        "tool_call_id": str(message.get("toolCallId") or ""),
                        "is_error": message.get("isError") is True,
                        "output": content_text(message.get("content")),
                    },
                )
            )
    return records
