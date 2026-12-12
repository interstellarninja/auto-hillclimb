"""Standing guards for climbs a trigger starts: a halt flag, a spend window, one climb per
target. No scheduler is involved; whatever starts ``run`` meets them first."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.standing import (
    SpendWindow,
    check_new_climb,
    climb_lock,
    halt,
    set_window,
    window_spend,
)
from tests.api.test_interactive_cli import climb_yaml
from tests.support import make_climb

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "fake_climb.yaml"


@pytest.fixture
def declaration(tmp_path: Path) -> Path:
    """The fake climb's declaration and its files, copied so each test runs its own."""
    folder = tmp_path / "decl"
    folder.mkdir()
    shutil.copy(EXAMPLE, folder / EXAMPLE.name)
    for name in ("fake_bench", "fake_harness"):
        shutil.copytree(EXAMPLE.parent / name, folder / name)
    return folder / EXAMPLE.name


class TestHalt:
    def test_given_a_halt_flag_when_a_new_climb_is_run_then_it_is_refused_and_nothing_written(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        assert main(["halt", str(runs), "--reason", "spend review"]) == 0
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 2
        assert sorted(p.name for p in runs.iterdir()) == ["HALT"]

    def test_given_a_cleared_halt_when_a_new_climb_is_run_then_it_runs(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        halt(runs, "spend review")
        assert main(["halt", str(runs), "--clear"]) == 0
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 0

    def test_given_a_halt_when_checked_then_the_reason_and_how_to_clear_are_named(
        self, tmp_path: Path
    ) -> None:
        halt(tmp_path, "a reverted winner", at="2026-12-09T10:00:00+00:00")
        with pytest.raises(ClimbRefused, match=r"halted since 2026-12-09T10:00:00.*reverted"):
            check_new_climb(tmp_path, make_climb(tmp_path / "w"))


class TestHaltOnResume:
    def test_given_a_paused_climb_when_its_folder_is_halted_then_it_does_not_resume(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        cells = len(FileLedger(runs / "fake-climb").case_results())
        halt(runs, "spend review", at="2026-12-10T10:00:00+00:00")
        capsys.readouterr()
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: ClimbRefused: {runs} is halted since 2026-12-10T10:00:00+00:00: "
            "spend review; the paused climb fake-climb resumes only once a person clears it "
            f"with `auto-hillclimb halt --runs-dir {runs} --clear`\n"
        )
        assert len(FileLedger(runs / "fake-climb").case_results()) == cells

    def test_given_a_paused_climb_under_a_halt_when_it_is_cleared_then_it_resumes_to_its_end(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        halt(runs, "spend review")
        assert main(["run", str(runs / "fake-climb")]) == 2
        assert main(["halt", "--runs-dir", str(runs), "--clear"]) == 0
        assert main(["run", str(runs / "fake-climb")]) == 0
        assert FileLedger(runs / "fake-climb").load_state().terminal is not None

    def test_given_an_ended_climb_under_a_halt_when_run_again_then_it_prints_its_terminal(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        halt(runs, "spend review")
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 0

    def test_given_a_paused_interactive_climb_under_a_halt_when_resumed_then_it_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path)), "--runs-dir", str(runs)])
        halt(runs, "spend review")
        capsys.readouterr()
        assert main(["interactive", str(runs / "owner-climb")]) == 2
        assert "resumes only once a person clears it" in capsys.readouterr().err


class TestSpendWindow:
    def test_given_a_window_already_held_when_a_new_climb_would_pass_it_then_it_is_refused(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 0
        spent = window_spend(runs, 7)
        assert spent > 0
        set_window(runs, SpendWindow(usd=spent + 0.5, days=7))
        climb = make_climb(tmp_path / "w", cap_usd=1.0)
        with pytest.raises(ClimbRefused, match="spend window"):
            check_new_climb(runs, climb)
        check_new_climb(runs, make_climb(tmp_path / "w2", cap_usd=0.4))

    def test_given_climbs_declared_before_the_window_when_counted_then_they_are_left_out(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        assert main(["run", str(declaration), "--runs-dir", str(runs)]) == 0
        later = datetime.now(UTC) + timedelta(days=8)
        assert window_spend(runs, 7, now=later) == 0.0

    def test_given_the_command_when_run_then_the_window_is_written(self, tmp_path: Path) -> None:
        assert main(["window", str(tmp_path), "--usd", "20", "--days", "7"]) == 0
        assert json.loads((tmp_path / "spend-window.json").read_text("utf-8")) == {
            "usd": 20.0,
            "days": 7.0,
        }


class TestClimbLock:
    def test_given_another_live_climb_on_the_target_when_locked_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path / "w")
        other = climb.model_copy(update={"id": "another-climb"})
        with climb_lock(tmp_path, climb) as path:
            with (
                pytest.raises(ClimbRefused, match="already runs on target fake"),
                climb_lock(tmp_path, other),
            ):
                pass
            assert path.exists()
        assert not path.exists()

    def test_given_a_lock_left_by_a_dead_process_when_locked_then_it_is_taken_over(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path / "w")
        with climb_lock(tmp_path, climb) as path:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"climb": "another-climb", "pid": 2**22 + os.getpid()}))
        with climb_lock(tmp_path, climb) as taken:
            assert json.loads(taken.read_text("utf-8"))["climb"] == climb.id
