from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.core.types import CaseResult, Climb
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import compare_runs, paired_difference, report_run
from tests.support import CITES, OUTSIDE, Killed, SpyTarget, make_climb, run_climb

EXPECTED = """\
climb      test-climb
target     fake   benchmark fake   route capabilities   reward criterion_pass_rate   topology race
terminal   reported: a winner cleared the noise reading
winner     v1 (e1-a1)
versions   v0 (base), v1 (e1-a1)
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.1540 of $1.00   (agent $0.1400, judge $0.0140, proposer $0.0000)

arm          parent  epoch  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    3      0.1111  -        1/8       0.0330
base-repeat  base    0      baseline  scored    3      0.1111  +0.0000  1/8       0.0330
e1-proposer  base    1      propose   proposed  0      -       -        0/0       0.0000  2 arm(s) proposed
e1-a2        base    1      check     refused   0      -       -        0/0       0.0000  outside the surface: scorer.py
e1-control   base    1      full      scored    3      0.1111  +0.0000  1/8       0.0330
e1-a1        base    1      full      scored*   3      0.5000  +0.3889  4/8       0.0330  a change

* promoted: the epoch's winner, the next harness. 'vs base' is the paired
  difference in reward over the cells both arms scored.

epoch 1: e1-a1 leads base by +0.3889, more than the noise reading 0.0000 and at least the minimum effect 0.0200
arm         lead     reward 95%    pass rate 95%  McNemar p  note
e1-control  +0.0000  0.000..0.333  0.022..0.471   1.000
e1-a1       +0.3889  0.333..0.667  0.215..0.785   0.250

held-out set (scored once, at finalise):
arm    reward  criteria  status
base   0.0000  0/2       scored
e1-a1  0.5000  1/2       scored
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
        await run_climb(make_climb(tmp_path, max_epochs=1), run, script=[[CITES, OUTSIDE]])
        assert report_run(run) == EXPECTED

    async def test_given_only_the_run_directory_when_reported_then_the_report_is_the_same(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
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
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"noise_reading": "none", "control": False}
        )
        await run_climb(climb, run, script=[[CITES]])
        lines = report_run(run).splitlines()
        assert lines[2:5] == [
            "terminal   reported: the noise reading was not measured, so no arm could be selected",
            "winner     none",
            "noise      not measured   (the base arm was scored once; no arm can be selected)",
        ]
        assert [line.split()[0] for line in lines[8:11]] == ["base", "e1-proposer", "e1-a1"]

    async def test_given_a_declared_verifier_when_reported_then_its_class_and_margin_are_shown(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"verifier": "judge_calibrated_unblind"}
        )
        await run_climb(climb, run, script=[[CITES]])
        assert report_run(run).splitlines()[6] == (
            "verifier   judge_calibrated_unblind   (the keep rule adds 0.0500 to the noise "
            "reading and the minimum effect)"
        )

    async def test_given_a_quarantined_case_when_reported_then_the_case_set_and_reason_are_shown(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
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
fake    test-climb  e1-control   scored  1/8       0.1111  0.0300   0.0030   0
fake    test-climb  e1-a1        scored  4/8       0.5000  0.0300   0.0030   0       a change
fake    second      base         scored  1/8       0.1111  0.0300   0.0030   0
fake    second      e1-a1        scored  4/8       0.5000  0.0300   0.0030   0       a change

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
        await run_climb(make_climb(first, max_epochs=1), first / "run", script=[[CITES]])
        single = make_climb(second, max_epochs=1).model_copy(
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
            cell("e1-a1", "c1", 0, 1.0),
            cell("e1-a1", "c1", 1, 1.0),
        ]
        lines = group_table(climb, {"c1": "a", "c2": "b"}, ["base", "e1-a1"], results)
        assert lines[1] == "by rule (pass^k / single-run rate, development cells):"
        body = "\n".join(lines)
        assert "0.000 / 0.500" in body and "1.000 / 1.000" in body
        assert "0.500 / 0.750" in body  # base, all cases


class TestRunTable:
    def test_given_cells_in_the_order_they_finished_when_tabled_then_they_read_by_arm_and_case(
        self,
    ) -> None:
        from auto_hillclimb.services.report import run_table

        def cell(arm: str, case: str, trial: int) -> CaseResult:
            return CaseResult(
                arm_id=arm,
                case_id=case,
                trial=trial,
                route="capabilities",
                split="held_out" if case.startswith("h") else "full",
                status="scored",
                reward=1.0,
                facts={"steps": 1},
            )

        finished = [
            cell("base", "h1", 0),
            cell("base", "c2", 1),
            cell("e1-a1", "c1", 0),
            cell("base", "c2", 0),
            cell("base", "c1", 0),
        ]
        rows = [line.split()[:3] for line in run_table(finished)[3:]]
        assert rows == [
            ["base", "c1", "0"],
            ["base", "c2", "0"],
            ["base", "c2", "1"],
            ["base", "h1", "0"],
            ["e1-a1", "c1", "0"],
        ]


def test_given_thresholds_when_reported_then_the_goal_and_bars_are_one_line(
    tmp_path: Path,
) -> None:
    from auto_hillclimb.core.types import ClimbState, Threshold
    from auto_hillclimb.services.report import render_report

    climb = make_climb(tmp_path).model_copy(
        update={
            "win_rule": "both",
            "thresholds": (Threshold(metric="gate:safe", op="<=", value=0.0, hard=True),),
        }
    )
    state = ClimbState(climb_id=climb.id, climb_fingerprint=climb.fingerprint())
    report = render_report(climb, state, (), ())
    assert "win rule   both; thresholds gate:safe <= 0 (hard)" in report


def test_given_an_arm_that_crashed_on_a_case_when_reported_then_vs_base_is_paired_and_lead_is_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The two columns cli.md's report section explains: paired over shared cells, and the
    arm's mean over its scored cells less the incumbent's over all of its own."""
    import yaml

    from auto_hillclimb.api.cli import main

    root = Path(__file__).resolve().parents[2]
    shutil.copytree(root / "examples", tmp_path / "examples")
    declared = yaml.safe_load((tmp_path / "examples" / "fake_climb.yaml").read_text("utf-8"))
    declared["target_options"] = {"faults": [{"kind": "crash", "case": "c2", "arm": "e1-a2"}]}
    crash = tmp_path / "examples" / "crash.yaml"
    crash.write_text(yaml.safe_dump(declared), "utf-8")
    assert main(["run", str(crash), "--runs-dir", str(tmp_path / "runs")]) == 0
    text = capsys.readouterr().out
    lines = text.splitlines()
    # The attempts table: arm, parent, epoch, stage, status, cells, reward, vs base, ...
    [attempt] = [
        w
        for w in (line.split() for line in lines)
        if w[:5] == ["e1-a2", "base", "1", "full", "crashed"]
    ]
    # The epoch's table: arm, lead, ..., note.
    [standing] = [
        line.split()
        for line in lines
        if line.startswith("e1-a2 ") and line.endswith("not comparable: crashed")
    ]
    assert (attempt[7], standing[1]) == ("+0.3333", "+0.3889")


class TestWidenedLinks:
    """A widened climb's report names the narrowed climb it came from, and the narrowed
    climb's report names each climb widened from it, run or only declared."""

    async def test_given_a_widened_child_when_both_are_reported_then_each_names_the_other(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        narrow = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"id": "narrow", "case_ids": ("c1", "c2")}
        )
        await run_climb(narrow, runs / "narrow", script=[[CITES]])
        body = narrow.model_dump(mode="json")
        body.update(
            id="wide",
            case_ids=[],
            widened_from={"climb": "narrow", "arm_id": "e1-a1", "case_ids": ["c1", "c2"]},
        )
        await run_climb(Climb.model_validate(body), runs / "wide", script=[[CITES]])
        declared = runs / "narrow" / "widen" / "wide-2"
        declared.mkdir(parents=True)
        (declared / "climb.yaml").write_text(yaml.safe_dump({**body, "id": "wide-2"}), "utf-8")
        assert [
            line for line in report_run(runs / "narrow").splitlines() if line.startswith("widened")
        ] == ["widened    to wide, wide-2 (declared)"]
        assert [
            line for line in report_run(runs / "wide").splitlines() if line.startswith("widened")
        ] == ["widened    from narrow e1-a1 on 2 case(s), to every case"]

    async def test_given_no_widened_climb_when_reported_then_no_line_is_added(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path), run)
        assert "widened" not in report_run(run)
