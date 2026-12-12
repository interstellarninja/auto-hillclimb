"""Interactive steering at the command line: a person's session, and a scripted owner driving a
whole fake climb unattended through I-1 to I-5 and the message policies."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.owners.scripted import ScriptedOwner, load_script
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.decisions import (
    OwnerInstruction,
    OwnerRule,
    OwnerTurn,
    OwnerView,
    SimulatedAnswer,
    SimulatedMessage,
)
from auto_hillclimb.core.types import CellKey
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive import simulate
from tests.support import HARNESS, make_world

CITES = "Always cite sources."
STEPS = "Show your steps."


def climb_yaml(tmp: Path, *, max_epochs: int = 3) -> Path:
    root, cases = make_world(tmp)

    def arm(line: str, what: str) -> dict[str, object]:
        return {
            "append": {"prompt.txt": line},
            "manifest": {"changes": what, "provenance": "a test"},
        }

    declared = {
        "id": "owner-climb",
        "target": "fake",
        "benchmark": "fake",
        "proposer": "fake",
        "reward_id": "criterion_pass_rate",
        "arms_per_epoch": 2,
        "surface": {"kind": "prompt", "root": str(root), "include": ["prompt.txt"]},
        "budget": {
            "cap_usd": 2.0,
            "max_epochs": max_epochs,
            "case_timeout_s": 5,
            "trials": 1,
            "concurrency": 1,
            "cell_estimate_usd": 0.011,
        },
        "benchmark_options": {"path": str(cases)},
        "proposer_options": {
            "epochs": [
                [arm(CITES, "cite"), arm("Be concise.", "shorten")],
                [arm(STEPS, "steps")],
                [arm("Be brief.", "brief")],
            ]
        },
    }
    path = tmp / "climb.yaml"
    path.write_text(yaml.safe_dump(declared), "utf-8")
    return path


OWNER_SCRIPT = {
    "name": "careful-owner",
    "persona": "Reads every diff; refuses an arm that only shortens the prompt.",
    "goal": {"terminal": "reported", "winner": "any"},
    "rules": [
        {
            "kind": "review_arms",
            "subject": "e*-a2",
            "answer": "refuse",
            "reason": "shorter loses the steps",
        },
        {"kind": "review_arms", "answer": "approve"},
        {"kind": "release", "answer": "approve"},
    ],
    "try": {
        "files": {"prompt.txt": HARNESS + CITES + "\n"},
        "changes": "ask for citations",
        "provenance": "the owner's own idea",
    },
    "arms": [
        {
            "turn": 1,
            "files": {"prompt.txt": HARNESS + CITES + "\nCheck each figure twice.\n"},
            "changes": "check figures",
            "provenance": "the owner's own idea",
        }
    ],
    "messages": [
        {"turn": 1, "text": "note prefer citations over brevity"},
        {"turn": 1, "text": "cap_usd 5"},
        {"before_cell": "e2-a1", "text": "pause", "policy": "interrupt"},
    ],
    "redirect": {"turn": 2, "id": "owner-climb-child"},
}


class Watching(ScriptedOwner):
    """The scripted owner, keeping every view it was shown."""

    def __init__(self, path: Path) -> None:
        super().__init__(load_script(path))
        self.views: list[OwnerView] = []

    async def turn(self, view: OwnerView) -> OwnerTurn:
        self.views.append(view)
        return await super().turn(view)


class TestScriptedOwnerEndToEnd:
    async def test_given_a_scripted_owner_when_a_climb_is_driven_then_every_pattern_is_recorded(
        self, tmp_path: Path
    ) -> None:
        declaration = climb_yaml(tmp_path)
        script = tmp_path / "owner.yaml"
        script.write_text(yaml.safe_dump(OWNER_SCRIPT), "utf-8")
        climb = load_climb(declaration)
        built = compose(climb)
        runs = tmp_path / "runs"
        run = runs / climb.id
        owner = Watching(script)
        result = await simulate(
            climb,
            owner,
            run_dir=run,
            runs_dir=runs,
            target=built.target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
        )
        by = "simulated:careful-owner"
        # The climb ends in the owner's one valid end state, unattended.
        assert result.terminal is not None and result.terminal.kind == "reported"
        assert (result.goal_met, result.invalid) == (True, [])
        record = OwnerRecord(run)
        # I-1: one epoch with the owner's change, no proposer.
        assert result.tried is not None
        assert {r.arm_id for r in FileLedger(result.tried).rows()} >= {"e1-o1"}
        assert "e1-a1" not in {r.arm_id for r in FileLedger(result.tried).rows()}
        # I-3: each epoch's batch answered by the simulated owner, by its rules.
        reviews = {
            d.ask_id.split(".")[1]: (d.answer, d.by)
            for d in record.decisions()
            if d.ask_id.startswith("epoch-")
        }
        assert reviews == {
            "e1-a1": ("approve", by),
            "e1-a2": ("refuse", by),
            "e2-a1": ("approve", by),
        }
        rows = {r.arm_id: r for r in FileLedger(run).rows() if r.stage != "finalise"}
        assert (rows["e1-a2"].status, rows["e1-a2"].reason) == (
            "refused",
            "refused by the owner on reading the diff: shorter loses the steps",
        )
        # I-2: the owner's arm joined epoch 2 through the same checks and the same race.
        assert (rows["e2-o1"].kind, rows["e2-o1"].stage, rows["e2-o1"].status) == (
            "candidate",
            "full",
            "scored",
        )
        # The message policies: a note enqueued, a frozen-surface change rejected, an
        # interrupt while cells ran.
        said = [(m.text, m.policy, m.status, m.by) for m in record.messages()]
        assert ("note prefer citations over brevity", "enqueue", "queued", by) in said
        assert ("cap_usd 5", "enqueue", "rejected", by) in said
        assert ("pause", "interrupt", "queued", by) in said
        assert ("last-epoch 2", "enqueue", "queued", by) in said
        # I-4: the redirect ended the climb after epoch 2 and wrote the child.
        assert max(r.epoch for r in rows.values()) == 2
        assert result.child is not None
        assert load_climb(result.child).id == "owner-climb-child"
        # I-5: the release waits for a person; the simulated owner was never shown it.
        assert [(a.kind, a.person_only) for a in result.pending] == [("release", True)]
        assert all(a.kind != "release" for view in owner.views for a in view.asks)
        # What the simulated owner saw held no held-out case and no score.
        shown = json.dumps([v.model_dump(mode="json") for v in owner.views])
        assert ("h1" in shown, "held_out" in shown, "reward" in shown) == (False, False, False)
        # A person approves; the patch is written.
        assert main(["release", str(run)]) == 0
        ask = result.pending[0].id
        assert main(["decide", str(run), f"{ask}=approve"]) == 0
        assert main(["release", str(run)]) == 0
        assert (run / "release" / f"{result.terminal.winner_id}.patch").exists()
        assert record.decision(ask) is not None
        assert record.decision(ask).by == "person"  # type: ignore[union-attr]

    def test_given_the_cli_with_a_scripted_owner_when_run_then_it_reaches_the_terminal(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        declaration = climb_yaml(tmp_path)
        script = tmp_path / "owner.yaml"
        script.write_text(yaml.safe_dump(OWNER_SCRIPT), "utf-8")
        runs = tmp_path / "runs"
        code = main(
            [
                "interactive",
                str(declaration),
                "--runs-dir",
                str(runs),
                "--owner",
                f"scripted:{script}",
            ]
        )
        out = capsys.readouterr().out
        # Reported, with the person-only release ask open: a simulated owner cannot answer it.
        assert code == 6
        assert "simulated owner careful-owner: " in out
        assert "goal met" in out
        assert "by simulated:careful-owner" in out
        assert FileLedger(runs / "owner-climb").load_state().terminal is not None


class Breaking:
    """A simulated owner that answers against its own rule, and an ask it was not shown."""

    def __init__(self) -> None:
        self._turns = 0

    @property
    def instruction(self) -> OwnerInstruction:
        return OwnerInstruction(
            name="breaker", rules=(OwnerRule(kind="review_arms", answer="approve"),)
        )

    @property
    def estimate_usd(self) -> float | None:
        return None

    async def turn(self, view: OwnerView) -> OwnerTurn:
        self._turns += 1
        if view.phase != "paused":
            return OwnerTurn()
        first = view.asks[0]
        return OwnerTurn(
            answers=(
                SimulatedAnswer(ask_id=first.id, answer="refuse", reason="no", rule=0),
                SimulatedAnswer(ask_id="release.x.1", answer="approve", rule=0),
            )
        )

    def watch(self, key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]:
        return ()


class TestAudit:
    async def test_given_an_answer_against_its_own_rule_when_audited_then_it_is_invalid(
        self, tmp_path: Path
    ) -> None:
        climb = load_climb(climb_yaml(tmp_path))
        built = compose(climb)
        run = tmp_path / "runs" / climb.id
        result = await simulate(
            climb,
            Breaking(),
            run_dir=run,
            runs_dir=tmp_path / "runs",
            target=built.target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
        )
        assert (result.terminal, result.goal_met) == (None, False)
        assert [(i.answer, i.reason) for i in result.invalid] == [
            ("refuse", "rule 0 says approve; it answered refuse"),
            ("approve", "release.x.1 is not an ask it was shown"),
        ]
        assert OwnerRecord(run).decisions() == []
        assert [a.subject for a in result.pending] == ["e1-a1", "e1-a2"]


class TestPersonSession:
    def test_given_a_person_at_the_cli_when_they_drive_then_pause_decide_tell_and_finish(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        declaration = climb_yaml(tmp_path, max_epochs=1)
        runs = tmp_path / "runs"
        run = runs / "owner-climb"
        assert main(["interactive", str(declaration), "--runs-dir", str(runs)]) == 6
        out = capsys.readouterr().out
        assert "2 ask(s) to decide, batch epoch-1:" in out
        assert main(["tell", str(run), "set cap_usd 9"]) == 2
        assert "rejected and recorded" in capsys.readouterr().out
        assert main(["tell", str(run), "note be thorough", "--enqueue"]) == 0
        assert main(["asks", str(run)]) == 0
        capsys.readouterr()
        decided = main(
            ["decide", str(run), "epoch-1.e1-a1=approve", "epoch-1.e1-a2=refuse:too short"]
        )
        assert decided == 0
        assert main(["decide", str(run), "epoch-1.e1-a1=approve"]) == 0
        assert "already answered" in capsys.readouterr().out
        assert main(["decide", str(run), "epoch-1.e1-a1=maybe"]) == 2
        # Reported, with the person-only release ask open: waiting on a person.
        assert main(["interactive", str(declaration), "--runs-dir", str(runs)]) == 6
        assert FileLedger(run).load_state().terminal is not None
        assert main(["asks", str(run), "--log"]) == 0
        log = capsys.readouterr().out
        assert "epoch-1.e1-a2" in log and "refuse  by person  (too short)" in log

    def test_given_an_owners_folder_when_tried_at_the_cli_then_it_answers(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        declaration = climb_yaml(tmp_path)
        mine = tmp_path / "mine"
        mine.mkdir()
        (mine / "prompt.txt").write_text(HARNESS + CITES + "\n", "utf-8")
        args = ["try", str(declaration), "--arm", str(mine), "--runs-dir", str(tmp_path / "r")]
        code = main([*args, "--changes", "cite", "--provenance", "the owner"])
        assert code == 6  # a winner: the person-only release ask is open
        assert "answer: e1-o1 helped: lead +0.3889" in capsys.readouterr().out

    def test_given_a_climb_with_a_classifier_and_carry_over_when_tried_then_it_answers(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        declaration = climb_yaml(tmp_path)
        declared = yaml.safe_load(declaration.read_text("utf-8"))
        declared["failure_routing"] = {"classifier": "fake"}
        declared["carry_over"] = {"models": {"same": {}}}
        declaration.write_text(yaml.safe_dump(declared), "utf-8")
        mine = tmp_path / "mine"
        mine.mkdir()
        (mine / "prompt.txt").write_text(HARNESS + CITES + "\n", "utf-8")
        args = ["try", str(declaration), "--arm", str(mine), "--runs-dir", str(tmp_path / "r")]
        code = main([*args, "--changes", "cite", "--provenance", "the owner"])
        captured = capsys.readouterr()
        assert (code, captured.err) == (6, "")  # a winner: the release ask is open
        assert "answer: e1-o1 helped: lead +0.3889" in captured.out


class TestPromotionAskExit:
    def test_given_a_reported_climb_with_the_promotion_ask_open_when_resumed_then_it_exits_six(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["interactive", str(climb_yaml(tmp_path, max_epochs=1)), "--runs-dir", str(runs)])
        run = runs / "owner-climb"
        main(["decide", str(run), "epoch-1.e1-a1=approve", "epoch-1.e1-a2=refuse:short"])
        assert main(["interactive", str(run)]) == 6
        [ask] = OwnerRecord(run).pending()
        assert (ask.kind, ask.person_only) == ("release", True)
        assert main(["status", str(run), "--wait", "--timeout", "5"]) == 6
        assert main(["decide", str(run), "release=approve"]) == 0
        capsys.readouterr()
        assert main(["interactive", str(run)]) == 0
        assert main(["status", str(run), "--wait", "--timeout", "5"]) == 0
