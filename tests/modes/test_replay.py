"""Replay on hand-written run directories: no adapter is called and nothing is run."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CaseResult, Climb, LedgerRow, Split, Terminal
from auto_hillclimb.modes.replay import (
    RoundVerdict,
    render_replay,
    render_routing,
    replay_run,
    route_run,
)
from auto_hillclimb.services.ledger import FileLedger
from tests.support import make_climb

CASES = tuple(f"c{i}" for i in range(1, 10))
TRIALS = (0, 1, 2)
WON = Terminal(kind="reported", reason="a winner cleared the noise reading", winner_id="r1-a1")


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


def row(arm: str, stage: str, round: int, **fields: object) -> LedgerRow:
    kind = "base" if arm.startswith("base") else "candidate"
    parent = None if arm == "base" else "base"
    return LedgerRow.model_validate(
        {
            "arm_id": arm,
            "parent_id": parent,
            "kind": kind,
            "round": round,
            "stage": stage,
            "status": "scored",
            "fingerprint": arm,
            **fields,
        }
    )


def pass_hat_k(tmp_path: Path, **update: object) -> Climb:
    climb = make_climb(tmp_path, max_rounds=1, trials=3)
    return climb.model_copy(update={"aggregate": "pass_hat_k", "min_effect": 0.1, **update})


def write_run(
    run: Path,
    climb: Climb,
    results: list[CaseResult],
    rows: list[LedgerRow],
    terminal: Terminal,
    noise_floor: float | None,
) -> Path:
    ledger = FileLedger(run)
    ledger.declare(climb, benchmark_hash="b", scorer_hash="s")
    for result in results:
        ledger.append_case(result)
    for entry in rows:
        ledger.record(entry)
    ledger.save_state(ledger.load_state().model_copy(update={"noise_floor": noise_floor}))
    ledger.finish(terminal)
    return run


def one_case_winner(tmp_path: Path, *, repeat_fails: str) -> Path:
    """The rules epoch in small: base fails c1 once, its repeat fails ``repeat_fails`` once,
    r1-a1 passes every cell and is selected; the held-out case is passed by both."""
    results = [
        *cells("base", failing=(("c1", 0),)),
        *cells("base-repeat", failing=((repeat_fails, 0),)),
        *cells("r1-a1"),
        *cells("base", cases=("h1",), split="held_out"),
        *cells("r1-a1", cases=("h1",), split="held_out"),
    ]
    rows = [
        row("base", "baseline", 0),
        row("base-repeat", "baseline", 0),
        row("r1-a1", "full", 1, selected=True),
        row("base", "finalise", 1),
        row("r1-a1", "finalise", 1),
    ]
    return write_run(tmp_path / "run", pass_hat_k(tmp_path), results, rows, WON, 0.0)


class TestReplayNoise:
    def test_given_an_a_a_pair_flipping_two_cases_when_replayed_then_the_new_rule_keeps_none(
        self, tmp_path: Path
    ) -> None:
        replay = replay_run(one_case_winner(tmp_path, repeat_fails="c7"))
        assert (replay.reproduces_record, replay.changed) == (True, True)
        assert (replay.old.noise_floor, replay.old.terminal) == (0.0, WON)
        assert replay.new.noise_floor == pytest.approx(2 / 9)
        assert replay.new.noise_cases == ("c1", "c7")
        assert replay.new.terminal == Terminal(
            kind="reported", reason="no arm cleared the noise reading"
        )
        assert [r.winner_id for r in replay.new.rounds] == [None]


class TestReplayHeldOut:
    def test_given_a_winner_the_held_out_set_does_not_repeat_when_replayed_then_it_is_unconfirmed(
        self, tmp_path: Path
    ) -> None:
        # The repeat fails the same cell as the base: no case disagrees and the floor is zero.
        replay = replay_run(one_case_winner(tmp_path, repeat_fails="c1"))
        assert replay.new.noise_floor == 0.0
        assert replay.new.rounds == (
            RoundVerdict(
                round=1,
                base_id="base",
                winner_id="r1-a1",
                reason=(
                    "r1-a1 leads base by +0.1111, more than the noise reading 0.0000 and at "
                    "least the minimum effect 0.1000"
                ),
            ),
        )
        assert replay.new.terminal == Terminal(
            kind="reported",
            reason=(
                "r1-a1 cleared the noise reading and did not beat the base on the held-out "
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
        old = Terminal(kind="stopped", reason="the spend cap was reached", winner_id="r1-a1")
        results = [*cells("base"), *cells("base-repeat"), *cells("r1-a1")]
        rows = [
            row("base", "baseline", 0),
            row("base-repeat", "baseline", 0),
            row("r1-a1", "full", 1, selected=True),
        ]
        run = write_run(tmp_path / "run", make_climb(tmp_path), results, rows, old, 0.0)
        replay = replay_run(run)
        assert replay.reproduces_record
        assert replay.new.terminal == Terminal(
            kind="stopped", reason="the spend cap was reached", leader_id="r1-a1"
        )
        assert "stopped, winner none, leader r1-a1: the spend cap was reached" in render_replay(
            replay
        )


class TestReplayVerifierStrength:
    def test_given_a_one_case_lead_and_a_judge_calibrated_unblind_when_replayed_then_none_wins(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        replay = replay_run(run, verifier="judge_calibrated_unblind")
        assert (replay.old.noise_floor, replay.new.noise_floor) == (0.0, 0.0)
        assert (replay.old.verifier_margin, replay.new.verifier_margin) == (0.0, 0.05)
        assert replay.new.verifier == "judge_calibrated_unblind"
        assert [r.winner_id for r in replay.old.rounds] == ["r1-a1"]
        assert [r.winner_id for r in replay.new.rounds] == [None]
        assert replay.changed

    def test_given_a_declared_verifier_when_replayed_with_another_then_the_declared_one_holds(
        self, tmp_path: Path
    ) -> None:
        results = [
            *cells("base", failing=(("c1", 0),)),
            *cells("base-repeat", failing=(("c1", 0),)),
            *cells("r1-a1"),
        ]
        rows = [
            row("base", "baseline", 0),
            row("base-repeat", "baseline", 0),
            row("r1-a1", "full", 1, selected=True),
        ]
        climb = pass_hat_k(tmp_path, verifier="test")
        run = write_run(tmp_path / "run", climb, results, rows, WON, 0.0)
        replay = replay_run(run, verifier="judge_uncalibrated")
        assert (replay.new.verifier, replay.new.verifier_margin) == ("test", 0.0)
        assert replay.new.terminal == WON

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


class TestRouteRecordedClimb:
    def test_given_a_held_out_case_every_arm_fails_alike_when_routed_then_it_is_a_case_defect(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c7")
        held = [
            r.model_copy(update={"reward": 0.0})
            for r in [
                *cells("base", cases=("h2",), split="held_out"),
                *cells("r1-a1", cases=("h2",), split="held_out"),
            ]
        ]
        for result in held:
            FileLedger(run).append_case(result)
        routing = route_run(run)
        assert [(r.round, [(c.case_id, c.route, c.signal) for c in r.cases]) for r in routing] == [
            (
                1,
                [("c1", "harness", "passed_elsewhere"), ("c7", "harness", "passed_elsewhere")],
            ),
            (
                None,
                [
                    ("c1", "harness", "passed_elsewhere"),
                    ("c7", "harness", "passed_elsewhere"),
                    ("h2", "case_defect", "same_failure_on_every_arm"),
                ],
            ),
        ]
        text = render_routing("test-climb", routing)
        assert text.splitlines()[0] == "climb      test-climb"
        assert "  h2  case_defect  same_failure_on_every_arm  6/6 cells  base, r1-a1" in text


class TestReplayDeclared:
    """A recorded climb re-read under fields it did not declare, for the current rule only."""

    def test_given_thresholds_its_winner_misses_when_replayed_then_the_current_rule_keeps_none(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c1")
        declared: dict[str, JsonValue] = {
            "thresholds": [{"metric": "fact:cited", "op": ">=", "value": 1.0}],
            "goal": "both",
        }
        replay = replay_run(run, declare=declared)
        assert (replay.reproduces_record, replay.old.terminal) == (True, WON)
        assert replay.new.declared == ("goal", "thresholds")
        assert [r.winner_id for r in replay.new.rounds] == [None]
        assert replay.new.rounds[0].reason.endswith("and reaches every threshold")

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
        path.write_text("goal: both\nthresholds:\n  - {metric: 'fact:cited', op: '>=', value: 1}\n")
        assert main(["replay", str(run), "--declare", str(path)]) == 0
        assert "declared   goal, thresholds" in capsys.readouterr().out
