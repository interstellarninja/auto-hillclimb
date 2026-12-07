from __future__ import annotations

import json
from pathlib import Path

from auto_hillclimb.adapters.proposers.fake import FakeProposer
from auto_hillclimb.core.types import ProposerBrief, ProposerResult
from tests.support import CITES, HARNESS, NO_MANIFEST, OUTSIDE, SCRIPT, SYMLINK


def workcopy(tmp_path: Path, slots: tuple[str, ...]) -> Path:
    for slot in slots:
        tree = tmp_path / "arms" / slot / "tree"
        tree.mkdir(parents=True)
        (tree / "prompt.txt").write_text(HARNESS)
    return tmp_path


def brief(round: int, slots: tuple[str, ...]) -> ProposerBrief:
    return ProposerBrief(
        climb_id="t",
        round=round,
        parent_id="base",
        slots=slots,
        reward_id="r",
        noise_floor=0.0,
        max_files_changed=1,
        include=("prompt.txt",),
    )


class TestFakeProposer:
    async def test_given_a_script_when_a_round_is_proposed_then_each_slot_holds_its_arm(
        self, tmp_path: Path
    ) -> None:
        slots = ("a1", "a2", "a3", "a4")
        root = workcopy(tmp_path, slots)
        result = await FakeProposer(SCRIPT).propose(root, brief(1, slots), 4)
        assert result == ProposerResult(slots=slots, cost_usd=0.0)
        assert (root / "arms/a1/tree/prompt.txt").read_text() == HARNESS + "Always cite sources.\n"
        assert json.loads((root / "arms/a1/manifest.json").read_text()) == {
            "changes": "a change",
            "provenance": "a test",
        }
        assert (root / "arms/a3/tree/scorer.py").read_text() == "PASS = True"
        assert (root / "arms/a3/tree/prompt.txt").read_text() == HARNESS
        assert (root / "arms/a4/tree/prompt.txt").read_text() == HARNESS + "Never refuse.\n"
        assert (root / "arms/a4/manifest.json").exists() is False

    async def test_given_a_symlink_arm_when_proposed_then_the_file_becomes_a_link(
        self, tmp_path: Path
    ) -> None:
        root = workcopy(tmp_path, ("a1",))
        await FakeProposer([[SYMLINK]]).propose(root, brief(1, ("a1",)), 1)
        assert (root / "arms/a1/tree/prompt.txt").is_symlink() is True

    async def test_given_fewer_slots_than_scripted_arms_when_proposed_then_only_n_are_written(
        self, tmp_path: Path
    ) -> None:
        root = workcopy(tmp_path, ("a1", "a2"))
        result = await FakeProposer([[CITES, OUTSIDE, NO_MANIFEST]]).propose(
            root, brief(1, ("a1", "a2")), 1
        )
        assert result.slots == ("a1",)
        assert (root / "arms/a2/tree/scorer.py").exists() is False

    async def test_given_a_round_past_the_script_when_proposed_then_nothing_is_written(
        self, tmp_path: Path
    ) -> None:
        root = workcopy(tmp_path, ("a1",))
        result = await FakeProposer(SCRIPT).propose(root, brief(3, ("a1",)), 1)
        assert result == ProposerResult(slots=(), cost_usd=0.0)
        assert (root / "arms/a1/tree/prompt.txt").read_text() == HARNESS
