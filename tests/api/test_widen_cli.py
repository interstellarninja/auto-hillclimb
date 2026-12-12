"""The widen command: exit 0 and the child's declaration written, exit 2 when refused."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import load_climb
from tests.support import CITES, make_climb, run_climb


class TestWidenCommand:
    async def test_given_a_narrowed_climb_when_widened_then_the_child_is_written(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"id": "narrow", "case_ids": ("c1", "c2")}
        )
        await run_climb(climb, run, script=[[CITES]])
        argv = ["widen", str(run), "--id", "wide", "--case", "c1", "--case", "c2", "--case", "c3"]
        assert main(argv) == 0
        path = run / "widen" / "wide" / "climb.yaml"
        assert capsys.readouterr().out == f"wrote {path} from e1-a1 of narrow, on 3 cases\n"
        assert load_climb(path).case_ids == ("c1", "c2", "c3")

    def test_given_no_run_directory_when_widened_then_it_exits_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["widen", str(tmp_path), "--id", "wide"]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: DecisionRefused: {tmp_path} is not a run directory: "
            "it has no climb.json\n"
        )
