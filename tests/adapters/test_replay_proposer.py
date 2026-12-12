"""The owner's own arms, laid into the working copy by the replay proposer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.replay import ReplayProposer, create
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.types import ProposerBrief
from auto_hillclimb.services.ledger import FileLedger
from tests.contracts.proposer import ProposerContract, ProposerKit
from tests.support import HARNESS, make_climb, run_climb


def brief(epoch: int = 1, slots: tuple[str, ...] = ("a1", "a2")) -> ProposerBrief:
    return ProposerBrief(
        climb_id="c",
        epoch=epoch,
        parent_id="base",
        slots=slots,
        reward_id="criterion_pass_rate",
        noise_reading=None,
        max_files_changed=2,
        include=("prompt.txt",),
    )


def owner_arm(folder: Path, name: str, text: str, *, manifest: bool = True) -> None:
    tree = folder / name / "tree"
    tree.mkdir(parents=True)
    (tree / "prompt.txt").write_text(text, "utf-8")
    if manifest:
        (folder / name / "manifest.json").write_text(
            json.dumps({"changes": f"the owner's {name}", "provenance": "the owner's brief"})
        )


class TestReplayProposer:
    async def test_given_two_owner_arms_when_proposed_then_each_fills_a_slot_in_name_order(
        self, tmp_path: Path
    ) -> None:
        arms, workcopy = tmp_path / "arms", tmp_path / "work"
        owner_arm(arms, "b-second", "second\n")
        owner_arm(arms, "a-first", "first\n")
        result = await ReplayProposer(arms).propose(workcopy, brief(), 2)
        assert (result.slots, result.cost_usd) == (("a1", "a2"), 0.0)
        assert (workcopy / "arms" / "a1" / "tree" / "prompt.txt").read_text() == "first\n"
        assert (workcopy / "arms" / "a2" / "tree" / "prompt.txt").read_text() == "second\n"
        assert json.loads((workcopy / "arms" / "a1" / "manifest.json").read_text()) == {
            "changes": "the owner's a-first",
            "provenance": "the owner's brief",
        }

    async def test_given_a_later_epoch_when_proposed_then_nothing_is_proposed(
        self, tmp_path: Path
    ) -> None:
        arms, workcopy = tmp_path / "arms", tmp_path / "work"
        owner_arm(arms, "a", "first\n")
        result = await ReplayProposer(arms).propose(workcopy, brief(epoch=2), 2)
        assert result.slots == ()
        assert not workcopy.exists()

    async def test_given_more_arms_than_slots_when_proposed_then_it_is_a_proposer_error(
        self, tmp_path: Path
    ) -> None:
        arms = tmp_path / "arms"
        owner_arm(arms, "a", "first\n")
        owner_arm(arms, "b", "second\n")
        with pytest.raises(ProposerError, match=r"holds 2 arms and the epoch has 1 slot"):
            await ReplayProposer(arms).propose(tmp_path / "work", brief(slots=("a1",)), 1)

    def test_given_no_folder_when_created_then_the_climb_is_refused(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"proposer": "replay", "proposer_options": {"arms_path": str(tmp_path / "no")}}
        )
        with pytest.raises(ClimbRefused, match="arms_path is not a folder"):
            create(climb, None)  # type: ignore[arg-type]


class TestReplayInAClimb:
    async def test_given_an_owner_arm_when_the_climb_runs_then_the_engine_diffs_and_scores_it(
        self, tmp_path: Path
    ) -> None:
        arms, run = tmp_path / "arms", tmp_path / "run"
        owner_arm(arms, "cites", HARNESS + "Always cite sources.\n")
        owner_arm(arms, "silent", HARNESS + "Be concise.\n", manifest=False)
        climb = make_climb(tmp_path, max_epochs=1)
        await run_climb(climb, run, proposer=ReplayProposer(arms))
        rows = {row.arm_id: row for row in FileLedger(run).rows()}
        assert (rows["e1-a1"].status, rows["e1-a1"].changes) == ("scored", "the owner's cites")
        assert (rows["e1-a2"].status, rows["e1-a2"].reason) == ("refused", "no manifest")
        assert (rows["e1-proposer"].cost_usd, rows["e1-proposer"].status) == (0.0, "proposed")
        assert "+Always cite sources." in FileLedger(run).load_arm("e1-a1").diff


class TestReplayProposerContract(ProposerContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> ProposerKit:
        arms, empty, crowded = tmp_path / "arms", tmp_path / "empty", tmp_path / "crowded"
        owner_arm(arms, "a", "first\n")
        empty.mkdir()
        for name in ("a", "b", "c"):
            owner_arm(crowded, name, f"{name}\n")
        return ProposerKit(
            make=lambda: ReplayProposer(arms),
            workcopy=tmp_path / "work",
            brief=brief(),
            exhausted=lambda: ReplayProposer(empty),
            broken=lambda: ReplayProposer(crowded),
        )
