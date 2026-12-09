from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from auto_hillclimb.core.types import CaseResult
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import compare_runs, paired_difference, report_run
from tests.support import CITES, OUTSIDE, Killed, SpyTarget, make_climb, run_climb

EXPECTED = """\
climb      test-climb
target     fake   benchmark fake   route capabilities   reward criterion_pass_rate   topology race
terminal   reported: a winner cleared the noise reading
winner     r1-a1
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.1540 of $1.00   (agent $0.1400, judge $0.0140, proposer $0.0000)

arm          parent  round  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    3      0.1111  -        1/8       0.0330
base-repeat  base    0      baseline  scored    3      0.1111  +0.0000  1/8       0.0330
r1-proposer  base    1      propose   proposed  0      -       -        0/0       0.0000  2 arm(s) proposed
r1-a2        base    1      check     refused   0      -       -        0/0       0.0000  outside the surface: scorer.py
r1-control   base    1      full      scored    3      0.1111  +0.0000  1/8       0.0330
r1-a1        base    1      full      scored*   3      0.5000  +0.3889  4/8       0.0330  a change

* selected as the round's winner. 'vs base' is the paired difference in
  reward over the cells both arms scored.

round 1: r1-a1 leads base by +0.3889, more than the noise reading 0.0000 and at least the minimum effect 0.0200
arm         lead     reward 95%    pass rate 95%  McNemar p  note
r1-control  +0.0000  0.000..0.333  0.022..0.471   1.000
r1-a1       +0.3889  0.333..0.667  0.215..0.785   0.250

held-out set (scored once, at finalise):
arm    reward  criteria  status
base   0.0000  0/2       scored
r1-a1  0.5000  1/2       scored
"""  # noqa: E501


def cell(arm: str, case: str, reward: float | None, trial: int = 0) -> CaseResult:
    return CaseResult(
        arm_id=arm,
        case_id=case,
        trial=trial,
        route="capabilities",
        split="full",
        status="scored" if reward is not None else "crashed",
        reward=reward,
    )


class TestPairedDifference:
    def test_given_cells_both_arms_scored_when_paired_then_only_those_are_compared(self) -> None:
        results = [
            cell("base", "c1", 0.2),
            cell("base", "c2", 0.4),
            cell("base", "c3", 0.9),
            cell("arm", "c1", 0.5),
            cell("arm", "c2", 0.5),
            cell("arm", "c3", None),
            cell("arm", "c4", 1.0),
        ]
        difference = paired_difference(results, "arm", "base")
        assert difference is not None
        assert (round(difference[0], 6), difference[1]) == (0.2, 2)

    def test_given_no_shared_cell_when_paired_then_there_is_no_difference(self) -> None:
        assert paired_difference([cell("arm", "c1", 0.5)], "arm", "base") is None


class TestReport:
    async def test_given_a_finished_climb_when_reported_then_the_whole_scoreboard_is_printed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path, max_rounds=1), run, script=[[CITES, OUTSIDE]])
        assert report_run(run) == EXPECTED

    async def test_given_only_the_run_directory_when_reported_then_the_report_is_the_same(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1)
        await run_climb(climb, run, script=[[CITES, OUTSIDE]])
        shutil.rmtree(climb.surface.root)
        (tmp_path / "cases.yaml").unlink()
        shutil.rmtree(run / "variants")
        shutil.rmtree(run / "work")
        moved = tmp_path / "elsewhere" / "copy"
        moved.parent.mkdir()
        shutil.move(run, moved)
        assert report_run(moved) == EXPECTED

    async def test_given_an_interrupted_climb_when_reported_then_it_says_it_can_be_resumed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=2))
        assert report_run(run).splitlines()[2:6] == [
            "terminal   none yet (the climb can be resumed)",
            "winner     none",
            "noise      -   (case-by-case, base vs base-repeat)",
            "spend      $0.0220 of $1.00   (agent $0.0200, judge $0.0020, proposer $0.0000)",
        ]

    def test_given_a_folder_that_is_not_a_run_when_reported_then_it_is_an_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(FileNotFoundError, match="is not a run directory"):
            report_run(tmp_path)

    async def test_given_a_single_baseline_when_reported_then_the_noise_is_not_measured(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1).model_copy(
            update={"noise_reading": "none", "control": False}
        )
        await run_climb(climb, run, script=[[CITES]])
        lines = report_run(run).splitlines()
        assert lines[2:5] == [
            "terminal   reported: the noise reading was not measured, so no arm could be selected",
            "winner     none",
            "noise      not measured   (the base arm was scored once; no arm can be selected)",
        ]
        assert [line.split()[0] for line in lines[8:11]] == ["base", "r1-proposer", "r1-a1"]

    async def test_given_a_declared_verifier_when_reported_then_its_class_and_margin_are_shown(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1).model_copy(
            update={"verifier": "judge_calibrated_unblind"}
        )
        await run_climb(climb, run, script=[[CITES]])
        assert report_run(run).splitlines()[5] == (
            "verifier   judge_calibrated_unblind   (the keep rule adds 0.0500 to the noise "
            "reading and the minimum effect)"
        )

    async def test_given_a_quarantined_case_when_reported_then_the_case_set_and_reason_are_shown(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_rounds=1).model_copy(
            update={"quarantine": {"c3": "no tool is needed"}}
        )
        await run_climb(climb, run, script=[[CITES]])
        declared = FileLedger(run).load_climb()
        (line,) = [x for x in report_run(run).splitlines() if x.startswith("cases ")]
        assert line == (
            f"cases      set {declared.case_set_hash(declared.benchmark_hash)[:12]}, "
            f"benchmark {declared.benchmark_hash[:12]} less the quarantined: "
            "c3 (no tool is needed)"
        )


COMPARED = """\
target  climb       arm          status  criteria  reward  agent $  judge $  wall s  note
fake    test-climb  base         scored  1/8       0.1111  0.0300   0.0030   0
fake    test-climb  base-repeat  scored  1/8       0.1111  0.0300   0.0030   0
fake    test-climb  r1-control   scored  1/8       0.1111  0.0300   0.0030   0
fake    test-climb  r1-a1        scored  4/8       0.5000  0.0300   0.0030   0       a change
fake    second      base         scored  1/8       0.1111  0.0300   0.0030   0
fake    second      r1-a1        scored  4/8       0.5000  0.0300   0.0030   0       a change

test-climb: target fake, noise 0.0000, spend $0.1540 of $1.00, terminal reported
second: target fake, noise not measured, spend $0.0770 of $1.00, terminal reported

One line per arm. The runs share a task and a judge, not a noise reading:
a difference between targets here is a reading, not a result.
"""


class TestCompare:
    async def test_given_two_runs_when_compared_then_each_arm_is_one_line_with_cost_and_time(
        self, tmp_path: Path
    ) -> None:
        first, second = tmp_path / "one", tmp_path / "two"
        first.mkdir()
        second.mkdir()
        await run_climb(make_climb(first, max_rounds=1), first / "run", script=[[CITES]])
        single = make_climb(second, max_rounds=1).model_copy(
            update={"id": "second", "noise_reading": "none", "control": False}
        )
        await run_climb(single, second / "run", script=[[CITES]])
        assert compare_runs([first / "run", second / "run"]) == COMPARED

    def test_given_a_folder_that_is_not_a_run_when_compared_then_it_is_an_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(FileNotFoundError, match="is not a run directory"):
            compare_runs([tmp_path])


class TestGroupTable:
    def test_given_groups_when_tabled_then_each_arm_has_pass_hat_k_and_single_run(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.core.types import CaseResult
        from auto_hillclimb.services.report import group_table
        from tests.support import make_climb

        climb = make_climb(tmp_path).model_copy(
            update={"aggregate": "pass_hat_k", "group_key": "rule"}
        )

        def cell(arm: str, case: str, trial: int, reward: float) -> CaseResult:
            return CaseResult(
                arm_id=arm,
                case_id=case,
                trial=trial,
                route="capabilities",
                split="full",
                status="scored",
                reward=reward,
            )

        results = [
            cell("base", "c1", 0, 1.0),
            cell("base", "c1", 1, 0.0),
            cell("base", "c2", 0, 1.0),
            cell("base", "c2", 1, 1.0),
            cell("r1-a1", "c1", 0, 1.0),
            cell("r1-a1", "c1", 1, 1.0),
        ]
        lines = group_table(climb, {"c1": "a", "c2": "b"}, ["base", "r1-a1"], results)
        assert lines[1] == "by rule (pass^k / single-run rate, development cells):"
        body = "\n".join(lines)
        assert "0.000 / 0.500" in body and "1.000 / 1.000" in body
        assert "0.500 / 0.750" in body  # base, all cases


def test_given_thresholds_when_reported_then_the_goal_and_bars_are_one_line(
    tmp_path: Path,
) -> None:
    from auto_hillclimb.core.types import ClimbState, Threshold
    from auto_hillclimb.services.report import render_report

    climb = make_climb(tmp_path).model_copy(
        update={
            "goal": "both",
            "thresholds": (Threshold(metric="gate:safe", op="<=", value=0.0, hard=True),),
        }
    )
    state = ClimbState(climb_id=climb.id, climb_fingerprint=climb.fingerprint())
    report = render_report(climb, state, (), ())
    assert "goal       both; thresholds gate:safe <= 0 (hard)" in report
