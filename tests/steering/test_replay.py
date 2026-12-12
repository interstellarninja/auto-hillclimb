"""Replay on hand-written run directories: no adapter is called and nothing is run."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.thresholds import UNCONFIRMED
from auto_hillclimb.core.types import CaseResult, Climb, LedgerRow, Split, Terminal
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.replay import (
    EpochVerdict,
    render_replay,
    replay_run,
)
from tests.support import make_climb

CASES = tuple(f"c{i}" for i in range(1, 10))
TRIALS = (0, 1, 2)
WON = Terminal(kind="reported", reason="a winner cleared the noise reading", winner_id="e1-a1")
UNCONFIRMED_WON = WON.model_copy(update={"reason": UNCONFIRMED})


def cells(
    arm: str,
    *,
    failing: tuple[tuple[str, int], ...] = (),
    cases: tuple[str, ...] = CASES,
    split: Split = "full",
) -> list[CaseResult]:
    return [
        CaseResult(
            arm_id=arm,
            case_id=case,
            trial=trial,
            route="capabilities",
            split=split,
            status="scored",
            reward=0.0 if (case, trial) in failing else 1.0,
            agent_cost_usd=0.01,
        )
        for case in cases
        for trial in TRIALS
    ]


def row(arm: str, stage: str, epoch: int, **fields: object) -> LedgerRow:
    kind = "base" if arm.startswith("base") else "candidate"
    parent = None if arm == "base" else "base"
    return LedgerRow.model_validate(
        {
            "arm_id": arm,
            "parent_id": parent,
            "kind": kind,
            "epoch": epoch,
            "stage": stage,
            "status": "scored",
            "fingerprint": arm,
            **fields,
        }
    )


def pass_hat_k(tmp_path: Path, **update: object) -> Climb:
    climb = make_climb(tmp_path, max_epochs=1, trials=3)
    return climb.model_copy(update={"aggregate": "pass_hat_k", "min_effect": 0.1, **update})


def write_run(
    run: Path,
    climb: Climb,
    results: list[CaseResult],
    rows: list[LedgerRow],
    terminal: Terminal,
    noise_reading: float | None,
) -> Path:
    ledger = FileLedger(run)
    ledger.declare(climb, benchmark_hash="b", scorer_hash="s")
    for result in results:
        ledger.append_case(result)
    for entry in rows:
        ledger.record(entry)
    ledger.save_state(ledger.load_state().model_copy(update={"noise_reading": noise_reading}))
    ledger.finish(terminal)
    return run


def one_case_winner(tmp_path: Path, *, repeat_fails: str) -> Path:
    """The rules epoch in small: base fails c1 once, its repeat fails ``repeat_fails`` once,
    e1-a1 passes every cell and is selected; the held-out case is passed by both."""
    results = [
        *cells("base", failing=(("c1", 0),)),
        *cells("base-repeat", failing=((repeat_fails, 0),)),
        *cells("e1-a1"),
        *cells("base", cases=("h1",), split="held_out"),
        *cells("e1-a1", cases=("h1",), split="held_out"),
    ]
    rows = [
        row("base", "baseline", 0),
        row("base-repeat", "baseline", 0),
        row("e1-a1", "full", 1, selected=True),
        row("base", "finalise", 1),
        row("e1-a1", "finalise", 1),
    ]
    return write_run(tmp_path / "run", pass_hat_k(tmp_path), results, rows, WON, 0.0)


def no_held_out_winner(tmp_path: Path, recorded: Terminal) -> Path:
    """e1-a1 wins the full run of a climb that scored no held-out case."""
    results = [
        *cells("base", failing=(("c1", 0),)),
        *cells("base-repeat", failing=(("c1", 0),)),
        *cells("e1-a1"),
    ]
    rows = [
        row("base", "baseline", 0),
        row("base-repeat", "baseline", 0),
        row("e1-a1", "full", 1, selected=True),
    ]
    return write_run(tmp_path / "run", pass_hat_k(tmp_path), results, rows, recorded, 0.0)


class TestReplayUnconfirmedWinner:
    def test_given_an_old_winner_with_no_held_out_when_replayed_then_it_reads_unconfirmed(
        self, tmp_path: Path
    ) -> None:
        replay = replay_run(no_held_out_winner(tmp_path, WON))
        assert (replay.reproduces_record, replay.changed) == (True, True)
        assert (replay.old.terminal, replay.new.terminal) == (WON, UNCONFIRMED_WON)

    def test_given_an_unconfirmed_winner_on_record_when_replayed_then_both_rules_reproduce_it(
        self, tmp_path: Path
    ) -> None:
        replay = replay_run(no_held_out_winner(tmp_path, UNCONFIRMED_WON))
        assert (replay.reproduces_record, replay.changed) == (True, False)
        assert (replay.old.terminal, replay.new.terminal) == (UNCONFIRMED_WON, UNCONFIRMED_WON)


class TestReplayNoise:
    def test_given_an_a_a_pair_flipping_two_cases_when_replayed_then_the_new_rule_keeps_none(
        self, tmp_path: Path
    ) -> None:
        replay = replay_run(one_case_winner(tmp_path, repeat_fails="c7"))
        assert (replay.reproduces_record, replay.changed) == (True, True)
        assert (replay.old.noise_reading, replay.old.terminal) == (0.0, WON)
        assert replay.new.noise_reading == pytest.approx(2 / 9)
        assert replay.new.noise_cases == ("c1", "c7")
        assert replay.new.terminal == Terminal(
            kind="reported", reason="no arm cleared the noise reading"
        )
        assert [r.winner_id for r in replay.new.epochs] == [None]


class TestReplayHeldOut:
    def test_given_a_winner_the_held_out_set_does_not_repeat_when_replayed_then_it_is_unconfirmed(
        self, tmp_path: Path
    ) -> None:
        # The repeat fails the same cell as the base: no case disagrees and the floor is zero.
        replay = replay_run(one_case_winner(tmp_path, repeat_fails="c1"))
        assert replay.new.noise_reading == 0.0
        assert replay.new.epochs == (
            EpochVerdict(
                epoch=1,
                prior_incumbent_id="base",
                winner_id="e1-a1",
                reason=(
                    "e1-a1 leads base by +0.1111, more than the noise reading 0.0000 and at "
                    "least the minimum effect 0.1000"
                ),
            ),
        )
        assert replay.new.terminal == Terminal(
            kind="reported",
            reason=(
                "e1-a1 cleared the noise reading and did not beat the base on the held-out "
                "set (1.0000 against 1.0000), so it is not the winner"
            ),
        )
        assert replay.old.terminal == WON


class TestReplayInconclusive:
    def test_given_a_cell_the_judge_could_not_mark_when_replayed_then_the_climb_reports(
        self, tmp_path: Path
    ) -> None:
        unmarked = cells("base")[0].model_copy(
            update={"status": "crashed", "reward": None, "error": "BenchmarkError: no verdict"}
        )
        results = [unmarked, *cells("base")[1:]]
        failed = Terminal(
            kind="failed",
            reason="BaselineFailed: the base arm was not scored on every case: base crashed",
        )
        climb = pass_hat_k(tmp_path, noise_reading="none", control=False)
        run = write_run(
            tmp_path / "run",
            climb,
            results,
            [row("base", "baseline", 0, status="crashed")],
            failed,
            None,
        )
        replay = replay_run(run)
        assert (replay.reproduces_record, replay.old.terminal) == (True, failed)
        assert replay.new.inconclusive == ("base c1#0",)
        assert replay.new.terminal == Terminal(
            kind="reported",
            reason="the noise reading was not measured, so no arm could be selected",
        )

    def test_given_a_cell_that_could_not_be_staged_when_replayed_then_it_still_fails(
        self, tmp_path: Path
    ) -> None:
        unstaged = cells("base")[0].model_copy(
            update={
                "status": "crashed",
                "reward": None,
                "cost_estimated": True,
                "error": "BenchmarkError: building the image timed out",
            }
        )
        failed = Terminal(
            kind="failed",
            reason="BaselineFailed: the base arm was not scored on every case: base crashed",
        )
        climb = pass_hat_k(tmp_path, noise_reading="none", control=False)
        run = write_run(
            tmp_path / "run",
            climb,
            [unstaged, *cells("base")[1:]],
            [row("base", "baseline", 0, status="crashed")],
            failed,
            None,
        )
        replay = replay_run(run)
        assert (replay.old.terminal, replay.new.terminal) == (failed, failed)
        assert (replay.new.inconclusive, replay.estimated_usd) == ((), 0.01)


class TestReplayUnfinished:
    def test_given_a_climb_left_with_no_terminal_when_replayed_then_neither_rule_invents_one(
        self, tmp_path: Path
    ) -> None:
        crashed = cells("base")[0].model_copy(
            update={"status": "crashed", "reward": None, "cost_estimated": True}
        )
        ledger = FileLedger(tmp_path / "run")
        ledger.declare(pass_hat_k(tmp_path), benchmark_hash="b", scorer_hash="s")
        for result in (crashed, *cells("base")[1:], *cells("base-repeat")):
            ledger.append_case(result)
        replay = replay_run(tmp_path / "run")
        assert (replay.recorded, replay.old.terminal, replay.new.terminal) == (None, None, None)
        assert replay.reproduces_record


class TestReplayLeader:
    def test_given_an_old_stopped_climb_naming_its_incumbent_when_replayed_then_it_is_the_leader(
        self, tmp_path: Path
    ) -> None:
        old = Terminal(kind="stopped", reason="the spend cap was reached", winner_id="e1-a1")
        results = [*cells("base"), *cells("base-repeat"), *cells("e1-a1")]
        rows = [
            row("base", "baseline", 0),
            row("base-repeat", "baseline", 0),
            row("e1-a1", "full", 1, selected=True),
        ]
        run = write_run(tmp_path / "run", make_climb(tmp_path), results, rows, old, 0.0)
        replay = replay_run(run)
        assert replay.reproduces_record
        assert replay.new.terminal == Terminal(
            kind="stopped", reason="the spend cap was reached", leader_id="e1-a1"
        )
        assert "stopped, winner none, leader e1-a1: the spend cap was reached" in render_replay(
            replay
        )


class TestReplayVerifierStrength:
    def test_given_a_one_case_lead_and_a_judge_calibrated_unblind_when_replayed_then_none_wins(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        replay = replay_run(run, verifier="judge_calibrated_unblind")
        assert (replay.old.noise_reading, replay.new.noise_reading) == (0.0, 0.0)
        assert (replay.old.verifier_margin, replay.new.verifier_margin) == (0.0, 0.05)
        assert replay.new.verifier == "judge_calibrated_unblind"
        assert [r.winner_id for r in replay.old.epochs] == ["e1-a1"]
        assert [r.winner_id for r in replay.new.epochs] == [None]
        assert replay.changed

    def test_given_a_declared_verifier_when_replayed_with_another_then_the_declared_one_holds(
        self, tmp_path: Path
    ) -> None:
        results = [
            *cells("base", failing=(("c1", 0),)),
            *cells("base-repeat", failing=(("c1", 0),)),
            *cells("e1-a1"),
        ]
        rows = [
            row("base", "baseline", 0),
            row("base-repeat", "baseline", 0),
            row("e1-a1", "full", 1, selected=True),
        ]
        climb = pass_hat_k(tmp_path, verifier="test")
        run = write_run(tmp_path / "run", climb, results, rows, WON, 0.0)
        replay = replay_run(run, verifier="judge_uncalibrated")
        assert (replay.new.verifier, replay.new.verifier_margin) == ("test", 0.0)
        assert replay.new.terminal == UNCONFIRMED_WON

    def test_given_the_command_with_a_verifier_when_replayed_then_the_margin_is_printed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        assert main(["replay", "--verifier", "judge_calibrated_unblind", str(run)]) == 0
        out = capsys.readouterr().out
        assert "  verifier   judge_calibrated_unblind (margin 0.0500)" in out.splitlines()


class TestReplayCommand:
    def test_given_a_run_directory_when_replayed_then_both_rules_are_printed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c7")
        assert main(["replay", str(run)]) == 0
        out = capsys.readouterr().out
        assert out == render_replay(replay_run(run)) + "\n"
        assert out.splitlines()[-2:] == [
            "the recorded rule reproduces the record: yes",
            "the verdict changes under the current rule: yes",
        ]

    def test_given_a_replay_when_run_then_the_run_directory_is_not_written(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c7")
        before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
        replay_run(run)
        assert {p: p.read_bytes() for p in run.rglob("*") if p.is_file()} == before


class TestReplayDeclared:
    """A recorded climb re-read under fields it did not declare, for the current rule only."""

    def test_given_thresholds_its_winner_misses_when_replayed_then_the_current_rule_keeps_none(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        declared: dict[str, JsonValue] = {
            "thresholds": [{"metric": "fact:cited", "op": ">=", "value": 1.0}],
            "win_rule": "both",
        }
        replay = replay_run(run, declare=declared)
        assert (replay.reproduces_record, replay.old.terminal) == (True, WON)
        assert replay.new.declared == ("thresholds", "win_rule")
        assert [r.winner_id for r in replay.new.epochs] == [None]
        assert replay.new.epochs[0].reason.endswith("and reaches every threshold")

    def test_given_a_declared_field_that_is_not_a_climb_field_when_replayed_then_refused(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        with pytest.raises(ClimbRefused, match="not a field a replay may declare: budget"):
            replay_run(run, declare={"budget": {}})

    def test_given_the_command_with_a_declaration_file_when_run_then_it_is_read(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        path = tmp_path / "declare.yaml"
        path.write_text(
            "win_rule: both\nthresholds:\n  - {metric: 'fact:cited', op: '>=', value: 1}\n"
        )
        assert main(["replay", str(run), "--declare", str(path)]) == 0
        assert "declared   thresholds, win_rule" in capsys.readouterr().out

    def test_given_a_declaration_file_with_the_old_goal_key_when_run_then_it_reads_as_win_rule(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        path = tmp_path / "declare.yaml"
        path.write_text("goal: both\nthresholds:\n  - {metric: 'fact:cited', op: '>=', value: 1}\n")
        assert main(["replay", str(run), "--declare", str(path)]) == 0
        assert "declared   thresholds, win_rule" in capsys.readouterr().out
