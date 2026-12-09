from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.modes.replay import render_routing, route_run
from auto_hillclimb.services.report import compare_runs, report_run
from tests.support import make_climb, run_climb

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def declaration(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    return tmp_path / "examples" / "fake_climb.yaml"


class TestCli:
    def test_given_the_example_climb_when_run_then_it_reports_a_winner_and_exits_zero(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        code = main(["run", str(declaration), "--runs-dir", str(runs)])
        out = capsys.readouterr().out
        assert code == 0
        assert out == report_run(runs / "fake-climb") + f"\nrun directory: {runs / 'fake-climb'}\n"
        assert out.splitlines()[2:4] == [
            "terminal   reported: a winner cleared the noise reading",
            "winner     r2-a1",
        ]

    def test_given_a_run_directory_when_reported_then_the_same_scoreboard_is_printed(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        code = main(["report", str(runs / "fake-climb")])
        assert (code, capsys.readouterr().out) == (0, report_run(runs / "fake-climb"))

    def test_given_a_changed_declaration_when_run_again_then_it_exits_two_with_the_reason(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        declaration.write_text(declaration.read_text().replace("cap_usd: 1.00", "cap_usd: 9.00"))
        capsys.readouterr()
        code = main(["run", str(declaration), "--runs-dir", str(runs)])
        captured = capsys.readouterr()
        assert (code, captured.out) == (2, "")
        assert captured.err == (
            "auto-hillclimb: ClimbDrift: the declaration differs from the one in "
            f"{runs / 'fake-climb' / 'climb.json'}: budget\n"
        )

    def test_given_a_folder_that_is_not_a_run_when_reported_then_it_exits_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["report", str(tmp_path)])
        assert code == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: FileNotFoundError: {tmp_path} is not a run directory: "
            "it has no climb.json\n"
        )

    def test_given_two_run_directories_when_compared_then_they_are_printed_side_by_side(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        first, second = tmp_path / "runs", tmp_path / "again"
        main(["run", str(declaration), "--runs-dir", str(first)])
        main(["run", str(declaration), "--runs-dir", str(second)])
        capsys.readouterr()
        pair = [first / "fake-climb", second / "fake-climb"]
        code = main(["report", "--compare", *(str(path) for path in pair)])
        out = capsys.readouterr().out
        assert (code, out) == (0, compare_runs(pair))
        assert out.splitlines()[0].split() == [
            *("target", "climb", "arm", "status", "criteria", "reward"),
            *("agent", "$", "judge", "$", "wall", "s", "note"),
        ]

    def test_given_no_run_directory_when_reported_then_the_usage_is_printed_and_it_exits_two(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as raised:
            main(["report"])
        assert raised.value.code == 2
        assert "report needs a run directory, or --compare" in capsys.readouterr().err


class TestRouteCommand:
    def test_given_a_run_directory_when_routed_then_each_proposer_call_and_the_end_are_printed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tmp_path / "runs" / "test-climb"
        asyncio.run(run_climb(make_climb(tmp_path, max_rounds=1), run))
        assert main(["route", str(run)]) == 0
        out = capsys.readouterr().out
        assert out == render_routing("test-climb", route_run(run)) + "\n"
        assert "before round 1's proposer call: " in out


class TestCarryOverPlan:
    def test_given_a_declared_carry_over_when_run_then_the_estimate_is_printed_first(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        text = declaration.read_text("utf-8")
        declaration.write_text(
            text + "carry_over:\n  models:\n    other: {cell_estimate_usd: 0.02}\n", "utf-8"
        )
        main(["run", str(declaration), "--runs-dir", str(tmp_path / "runs")])
        first = capsys.readouterr().out.splitlines()[0]
        assert first.startswith("carry-over plan: $")
        assert "2 arms x 3 cases x 2 trial(s) x cell estimate; other $" in first
