"""Events openclaw stored compressed (``event_zstd``), read with whichever zstd reader this
machine has: Python's own (3.14), the ``zstandard`` package, or the ``zstd`` command."""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import types
from pathlib import Path

import pytest

from auto_hillclimb.adapters.targets.openclaw import usage
from auto_hillclimb.adapters.targets.openclaw.usage import (
    ZSTD_FIX,
    read_transcript,
    trace_records,
    unreadable_fix,
)

RESULT = {
    "role": "toolResult",
    "toolName": "read",
    "toolCallId": "t1",
    "content": [{"type": "text", "text": "2026-12-01 meter 4410\n2026-12-02 meter 4432\n"}],
}


def frame(data: bytes) -> bytes:
    """``data`` as one valid zstd frame: a single raw block, its size in the header."""
    assert len(data) < 256
    return (
        b"\x28\xb5\x2f\xfd"
        + bytes([0x20, len(data)])
        + ((len(data) << 3) | 1).to_bytes(3, "little")
        + data
    )


def unframe(data: bytes) -> bytes:
    assert data[:4] == b"\x28\xb5\x2f\xfd"
    return data[9:]


def store(tmp_path: Path, packed: bytes) -> Path:
    """A state folder whose store holds one tool result, compressed as ``packed``."""
    folder = tmp_path / "agents" / "main" / "agent"
    folder.mkdir(parents=True)
    db = sqlite3.connect(folder / "openclaw-agent.sqlite", isolation_level=None)
    db.execute(
        "CREATE TABLE transcript_events (session_id TEXT, seq INT, event_json TEXT, "
        "created_at INT, event_zstd BLOB, message_role TEXT)"
    )
    db.execute(
        "INSERT INTO transcript_events VALUES ('s1', 1, NULL, 0, ?, 'toolResult')", (packed,)
    )
    db.close()
    return tmp_path


PACKED = frame(json.dumps({"type": "message", "message": RESULT}).encode())


@pytest.fixture
def no_python_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    """As Python 3.12 without the ``zstandard`` package: neither module imports."""
    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    monkeypatch.setitem(sys.modules, "zstandard", None)
    usage.zstd_reader.cache_clear()


@pytest.fixture(autouse=True)
def fresh_reader() -> object:
    usage.zstd_reader.cache_clear()
    yield
    usage.zstd_reader.cache_clear()


class TestZstdReaders:
    @pytest.mark.skipif(shutil.which("zstd") is None, reason="needs the zstd command")
    @pytest.mark.usefixtures("no_python_reader")
    def test_given_only_the_zstd_command_when_read_then_a_compressed_tool_result_is_read(
        self, tmp_path: Path
    ) -> None:
        transcript = read_transcript(store(tmp_path, PACKED))
        assert (transcript.messages, transcript.unreadable) == ([RESULT], 0)
        assert transcript.reader == "the zstd command"
        assert unreadable_fix([transcript]) == ""
        assert trace_records(transcript.messages) == [
            (
                "tool_result",
                {
                    "name": "read",
                    "tool_call_id": "t1",
                    "is_error": False,
                    "output": "2026-12-01 meter 4410\n2026-12-02 meter 4432\n",
                },
            )
        ]

    @pytest.mark.usefixtures("no_python_reader")
    def test_given_the_zstandard_package_when_read_then_it_is_used_before_the_command(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class Stream:
            def decompress(self, data: bytes) -> bytes:
                return unframe(data)

        class ZstdDecompressor:
            def decompressobj(self) -> Stream:
                return Stream()

        package = types.ModuleType("zstandard")
        package.ZstdDecompressor = ZstdDecompressor  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "zstandard", package)
        monkeypatch.setattr(shutil, "which", lambda name: pytest.fail("looked for a command"))
        transcript = read_transcript(store(tmp_path, PACKED))
        assert (transcript.messages, transcript.unreadable) == ([RESULT], 0)
        assert transcript.reader == "the zstandard package"

    @pytest.mark.usefixtures("no_python_reader")
    def test_given_no_reader_when_read_then_the_event_is_counted_and_the_fix_is_named(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: None)
        transcript = read_transcript(store(tmp_path, PACKED))
        assert (transcript.messages, transcript.unreadable, transcript.reader) == ([], 1, "")
        assert unreadable_fix([transcript]) == ZSTD_FIX
        assert ZSTD_FIX == (
            "events openclaw stored compressed were not read, so this trace lacks them: before "
            "the next run put the zstd command on PATH, or install the zstandard package, or "
            "run on Python 3.14 or later"
        )

    @pytest.mark.skipif(shutil.which("zstd") is None, reason="needs the zstd command")
    @pytest.mark.usefixtures("no_python_reader")
    def test_given_a_reader_and_bytes_that_are_not_zstd_when_read_then_counted_with_no_fix(
        self, tmp_path: Path
    ) -> None:
        transcript = read_transcript(store(tmp_path, b"\x28\xb5\x2f\xfd not zstd"))
        assert (transcript.messages, transcript.unreadable) == ([], 1)
        assert unreadable_fix([transcript]) == ""
