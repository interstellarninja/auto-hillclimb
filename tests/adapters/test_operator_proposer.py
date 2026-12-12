"""The operator proposer: an epoch handed to the operator, then laid into the working copy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.operator import OperatorProposer, create
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.handover import HANDED_IN_FILE, WORKCOPY_DIR
from auto_hillclimb.core.ports import Handover
from auto_hillclimb.core.types import ProposerBrief
from tests.contracts.proposer import ProposerContract, ProposerKit
from tests.support import HARNESS, make_climb


def brief(slots: tuple[str, ...] = ("a1", "a2")) -> ProposerBrief:
    return ProposerBrief(
        climb_id="c",
        epoch=1,
        parent_id="base",
        slots=slots,
        reward_id="criterion_pass_rate",
        noise_reading=None,
        max_files_changed=1,
        include=("prompt.txt",),
    )


def workcopy(root: Path, slots: tuple[str, ...] = ("a1", "a2")) -> Path:
    for slot in slots:
        tree = root / "arms" / slot / "tree"
        tree.mkdir(parents=True)
        (tree / "prompt.txt").write_text(HARNESS, "utf-8")
    (root / "feedback").mkdir()
    (root / "feedback" / "base__c1__t0.md").write_text("# base on c1\n", "utf-8")
    return root


def hand_in(folder: Path) -> None:
    (folder / HANDED_IN_FILE).write_text(json.dumps({"epoch": 1, "at": "now"}), "utf-8")


class TestOperatorProposer:
    def test_given_a_epoch_not_handed_in_when_handed_over_then_the_copy_is_written_and_it_waits(
        self, tmp_path: Path
    ) -> None:
        work, folder = workcopy(tmp_path / "work"), tmp_path / "run" / "operator" / "epoch-1"
        said = OperatorProposer().hand_over(work, brief(), 2, folder)
        copy = folder / WORKCOPY_DIR
        assert said.startswith("epoch 1 waits on the operator: edit the slots (a1, a2) under ")
        assert (copy / "arms" / "a1" / "tree" / "prompt.txt").read_text() == HARNESS
        assert (copy / "feedback" / "base__c1__t0.md").read_text() == "# base on c1\n"
        assert sorted(p.name for p in folder.iterdir()) == [WORKCOPY_DIR]

    def test_given_the_operator_editing_when_handed_over_again_then_the_edits_are_kept(
        self, tmp_path: Path
    ) -> None:
        work, folder = workcopy(tmp_path / "work"), tmp_path / "epoch-1"
        OperatorProposer().hand_over(work, brief(), 2, folder)
        edited = folder / WORKCOPY_DIR / "arms" / "a1" / "tree" / "prompt.txt"
        edited.write_text("mine\n", "utf-8")
        said = OperatorProposer().hand_over(workcopy(tmp_path / "work2"), brief(), 2, folder)
        assert said != ""
        assert edited.read_text() == "mine\n"

    def test_given_a_epoch_handed_in_when_handed_over_then_the_slots_are_laid_in_the_work_copy(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "epoch-1"
        OperatorProposer().hand_over(workcopy(tmp_path / "first"), brief(), 2, folder)
        slot = folder / WORKCOPY_DIR / "arms" / "a1"
        (slot / "tree" / "prompt.txt").write_text(HARNESS + "Cite sources.\n", "utf-8")
        (slot / "manifest.json").write_text('{"changes": "cite", "provenance": "me"}', "utf-8")
        (folder / WORKCOPY_DIR / "arms" / "a2" / "tree" / "link.txt").symlink_to("/etc/hosts")
        hand_in(folder)
        fresh = workcopy(tmp_path / "fresh")
        assert OperatorProposer().hand_over(fresh, brief(), 2, folder) == ""
        assert (fresh / "arms" / "a1" / "tree" / "prompt.txt").read_text() == (
            HARNESS + "Cite sources.\n"
        )
        assert json.loads((fresh / "arms" / "a1" / "manifest.json").read_text()) == {
            "changes": "cite",
            "provenance": "me",
        }
        assert (fresh / "arms" / "a2" / "tree" / "link.txt").is_symlink()

    def test_given_more_slots_handed_in_than_asked_when_laid_then_only_the_epoch_s_are_used(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "epoch-1"
        OperatorProposer().hand_over(workcopy(tmp_path / "first"), brief(), 2, folder)
        extra = folder / WORKCOPY_DIR / "arms" / "a9" / "tree"
        extra.mkdir(parents=True)
        (extra / "prompt.txt").write_text("not asked for\n", "utf-8")
        hand_in(folder)
        fresh = workcopy(tmp_path / "fresh")
        OperatorProposer().hand_over(fresh, brief(), 2, folder)
        assert sorted(p.name for p in (fresh / "arms").iterdir()) == ["a1", "a2"]

    async def test_given_the_arms_laid_when_proposed_then_the_slots_come_back_at_no_cost(
        self, tmp_path: Path
    ) -> None:
        result = await OperatorProposer().propose(workcopy(tmp_path / "w"), brief(), 2)
        assert (result.slots, result.cost_usd, result.usage) == (("a1", "a2"), 0.0, ())

    def test_given_the_proposer_when_checked_then_it_hands_over(self) -> None:
        assert isinstance(OperatorProposer(), Handover)

    def test_given_an_option_when_created_then_it_is_refused(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"proposer": "operator", "proposer_options": {"model": "x"}}
        )
        with pytest.raises(ClimbRefused, match="unknown proposer_options for operator: model"):
            create(climb, meter=None)  # type: ignore[arg-type]


class TestOperatorProposerContract(ProposerContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> ProposerKit:
        folder = tmp_path / "epoch-1"
        OperatorProposer().hand_over(workcopy(tmp_path / "first"), brief(), 2, folder)
        slot = folder / WORKCOPY_DIR / "arms" / "a1"
        (slot / "tree" / "prompt.txt").write_text(HARNESS + "Cite sources.\n", "utf-8")
        (slot / "manifest.json").write_text('{"changes": "cite", "provenance": "me"}', "utf-8")
        hand_in(folder)
        work = workcopy(tmp_path / "work")
        OperatorProposer().hand_over(work, brief(), 2, folder)
        return ProposerKit(make=OperatorProposer, workcopy=work, brief=brief())
