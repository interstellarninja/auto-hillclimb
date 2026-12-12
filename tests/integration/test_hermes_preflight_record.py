"""The shipped record of pre-flight 1's climb 3 on hermes (`examples/hermes_preflight_1/run/`),
read the way the README's offline section reads it: `report` prints the winner and the spend
the climb left, `replay` finds that the recorded rule reproduces the record, neither writes into
the folder, the README's scoreboard excerpt is the printed one, and no local path is left in the
record. Each command runs on a copy of the folder; no model is called."""

from __future__ import annotations

import contextlib
import io
import re
import shutil
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.api.command import ExitCode

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / "examples" / "hermes_preflight_1" / "run"
README = ROOT / "README.md"


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


def _run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(argv))
    return code, out.getvalue()


@pytest.fixture
def record(tmp_path: Path) -> Path:
    copy = tmp_path / "run"
    shutil.copytree(RECORD, copy)
    return copy


class TestHermesPreflightRecord:
    def test_given_the_record_when_reported_then_the_winner_and_spend_are_climb_3s(
        self, record: Path
    ) -> None:
        before = _snapshot(record)
        code, printed = _run("report", str(record))
        assert code == ExitCode.OK
        lines = printed.splitlines()
        assert "winner     v2 (e2-a3)" in lines
        assert (
            "spend      $1.3281 of $8.00   (agent $1.1904, judge $0.0000, proposer $0.1377)"
            in lines
        )
        assert _snapshot(record) == before

    def test_given_the_record_when_replayed_then_the_recorded_rule_reproduces_it(
        self, record: Path
    ) -> None:
        before = _snapshot(record)
        code, printed = _run("replay", str(record))
        assert code == ExitCode.OK
        assert "the recorded rule reproduces the record: yes" in printed.splitlines()
        assert "the verdict changes under the current rule: no" in printed.splitlines()
        assert _snapshot(record) == before

    def test_given_the_readme_when_its_offline_scoreboard_is_read_then_report_prints_it(
        self, record: Path
    ) -> None:
        section = README.read_text("utf-8").split("## Try it in a minute, offline", 1)[1]
        excerpt = re.search(r"^```\n(climb .*?)^```", section, re.M | re.S)
        assert excerpt is not None
        printed = _run("report", str(record))[1].splitlines()
        # Rows are cut after the cost column in the README: each line is a printed line's start.
        missing = [
            line
            for line in excerpt.group(1).splitlines()
            if line not in ("", "...") and not any(p.startswith(line) for p in printed)
        ]
        assert missing == []

    def test_given_the_record_when_read_then_no_local_path_or_address_is_left(self) -> None:
        local = re.compile(
            r"/[U]sers/|/home/[a-z]|/[p]rivate/|/var/folders/|~/|\.cache/|@[\w-]+\.\w"
        )
        hits = [
            name for name, body in _snapshot(RECORD).items() if local.search(body.decode("utf-8"))
        ]
        assert hits == []
