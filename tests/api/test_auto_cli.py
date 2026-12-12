"""Auto steering at the command line: the bundled fake goal and scripted driver, paused at the
promotion hold, answered by a person through `decide` and `approve`, then ended."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from auto_hillclimb.adapters.drivers.scripted import ScriptedDriver, load_script
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose_driver, load_goal
from auto_hillclimb.core.auto import DriverStep, DriverView
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.goals import GoalRecord, goal_dir
from tests.support import METER

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def copy_examples(tmp: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp / "examples", ignore=shutil.ignore_patterns("runs"))
    return tmp / "examples"


class TestAutoCommand:
    def test_given_the_fake_goal_when_run_then_it_pauses_at_promotion_and_a_person_ends_it(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        examples = copy_examples(tmp_path)
        runs = tmp_path / "runs"
        argv = [
            "auto",
            str(examples / "fake_goal.yaml"),
            "--driver",
            f"scripted:{examples / 'fake_driver.yaml'}",
            "--runs-dir",
            str(runs),
        ]
        assert main(argv) == 6
        out = capsys.readouterr().out
        assert "paused: step 3: the release hold waits for a person" in out
        (ask,) = OwnerRecord(runs / "fake-goal-c2").pending()
        assert main(["decide", str(runs / "fake-goal-c2"), f"{ask.id}=approve"]) == 0
        assert main(["release", str(runs / "fake-goal-c2")]) == 0
        assert (runs / "fake-goal-c2" / "release" / "e1-a1.patch").exists()
        capsys.readouterr()
        assert main(argv) == 0
        assert capsys.readouterr().out.endswith(
            "  step 4: stop: done\n"
            "ended: done: the incumbent was confirmed and a person answered the release\n"
        )
        assert [e.status for e in GoalRecord(goal_dir(runs, "fake-goal")).entries()] == [
            "started",
            "started",
            "asked",
            "done",
        ]

    def test_given_an_unknown_driver_when_run_then_it_is_refused_before_anything_is_written(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        examples = copy_examples(tmp_path)
        code = main(
            [
                "auto",
                str(examples / "fake_goal.yaml"),
                "--driver",
                "oracle:x",
                "--runs-dir",
                str(tmp_path / "runs"),
            ]
        )
        assert code == 2
        assert "unknown driver 'oracle'; registered: agent, scripted" in capsys.readouterr().err
        assert not (tmp_path / "runs").exists()


class TestScriptedDriver:
    async def test_given_a_script_when_asked_past_its_end_then_it_stops(
        self, tmp_path: Path
    ) -> None:
        examples = copy_examples(tmp_path)
        goal, _ = load_goal(examples / "fake_goal.yaml")
        driver = compose_driver(f"scripted:{examples / 'fake_driver.yaml'}", goal, METER)
        assert isinstance(driver, ScriptedDriver)
        steps = load_script(examples / "fake_driver.yaml").steps
        view = DriverView(
            goal_id=goal.id,
            goal=goal.goal,
            step=len(steps) + 1,
            max_steps=goal.max_steps,
            cap_usd=goal.cap_usd,
            committed_usd=0.0,
            driver_spent_usd=0.0,
            left_usd=goal.cap_usd,
            templates={},
        )
        turn = await driver.step(view)
        assert (turn.step, turn.cost_usd) == (
            DriverStep(kind="stop", reason="the script has no more steps"),
            0.0,
        )
