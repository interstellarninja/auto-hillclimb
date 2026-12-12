"""The operator proposes: an epoch handed to the operator, handed in with ``propose``, marked
``origin: operator`` and held to held-out."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.handover import HANDED_IN_FILE, WORKCOPY_DIR
from auto_hillclimb.core.types import ClimbState
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.release import release_check, render_release
from auto_hillclimb.services.report import report_document, report_run
from auto_hillclimb.services.status import climb_status, render_status

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def operator_yaml(tmp_path: Path, *, held_out: bool = True) -> Path:
    """The fake climb with ``proposer: operator``: one epoch of two slots."""
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    folder = tmp_path / "examples"
    declared = yaml.safe_load((folder / "fake_climb.yaml").read_text("utf-8"))
    declared.pop("proposer_options")
    declared.update(id="op-climb", proposer="operator", arms_per_epoch=2)
    declared["budget"]["max_epochs"] = 1
    if not held_out:
        bench = folder / "fake_bench" / "cases.yaml"
        cases = yaml.safe_load(bench.read_text("utf-8"))
        cases["cases"] = [c for c in cases["cases"] if c["split"] != "held_out"]
        bench.write_text(yaml.safe_dump(cases), "utf-8")
    path = folder / "op_climb.yaml"
    path.write_text(yaml.safe_dump(declared), "utf-8")
    return path


def slot(run_dir: Path, name: str) -> Path:
    return run_dir / "operator" / "epoch-1" / WORKCOPY_DIR / "arms" / name


def write_arm(run_dir: Path, name: str, line: str, *, manifest: bool = True) -> None:
    prompt = slot(run_dir, name) / "tree" / "prompt.txt"
    prompt.write_text(prompt.read_text("utf-8") + line + "\n", "utf-8")
    if manifest:
        (slot(run_dir, name) / "manifest.json").write_text(
            json.dumps({"changes": f"add {line!r}", "provenance": "the operator"}), "utf-8"
        )


@pytest.fixture
def waiting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    """A climb whose epoch 1 waits on the operator."""
    runs = tmp_path / "runs"
    assert main(["run", str(operator_yaml(tmp_path)), "--runs-dir", str(runs)]) == 6
    capsys.readouterr()
    return runs / "op-climb"


@pytest.fixture
def handed(waiting: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    """The waiting climb with a1 written by the operator, handed in and run to its end."""
    write_arm(waiting, "a1", "Always cite sources. Show your steps.")
    write_arm(waiting, "a2", "Be concise.", manifest=False)
    assert main(["propose", str(waiting)]) == 0
    assert main(["run", str(waiting)]) == 0
    capsys.readouterr()
    return waiting


class TestTheEpochWaits:
    def test_given_an_operator_climb_when_run_then_it_waits_with_the_working_copy_and_one_ask(
        self, waiting: Path
    ) -> None:
        assert (slot(waiting, "a1") / "tree" / "prompt.txt").is_file()
        assert (waiting / "operator" / "epoch-1" / WORKCOPY_DIR / "ledger").is_dir()
        asks = OwnerRecord(waiting).pending()
        assert [(a.kind, a.batch, a.subject, a.person_only) for a in asks] == [
            ("propose", "epoch-1", "operator", True)
        ]
        state = FileLedger(waiting).load_state()
        assert (state.proposals, state.terminal) == ((), None)

    def test_given_the_wait_when_the_journal_is_read_then_no_proposer_call_was_reserved(
        self, waiting: Path
    ) -> None:
        keys = [e.key[0] for e in FileLedger(waiting).reservations()]
        assert "proposer" not in keys

    def test_given_the_wait_when_status_is_read_then_it_waits_and_names_propose_then_run(
        self, waiting: Path
    ) -> None:
        status = climb_status(waiting)
        assert status.phase == "waiting"
        assert status.next == (
            f"the operator edits {waiting}/operator/epoch-1/workcopy/arms, then "
            f"uv run auto-hillclimb propose {waiting}, then uv run auto-hillclimb run {waiting}"
        )

    def test_given_the_wait_when_run_again_then_it_waits_again_and_keeps_the_edits(
        self, waiting: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_arm(waiting, "a1", "Cite sources.")
        assert main(["run", str(waiting)]) == 6
        assert "hand in: uv run auto-hillclimb propose" in capsys.readouterr().out
        assert "Cite sources." in (slot(waiting, "a1") / "tree" / "prompt.txt").read_text()
        assert len(OwnerRecord(waiting).asks()) == 1

    def test_given_the_propose_ask_when_decided_then_decide_refuses_and_names_propose(
        self, waiting: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ask = OwnerRecord(waiting).pending()[0].id
        assert main(["decide", str(waiting), f"{ask}=approve"]) == 2
        assert f"auto-hillclimb propose {waiting}" in capsys.readouterr().err
        assert OwnerRecord(waiting).decisions() == []


class TestHandIn:
    def test_given_a_waiting_epoch_when_handed_in_then_the_record_and_the_answer_are_written(
        self, waiting: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_arm(waiting, "a1", "Cite sources.")
        assert main(["propose", str(waiting), "--request-id", "h1"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("epoch 1: handed in (epoch-1.operator.")
        assert "  a1  manifest.json written\n" in out
        assert f"next: uv run auto-hillclimb run {waiting}\n" in out
        record = json.loads((waiting / "operator" / "epoch-1" / HANDED_IN_FILE).read_text())
        assert (record["epoch"], record["slots"], record["by"], record["request_id"]) == (
            1,
            ["a1"],
            "person",
            "h1",
        )
        [decision] = OwnerRecord(waiting).decisions()
        assert (decision.answer, decision.by, decision.request_id) == ("approve", "person", "h1")

    def test_given_a_epoch_handed_in_when_handed_in_again_then_nothing_changes(
        self, waiting: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["propose", str(waiting)]) == 0
        before = (waiting / "operator" / "epoch-1" / HANDED_IN_FILE).read_text()
        assert main(["propose", str(waiting)]) == 0
        assert "already handed in; nothing changed" in capsys.readouterr().out
        assert (waiting / "operator" / "epoch-1" / HANDED_IN_FILE).read_text() == before
        assert len(OwnerRecord(waiting).decisions()) == 1

    def test_given_a_climb_that_waits_on_no_operator_when_handed_in_then_it_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        shutil.copytree(EXAMPLES, tmp_path / "examples")
        runs = tmp_path / "runs"
        main(["run", str(tmp_path / "examples" / "fake_climb.yaml"), "--runs-dir", str(runs)])
        assert main(["propose", str(runs / "fake-climb")]) == 2
        assert "nothing to hand in" in capsys.readouterr().err


class TestTheArmsAreMarked:
    def test_given_the_hand_in_when_run_then_the_arms_are_checked_and_marked_operator(
        self, handed: Path
    ) -> None:
        ledger = FileLedger(handed)
        rows = {(r.arm_id, r.stage): (r.status, r.origin, r.reason) for r in ledger.rows()}
        assert rows[("e1-a1", "full")] == ("scored", "operator", "")
        assert rows[("e1-a2", "check")] == ("refused", "operator", "no manifest")
        assert rows[("e1-proposer", "propose")] == ("proposed", "operator", "")
        assert rows[("e1-control", "full")][1] is None
        assert ledger.load_arm("e1-a1").origin == "operator"
        assert json.loads((handed / "arms" / "e1-a1" / "arm.json").read_text())["origin"] == (
            "operator"
        )
        assert "origin" not in json.loads((handed / "arms" / "e1-control" / "arm.json").read_text())

    def test_given_a_sandboxed_proposer_s_climb_when_recorded_then_no_line_carries_origin(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        shutil.copytree(EXAMPLES, tmp_path / "examples")
        runs = tmp_path / "runs"
        main(["run", str(tmp_path / "examples" / "fake_climb.yaml"), "--runs-dir", str(runs)])
        run_dir = runs / "fake-climb"
        assert "origin" not in (run_dir / "ledger.jsonl").read_text()
        assert "origin" not in (run_dir / "arms" / "e1-a1" / "arm.json").read_text()
        assert "origin " not in report_run(run_dir)

    def test_given_operator_arms_when_reported_then_the_report_states_the_mark_and_no_charge(
        self, handed: Path
    ) -> None:
        text = report_run(handed)
        assert (
            "origin     operator: e1-a2, e1-a1; the proposer could read the evaluation, so a "
            "winner from them is released only after a held-out confirmation; the operator's "
            "own work is outside the meter and nothing was charged for it\n"
        ) in text
        assert "[operator] add 'Always cite sources. Show your steps.'" in text
        assert "[operator] no manifest" in text
        assert "proposer $0.0000" in text
        assert report_document(handed)["operator_arms"] == ["e1-a2", "e1-a1"]

    def test_given_operator_arms_when_status_is_read_then_it_shows_the_mark(
        self, handed: Path
    ) -> None:
        status = climb_status(handed)
        assert status.operator_arms == ("e1-a2", "e1-a1")
        assert (
            "origin     operator: e1-a2, e1-a1 (the proposer could read the evaluation)\n"
            in render_status(status)
        )


class TestHeldToHeldOut:
    def test_given_an_operator_climb_with_no_held_out_cases_when_run_then_it_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        declared = operator_yaml(tmp_path, held_out=False)
        assert main(["run", str(declared), "--runs-dir", str(runs)]) == 2
        err = capsys.readouterr().err
        assert "hands each epoch to the operator" in err
        assert "has no held-out cases" in err
        assert not (runs / "op-climb" / "climb.json").exists()

    def test_given_a_winner_confirmed_on_held_out_when_checked_then_it_is_clear_with_the_mark(
        self, handed: Path
    ) -> None:
        check = release_check(handed)
        assert (check.winner, check.operator_arms, check.blocked) == ("e1-a1", ("e1-a1",), "")
        assert (
            "origin     operator: e1-a1 (the proposer could read the evaluation; released only "
            "after a held-out confirmation)\n"
        ) in render_release(check)

    def test_given_an_operator_lineage_with_no_held_out_score_when_checked_then_it_is_blocked(
        self, handed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # The record of a climb that ran no held-out set: its winner has no held-out score.
        ledger = FileLedger(handed)
        state = ledger.load_state()
        ledger.save_state(ClimbState.model_validate({**state.model_dump(), "held_out": {}}))
        check = release_check(handed)
        assert check.blocked == (
            "the lineage holds arm(s) the operator wrote (origin operator: e1-a1) and the "
            "proposer could read the evaluation; such a winner is released only after a "
            "held-out confirmation, and none was recorded for e1-a1"
        )
        assert main(["release-check", str(handed)]) == 5
        assert main(["release", str(handed)]) == 5
        assert "origin operator: e1-a1" in capsys.readouterr().out

    def test_given_an_earlier_climb_with_an_unconfirmed_operator_winner_then_it_blocks_this_one(
        self, handed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        earlier = tmp_path / "earlier" / "op-climb"
        shutil.copytree(handed, earlier)
        ledger = FileLedger(earlier)
        state = ledger.load_state()
        ledger.save_state(ClimbState.model_validate({**state.model_dump(), "held_out": {}}))
        runs = tmp_path / "plain"
        shutil.copytree(EXAMPLES, tmp_path / "plain-examples")
        main(["run", str(tmp_path / "plain-examples" / "fake_climb.yaml"), "--runs-dir", str(runs)])
        check = release_check(runs / "fake-climb", [earlier])
        assert check.operator_arms == ("e1-a1",)
        assert check.blocked.startswith("the lineage holds arm(s) the operator wrote")

    def test_given_a_confirmed_operator_winner_when_approved_then_the_answer_names_the_mark(
        self, handed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["release", str(handed)]) == 0
        asked = capsys.readouterr().out
        assert "; origin operator: e1-a1 (the proposer could read the evaluation)" in asked
        ask = next(a.id for a in OwnerRecord(handed).pending() if a.kind == "release")
        assert main(["decide", str(handed), f"{ask}=approve"]) == 0
        assert main(["release", str(handed)]) == 0
        assert (
            "origin operator: e1-a1 (the proposer could read the evaluation); confirmed on the "
            "held-out set\n"
        ) in capsys.readouterr().out


class TestInteractive:
    def test_given_an_operator_climb_when_driven_interactively_then_it_waits_on_propose(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        declared = operator_yaml(tmp_path)
        assert main(["interactive", str(declared), "--runs-dir", str(runs)]) == 6
        out = capsys.readouterr().out
        assert "[propose]" in out
        assert f"hand in: uv run auto-hillclimb propose {runs / 'op-climb'}" in out
        write_arm(runs / "op-climb", "a1", "Always cite sources.")
        assert main(["propose", str(runs / "op-climb")]) == 0
        assert main(["interactive", str(runs / "op-climb")]) == 6
        pending = OwnerRecord(runs / "op-climb").pending()
        assert [(a.kind, a.subject) for a in pending] == [("review_arms", "e1-a1")]
