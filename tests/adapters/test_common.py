from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.reading import docx_text
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, resolve_path
from auto_hillclimb.adapters.common.trace import (
    REDACTED,
    TRACE_FILE,
    TraceWriter,
    environment_secrets,
)
from auto_hillclimb.core.errors import ClimbRefused

MEMO = """# Deviation memo

The ratio is **3.62x** against a limit of 3.50x.

| Covenant | Limit | Actual |
| --- | --- | --- |
| Leverage | 3.50x | 3.62x |

- Recalculated from the financial summary.
1. Notify the agent bank.
"""


class TestWriteDocx:
    def test_given_markdown_when_rendered_then_the_word_package_reads_back_as_its_text(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.docx"
        write_docx(MEMO, path)
        assert zipfile.is_zipfile(path)
        text = docx_text(path)
        for part in (
            "Deviation memo",
            "The ratio is 3.62x against a limit of 3.50x.",
            "Leverage",
            "Recalculated from the financial summary.",
            "Notify the agent bank.",
        ):
            assert part in text
        assert "**" not in text


class TestEnvironmentSecrets:
    def test_given_an_environment_when_read_then_credential_values_come_longest_first(
        self,
    ) -> None:
        environ = {
            "SOME_API_KEY": "key-0123456789",
            "A_TOKEN": "token-01",
            "SHORT_SECRET": "short",
            "HOME": "/somewhere/long/enough",
        }
        assert environment_secrets(environ) == ("key-0123456789", "token-01")
        assert environment_secrets(environ, also=("the-key-handed-over",)) == (
            "the-key-handed-over",
            "key-0123456789",
            "token-01",
        )


class TestTraceWriter:
    def test_given_records_when_written_then_each_is_a_numbered_line_with_no_secret(
        self, tmp_path: Path
    ) -> None:
        trace = TraceWriter(tmp_path / "cell" / TRACE_FILE, ("key-0123456789",))
        trace.write("run", {"task": "use key-0123456789", "nested": {"k": ["key-0123456789"]}})
        trace.write("tool_result", {"result": "x" * 20_005})
        trace.close()
        trace.write("after", {"ignored": True})
        lines = [json.loads(line) for line in trace.path.read_text("utf-8").splitlines()]
        assert [(line["seq"], line["kind"]) for line in lines] == [(1, "run"), (2, "tool_result")]
        assert lines[0]["task"] == f"use {REDACTED}"
        assert lines[0]["nested"] == {"k": [REDACTED]}
        assert lines[1]["result"] == "x" * 20_000 + "\n[trace: 5 more characters not kept]"


class TestOptions:
    def test_given_a_relative_path_when_resolved_then_it_is_read_against_the_folder(
        self, tmp_path: Path
    ) -> None:
        assert resolve_path("a/b.yaml", tmp_path) == str((tmp_path / "a" / "b.yaml").resolve())
        assert resolve_path(str(tmp_path / "c"), Path("/elsewhere")) == str(tmp_path / "c")
        with pytest.raises(ClimbRefused, match="a path in the declaration is missing or not text"):
            resolve_path(None, tmp_path)

    def test_given_an_option_when_read_as_a_number_then_only_a_number_passes(self) -> None:
        assert (number_option(None, "x"), number_option(2, "x"), number_option(0.5, "x")) == (
            None,
            2.0,
            0.5,
        )
        for bad in (True, "1"):
            with pytest.raises(ClimbRefused, match="x must be a number"):
                number_option(bad, "x")

    def test_given_options_when_one_is_not_known_then_it_is_refused_by_name(self) -> None:
        refuse_unknown({"model": "m"}, ("model", "sandbox"), "target_options for t")
        with pytest.raises(ClimbRefused, match="unknown target_options for t: python, zeta"):
            refuse_unknown({"zeta": 1, "python": "/x"}, ("model",), "target_options for t")
