"""The operator's commands: ``status`` on one climb and on a runs folder."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run
from auto_hillclimb.services.status import START_GRACE_S, climb_status, render_status, wait_for
from tests.api.test_interactive_cli import climb_yaml

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def declaration(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    return tmp_path / "examples" / "fake_climb.yaml"


def _at(run_dir: Path) -> str:
    return str(FileLedger(run_dir).events()[-1]["at"])


class TestStatus:
    def test_given_a_paused_climb_when_status_is_read_then_it_says_paused_and_how_to_resume(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        capsys.readouterr()
        run_dir = runs / "fake-climb"
        code = main(["status", str(run_dir)])
        assert (code, capsys.readouterr().out) == (
            0,
            "climb      fake-climb\n"
            "phase      paused\n"
            "winner     none\n"
            "epoch      0 of 2\n"
            "spend      $0.0330 of $1.00\n"
            "asks       none\n"
            f"last event baseline at {_at(run_dir)}\n"
            f"next       uv run auto-hillclimb run {run_dir}\n",
        )

    def test_given_an_ended_climb_when_status_is_read_then_it_names_the_terminal_and_winner(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        run_dir = runs / "fake-climb"
        code = main(["status", str(run_dir)])
        assert (code, capsys.readouterr().out) == (
            0,
            "climb      fake-climb\n"
            "phase      ended: reported (a winner cleared the noise reading)\n"
            "winner     v2 (e2-a1)\n"
            "epoch      2 of 2\n"
            "spend      $0.5060 of $1.00\n"
            "asks       none\n"
            f"last event terminal at {_at(run_dir)}\n"
            "next       nothing: the climb ended\n",
        )

    def test_given_an_interactive_climb_at_its_review_when_read_then_it_waits_with_the_asks(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path)), "--runs-dir", str(runs)])
        capsys.readouterr()
        status = climb_status(runs / "owner-climb")
        assert (
            status.phase,
            [(a.batch, a.kind, a.subject) for a in status.asks],
            status.epoch,
            status.next,
        ) == (
            "waiting",
            [("epoch-1", "review_arms", "e1-a1"), ("epoch-1", "review_arms", "e1-a2")],
            1,
            f"uv run auto-hillclimb decide {runs / 'owner-climb'} "
            "ASK=approve | ASK=refuse:REASON ..., "
            f"then uv run auto-hillclimb interactive {runs / 'owner-climb'}",
        )

    def test_given_a_live_process_holding_the_lock_when_read_then_it_says_running(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        (runs / "locks" / "held.lock").write_text(
            json.dumps({"climb": "fake-climb", "pid": os.getpid()}), "utf-8"
        )
        status = climb_status(runs / "fake-climb")
        assert (status.phase, status.pid) == ("running", os.getpid())

    def test_given_a_halted_runs_folder_when_read_then_the_halt_is_named(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        main(["halt", "--runs-dir", str(runs), "--reason", "a key leaked"])
        status = climb_status(runs / "fake-climb")
        assert (status.halted, status.next) == (
            "a key leaked",
            "a person clears the halt first: "
            f"uv run auto-hillclimb halt --runs-dir {runs} --clear; "
            f"then uv run auto-hillclimb run {runs / 'fake-climb'}",
        )

    def test_given_a_runs_folder_when_listed_then_one_line_per_climb(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        (runs / "goals").mkdir()
        capsys.readouterr()
        code = main(["status", "--runs-dir", str(runs)])
        assert (code, capsys.readouterr().out) == (
            0,
            "climb       phase            epoch  spend          asks  last event\n"
            "fake-climb  ended: reported  2/2    $0.5060/$1.00  0     terminal\n",
        )

    def test_given_a_runs_folder_as_the_run_directory_when_read_then_it_is_refused_with_the_fix(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        assert main(["status", str(runs)]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: FileNotFoundError: {runs} is not a run directory: it has no "
            f"climb.json; to list the climbs under a runs folder: uv run auto-hillclimb status "
            f"--runs-dir {runs}\n"
        )

    def test_given_no_runs_folder_when_listed_then_it_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["status", "--runs-dir", str(tmp_path / "none")]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: FileNotFoundError: {tmp_path / 'none'} is not a runs folder: "
            "no such directory\n"
        )


def _document(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, object]:
    code = main([*argv, "--json"])
    return code, json.loads(capsys.readouterr().out)


class TestJson:
    def test_given_a_climb_when_status_is_read_as_json_then_it_is_the_status_record(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        run_dir = runs / "fake-climb"
        expected = climb_status(run_dir).model_dump(mode="json")
        assert _document(capsys, "status", str(run_dir)) == (0, expected)
        assert _document(capsys, "status", "--runs-dir", str(runs)) == (
            0,
            {"runs_dir": str(runs), "halted": None, "climbs": [expected]},
        )

    def test_given_a_climb_when_reported_as_json_then_the_spend_adds_up_to_the_scoreboard(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        code, document = _document(capsys, "report", str(runs / "fake-climb"))
        assert isinstance(document, dict)
        assert (code, document["spend"], len(document["attempts"])) == (
            0,
            {
                "agent_usd": 0.46,
                "judge_usd": 0.046,
                "proposer_usd": 0.0,
                "classifier_usd": 0.0,
                "lost_usd": 0.0,
                "total_usd": 0.506,
                "cap_usd": 1.0,
            },
            len(FileLedger(runs / "fake-climb").rows()),
        )

    def test_given_a_climb_when_replayed_as_json_then_it_reproduces_with_exit_zero(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        code, document = _document(capsys, "replay", str(runs / "fake-climb"))
        assert isinstance(document, dict)
        assert (code, document["reproduces_record"], document["replays"][0]["changed"]) == (
            0,
            True,
            False,
        )

    def test_given_an_interactive_pause_when_asks_are_read_as_json_then_each_is_listed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path)), "--runs-dir", str(runs)])
        capsys.readouterr()
        run_dir = runs / "owner-climb"
        code, document = _document(capsys, "asks", str(run_dir))
        assert (code, document) == (
            0,
            {
                "run_dir": str(run_dir),
                "asks": [a.model_dump(mode="json") for a in climb_status(run_dir).asks],
            },
        )


class Clock:
    """A clock that moves only when the wait sleeps, running ``then`` at each sleep."""

    def __init__(self, then: Callable[[int], None] = lambda n: None) -> None:
        self.now = 0.0
        self.sleeps = 0
        self.then = then

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.now += seconds
        self.then(self.sleeps)


def _hold_lock(runs: Path) -> Path:
    lock = runs / "locks" / "held.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({"climb": "fake-climb", "pid": os.getpid()}), "utf-8")
    return lock


class TestWait:
    def test_given_an_ended_climb_when_waited_on_then_it_returns_at_once_with_zero(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        run_dir = runs / "fake-climb"
        assert main(["status", str(run_dir), "--wait", "--timeout", "5"]) == 0
        assert capsys.readouterr().out == render_status(climb_status(run_dir))

    def test_given_a_climb_waiting_on_a_person_when_waited_on_then_it_exits_six(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path)), "--runs-dir", str(runs)])
        capsys.readouterr()
        assert main(["status", str(runs / "owner-climb"), "--wait"]) == 6

    def test_given_a_running_climb_when_it_runs_to_its_end_then_the_wait_returns_it_ended(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        lock = _hold_lock(runs)

        def finish(sleeps: int) -> None:
            if sleeps == 2:
                lock.unlink()
                main(["run", str(declaration), "--runs-dir", str(runs)])

        clock = Clock(finish)
        waited = wait_for(runs / "fake-climb", 60, clock=clock, sleep=clock.sleep)
        assert (waited.status.phase, waited.status.terminal, waited.timed_out, clock.sleeps) == (
            "ended",
            "reported",
            False,
            2,
        )

    def test_given_a_running_climb_that_stops_at_a_pause_when_waited_on_then_it_returns_paused(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        lock = _hold_lock(runs)
        clock = Clock(lambda n: lock.unlink() if n == 1 else None)
        waited = wait_for(runs / "fake-climb", 60, clock=clock, sleep=clock.sleep)
        assert (waited.status.phase, waited.timed_out, clock.sleeps) == ("paused", False, 1)

    def test_given_a_climb_still_running_at_the_timeout_when_waited_on_then_it_times_out(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        _hold_lock(runs)
        clock = Clock()
        waited = wait_for(runs / "fake-climb", 5, poll_s=1, clock=clock, sleep=clock.sleep)
        assert (waited.status.phase, waited.timed_out, clock.now) == ("running", True, 5.0)

    def test_given_a_running_climb_when_waited_on_at_the_cli_with_no_time_then_it_exits_seven(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        _hold_lock(runs)
        capsys.readouterr()
        assert main(["status", str(runs / "fake-climb"), "--wait", "--timeout", "0"]) == 7

    def test_given_a_paused_climb_nothing_starts_when_waited_on_then_it_returns_after_the_grace(
        self, declaration: Path, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        clock = Clock()
        waited = wait_for(runs / "fake-climb", None, clock=clock, sleep=clock.sleep)
        assert (waited.status.phase, waited.timed_out, clock.now) == (
            "paused",
            False,
            START_GRACE_S,
        )

    def test_given_a_run_directory_never_made_when_waited_on_then_it_is_refused_after_the_grace(
        self, tmp_path: Path
    ) -> None:
        clock = Clock()
        with pytest.raises(FileNotFoundError):
            wait_for(tmp_path / "none", None, clock=clock, sleep=clock.sleep)
        assert clock.now == START_GRACE_S

    def test_given_wait_with_no_run_directory_when_parsed_then_it_is_a_usage_error(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as raised:
            main(["status", "--wait"])
        assert raised.value.code == 2
        assert capsys.readouterr().err.endswith(
            "error: --wait and --timeout take a run directory\n"
        )


class TestResumeFromRunDirectory:
    def test_given_a_paused_climb_when_run_from_its_run_directory_then_it_ends_as_if_never_paused(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        whole, paused = tmp_path / "whole", tmp_path / "paused"
        main(["run", str(declaration), "--runs-dir", str(whole)])
        main(["run", str(declaration), "--runs-dir", str(paused), "--max-cells", "3"])
        capsys.readouterr()
        run_dir = paused / "fake-climb"
        code = main(["run", str(run_dir)])
        assert (code, capsys.readouterr().out) == (
            0,
            report_run(run_dir) + f"\nrun directory: {run_dir}\n",
        )
        assert [r.model_dump(exclude={"wall_time_s"}) for r in FileLedger(run_dir).rows()] == [
            r.model_dump(exclude={"wall_time_s"}) for r in FileLedger(whole / "fake-climb").rows()
        ]

    def test_given_an_interactive_climb_when_resumed_from_its_run_directory_then_it_goes_on(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path, max_epochs=1)), "--runs-dir", str(runs)])
        run_dir = runs / "owner-climb"
        main(["decide", str(run_dir), "epoch-1.e1-a1=approve", "epoch-1.e1-a2=refuse:short"])
        capsys.readouterr()
        # Reported, with the person-only release ask open: waiting on a person.
        assert main(["interactive", str(run_dir)]) == 6
        assert climb_status(run_dir).phase == "ended"

    def test_given_an_edited_climb_json_when_resumed_then_the_stored_fingerprint_refuses_it(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        stored = runs / "fake-climb" / "climb.json"
        stored.write_text(stored.read_text().replace('"cap_usd": 1.0', '"cap_usd": 9.0'))
        capsys.readouterr()
        assert main(["run", str(runs / "fake-climb")]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: ClimbDrift: {stored} was edited after the climb was declared\n"
        )

    @pytest.mark.parametrize(
        ("argv", "error"),
        [
            (["{runs}"], "{runs} is not a run directory: it has no climb.json"),
            (
                ["{runs}/renamed"],
                "{runs}/renamed holds climb fake-climb; a run directory is <runs-dir>/<climb id>",
            ),
            (
                ["{runs}/fake-climb", "--runs-dir", "{runs}/other"],
                "{runs}/fake-climb is not under --runs-dir {runs}/other; leave --runs-dir out",
            ),
        ],
    )
    def test_given_a_folder_that_cannot_be_resumed_when_run_then_it_is_refused(
        self,
        declaration: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        argv: list[str],
        error: str,
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        shutil.copytree(runs / "fake-climb", runs / "renamed")
        capsys.readouterr()
        assert main(["run", *(a.format(runs=runs) for a in argv)]) == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: ClimbRefused: {error.format(runs=runs)}\n"
        )


class TestAsksPath:
    def test_given_a_path_that_is_not_a_run_directory_when_asks_are_read_then_it_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["asks", str(tmp_path / "typo")]) == 2
        assert capsys.readouterr() == (
            "",
            f"auto-hillclimb: FileNotFoundError: {tmp_path / 'typo'} is not a run directory or "
            "a goal folder: it has no climb.json or goal.json\n",
        )

    def test_given_a_goal_folder_with_no_hold_when_asks_are_read_then_nothing_waits(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        goal = tmp_path / "goal"
        (goal / "goal.json").parent.mkdir()
        (goal / "goal.json").write_text("{}", "utf-8")
        assert main(["asks", str(goal)]) == 0
        assert capsys.readouterr().out == "nothing to decide\n"


@pytest.fixture
def paused_owner_climb(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    runs = tmp_path / "runs"
    main(["interactive", str(climb_yaml(tmp_path)), "--runs-dir", str(runs)])
    capsys.readouterr()
    return runs / "owner-climb"


def _lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


class TestIdempotency:
    def test_given_a_tell_with_an_id_when_repeated_then_one_message_is_kept_and_it_says_so(
        self, paused_owner_climb: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["tell", str(paused_owner_climb), "note be thorough", "--request-id", "t-1"]
        assert (main(argv), main(argv)) == (0, 0)
        assert capsys.readouterr().out == (
            "m1 queued (enqueue)\n"
            "m1 already recorded (queued) under --request-id t-1; nothing changed\n"
        )
        assert [m["request_id"] for m in _lines(paused_owner_climb / "messages.jsonl")] == ["t-1"]

    def test_given_a_rejected_tell_with_an_id_when_repeated_then_it_exits_as_the_first_did(
        self, paused_owner_climb: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["tell", str(paused_owner_climb), "set cap_usd 9", "--request-id", "t-2"]
        assert (main(argv), main(argv)) == (2, 2)
        assert len(_lines(paused_owner_climb / "messages.jsonl")) == 1

    def test_given_an_arm_with_an_id_when_repeated_then_one_arm_is_queued(
        self, paused_owner_climb: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        mine = tmp_path / "mine"
        mine.mkdir()
        (mine / "prompt.txt").write_text("Cite.\n", "utf-8")
        argv = ["arm", str(paused_owner_climb), str(mine), "--changes", "cite"]
        argv += ["--provenance", "me", "--request-id", "a-1"]
        assert (main(argv), main(argv)) == (0, 0)
        assert capsys.readouterr().out.splitlines()[1] == (
            "m1 already recorded (queued) under --request-id a-1; nothing changed"
        )
        assert sorted(p.name for p in (paused_owner_climb / "owner" / "arms").iterdir()) == ["m1"]

    def test_given_an_outcome_with_an_id_when_repeated_then_one_line_is_kept(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        argv = ["outcome", str(runs / "fake-climb"), "--arm", "e2-a1", "--reward", "0"]
        argv += ["--source", "review", "--at", "2026-12-10T00:00:00+00:00", "--request-id", "o-1"]
        assert (main(argv), main(argv)) == (0, 0)
        assert (
            capsys.readouterr().out == "already recorded under --request-id o-1; nothing changed\n"
        )
        assert [o["request_id"] for o in _lines(runs / "fake-climb" / "outcomes.jsonl")] == ["o-1"]

    def test_given_a_decide_with_an_id_when_repeated_then_nothing_more_is_written(
        self, paused_owner_climb: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["decide", str(paused_owner_climb), "epoch-1.e1-a1=approve", "--request-id", "d-1"]
        assert (main(argv), main(argv)) == (0, 0)
        (decision,) = _lines(paused_owner_climb / "decisions.jsonl")
        assert capsys.readouterr().out.splitlines()[1] == (
            f"{decision['ask_id']}: already recorded approve under --request-id d-1; "
            "nothing changed"
        )

    def test_given_several_answers_one_refused_when_decided_then_none_is_written(
        self, paused_owner_climb: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["decide", str(paused_owner_climb), "epoch-1.e1-a1=approve", "epoch-1.e1-a2=refuse:"]
        assert main(argv) == 2
        assert capsys.readouterr().err == (
            "auto-hillclimb: DecisionRefused: a refusal needs a reason\n"
        )
        assert not (paused_owner_climb / "decisions.jsonl").exists()

    def test_given_no_id_when_a_message_is_recorded_then_its_line_has_no_request_id(
        self, paused_owner_climb: Path
    ) -> None:
        main(["tell", str(paused_owner_climb), "note be thorough"])
        main(["decide", str(paused_owner_climb), "epoch-1.e1-a1=approve"])
        lines = [
            *_lines(paused_owner_climb / "messages.jsonl"),
            *_lines(paused_owner_climb / "decisions.jsonl"),
        ]
        assert [("request_id" in line) for line in lines] == [False, False]


class TestWaitTimeoutLine:
    def test_given_a_paused_climb_when_the_wait_times_out_then_the_line_says_paused_not_running(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        capsys.readouterr()
        assert main(["status", str(runs / "fake-climb"), "--wait", "--timeout", "0"]) == 7
        err = capsys.readouterr().err
        assert err == (
            "timed out after 0 s with the climb paused, not running: no process took its lock "
            "during the wait; its next line says what moves it on\n"
        )

    def test_given_a_running_climb_when_the_wait_times_out_then_the_line_says_running(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "3"])
        _hold_lock(runs)
        capsys.readouterr()
        assert main(["status", str(runs / "fake-climb"), "--wait", "--timeout", "0"]) == 7
        assert capsys.readouterr().err == (
            "timed out after 0 s with the climb still running: wait again\n"
        )
