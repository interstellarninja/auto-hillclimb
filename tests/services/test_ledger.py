from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.core.errors import ClimbDrift, LedgerConflict, TerminalAlreadyWritten
from auto_hillclimb.core.types import (
    Arm,
    CaseResult,
    ClimbState,
    FileChange,
    LedgerRow,
    Manifest,
    Terminal,
)
from auto_hillclimb.services.ledger import FileLedger
from tests.support import make_climb


def case(arm: str = "base", case_id: str = "c1", trial: int = 0) -> CaseResult:
    return CaseResult(
        arm_id=arm,
        case_id=case_id,
        trial=trial,
        route="capabilities",
        split="full",
        status="scored",
        reward=0.5,
        agent_cost_usd=0.01,
    )


def row(arm: str = "base", status: str = "scored", stage: str = "baseline") -> LedgerRow:
    return LedgerRow.model_validate(
        {
            "arm_id": arm,
            "parent_id": None,
            "kind": "base",
            "epoch": 0,
            "stage": stage,
            "status": status,
            "fingerprint": "f",
        }
    )


def declared(tmp_path: Path) -> FileLedger:
    ledger = FileLedger(tmp_path / "run")
    ledger.declare(make_climb(tmp_path), benchmark_hash="b", scorer_hash="s")
    return ledger


class TestFileLedgerDeclare:
    def test_given_a_new_run_when_declared_then_the_climb_and_its_hash_are_written(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        ledger = FileLedger(tmp_path / "run")
        stored = ledger.declare(climb, benchmark_hash="b", scorer_hash="s")
        assert stored == climb.model_copy(update={"benchmark_hash": "b", "scorer_hash": "s"})
        assert ledger.load_climb() == stored
        assert ledger.load_state() == ClimbState(
            climb_id="test-climb", climb_fingerprint=stored.fingerprint()
        )

    def test_given_a_pinned_hash_when_declared_then_the_pin_is_kept(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(update={"benchmark_hash": "pinned"})
        stored = FileLedger(tmp_path / "run").declare(climb, benchmark_hash="b", scorer_hash="s")
        assert (stored.benchmark_hash, stored.scorer_hash) == ("pinned", "s")

    def test_given_the_same_declaration_when_declared_again_then_the_stored_one_is_returned(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        again = ledger.declare(make_climb(tmp_path), benchmark_hash="moved", scorer_hash="moved")
        assert (again.benchmark_hash, again.scorer_hash) == ("b", "s")

    def test_given_a_changed_declaration_when_declared_again_then_it_is_refused_by_field(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        changed = make_climb(tmp_path, cap_usd=50.0, arms_per_epoch=9)
        with pytest.raises(ClimbDrift, match=r"climb\.json: arms_per_epoch, budget$"):
            ledger.declare(changed, benchmark_hash="b", scorer_hash="s")

    def test_given_an_edited_climb_file_when_declared_again_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        path = tmp_path / "run" / "climb.json"
        edited = json.loads(path.read_text())
        edited["budget"]["cap_usd"] = 50.0
        path.write_text(json.dumps(edited))
        with pytest.raises(ClimbDrift, match="was edited after the climb was declared"):
            ledger.declare(make_climb(tmp_path, cap_usd=50.0), benchmark_hash="b", scorer_hash="s")


class TestFileLedgerState:
    def test_given_a_saved_state_when_loaded_then_it_is_equal_and_no_temp_file_is_left(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        state = ledger.load_state().model_copy(
            update={"noise_reading": 0.25, "incumbent_id": "e1-a1"}
        )
        ledger.save_state(state)
        assert ledger.load_state() == state
        assert sorted(p.name for p in (tmp_path / "run").iterdir()) == [
            "climb.json",
            "state.json",
        ]

    def test_given_a_climb_when_finished_then_the_terminal_is_in_the_state_and_one_event(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        terminal = Terminal(kind="reported", reason="done", winner_id="e1-a1")
        assert ledger.finish(terminal) == terminal
        assert ledger.load_state().terminal == terminal
        assert [(e["event"], e["kind"], e["winner_id"]) for e in ledger.events()] == [
            ("terminal", "reported", "e1-a1")
        ]

    def test_given_a_finished_climb_when_finished_again_then_no_second_terminal_is_written(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        first = ledger.finish(Terminal(kind="stopped", reason="cap"))
        with pytest.raises(TerminalAlreadyWritten, match="already ended as stopped"):
            ledger.finish(Terminal(kind="reported"))
        assert ledger.load_state().terminal == first
        assert [e["event"] for e in ledger.events()] == ["terminal"]


class TestFileLedgerCases:
    def test_given_appended_cases_when_read_then_they_come_back_in_order(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        results = [case(), case(case_id="c2"), case(arm="e1-a1", trial=1)]
        for result in results:
            ledger.append_case(result)
        assert ledger.case_results() == results

    def test_given_no_cases_file_when_read_then_it_is_empty(self, tmp_path: Path) -> None:
        assert declared(tmp_path).case_results() == []

    def test_given_a_torn_last_line_when_read_then_it_is_left_out(self, tmp_path: Path) -> None:
        ledger = declared(tmp_path)
        ledger.append_case(case())
        with (tmp_path / "run" / "cases.jsonl").open("a") as handle:
            handle.write('{"arm_id": "base", "case_id": "c2", "tri')
        assert ledger.case_results() == [case()]

    def test_given_a_torn_last_line_when_appended_then_the_tear_is_cut_first(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        ledger.append_case(case())
        with (tmp_path / "run" / "cases.jsonl").open("a") as handle:
            handle.write('{"arm_id": "base", "case_id": "c2", "tri')
        ledger.append_case(case(case_id="c3"))
        assert ledger.case_results() == [case(), case(case_id="c3")]


class TestFileLedgerRows:
    def test_given_a_new_attempt_when_recorded_then_the_row_is_written(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        assert ledger.record(row()) is True
        assert ledger.rows() == [row()]

    def test_given_a_recorded_attempt_when_recorded_again_then_there_is_still_one_row(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        ledger.record(row())
        assert ledger.record(row()) is False
        assert ledger.rows() == [row()]

    def test_given_a_recorded_attempt_when_another_status_is_offered_then_it_is_a_conflict(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        ledger.record(row())
        with pytest.raises(LedgerConflict, match="recorded as scored; a second row says crashed"):
            ledger.record(row(status="crashed"))
        assert ledger.rows() == [row()]

    def test_given_a_epoch_row_when_the_finalise_row_is_recorded_then_both_are_kept(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        ledger.record(row())
        assert ledger.record(row(stage="finalise")) is True
        assert ledger.rows() == [row(), row(stage="finalise")]


class TestFileLedgerArms:
    def test_given_a_saved_arm_when_loaded_then_it_is_equal_and_its_diff_is_on_disk(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        arm = Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            diff="--- a/x\n+++ b/x\n",
            files=(FileChange(path="x", content="new\n"),),
            manifest=Manifest(changes="c", provenance="p"),
            fingerprint="f",
        )
        ledger.save_arm(arm)
        folder = tmp_path / "run" / "arms" / "e1-a1"
        assert ledger.load_arm("e1-a1") == arm
        assert (folder / "patch.diff").read_text() == "--- a/x\n+++ b/x\n"
        assert sorted(p.name for p in folder.iterdir()) == ["arm.json", "patch.diff"]

    def test_given_a_run_when_asked_for_folders_then_they_are_under_the_run(
        self, tmp_path: Path
    ) -> None:
        ledger = declared(tmp_path)
        run = tmp_path / "run"
        assert ledger.variant_dir("e1-a1") == run / "variants" / "e1-a1"
        assert ledger.cell_dir(("e1-a1", "c2", 3)) == run / "work" / "e1-a1" / "c2" / "3"
