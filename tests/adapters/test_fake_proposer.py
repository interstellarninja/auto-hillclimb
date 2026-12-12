from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.fake import FakeProposer, create
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import ProposerBrief, ProposerResult
from tests.contracts.proposer import ProposerContract, ProposerKit
from tests.support import (
    CITES,
    CONCISE,
    HARNESS,
    METER,
    NO_MANIFEST,
    OUTSIDE,
    SCRIPT,
    SYMLINK,
    make_climb,
)


def workcopy(tmp_path: Path, slots: tuple[str, ...]) -> Path:
    for slot in slots:
        tree = tmp_path / "arms" / slot / "tree"
        tree.mkdir(parents=True)
        (tree / "prompt.txt").write_text(HARNESS)
    return tmp_path


def brief(epoch: int, slots: tuple[str, ...]) -> ProposerBrief:
    return ProposerBrief(
        climb_id="t",
        epoch=epoch,
        parent_id="base",
        slots=slots,
        reward_id="r",
        noise_reading=0.0,
        max_files_changed=1,
        include=("prompt.txt",),
    )


class TestFakeProposer:
    async def test_given_a_script_when_a_epoch_is_proposed_then_each_slot_holds_its_arm(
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

    async def test_given_a_epoch_past_the_script_when_proposed_then_nothing_is_written(
        self, tmp_path: Path
    ) -> None:
        root = workcopy(tmp_path, ("a1",))
        result = await FakeProposer(SCRIPT).propose(root, brief(3, ("a1",)), 1)
        assert result == ProposerResult(slots=(), cost_usd=0.0)
        assert (root / "arms/a1/tree/prompt.txt").read_text() == HARNESS


class TestFakeProposerByClimb:
    async def test_given_a_script_per_climb_when_proposed_then_the_climbs_own_is_played(
        self, tmp_path: Path
    ) -> None:
        root = workcopy(tmp_path, ("a1",))
        proposer = FakeProposer(SCRIPT, {"t": ((CITES,),)})
        await proposer.propose(root, brief(1, ("a1",)), 1)
        assert (root / "arms/a1/tree/prompt.txt").read_text() == HARNESS + "Always cite sources.\n"
        other = workcopy(tmp_path / "o", ("a1",))
        result = await proposer.propose(other, brief(2, ("a1",)), 1)
        assert result == ProposerResult(slots=(), cost_usd=0.0)


class TestFakeProposerContract(ProposerContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> ProposerKit:
        slots = ("a1", "a2")
        return ProposerKit(
            make=lambda: FakeProposer([[CITES, CONCISE]]),
            workcopy=workcopy(tmp_path, slots),
            brief=brief(1, slots),
            exhausted=lambda: FakeProposer(()),
        )


class TestFakeProposerOptions:
    def test_given_an_option_it_does_not_read_when_created_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"proposer_options": {"epoch": []}})
        with pytest.raises(ClimbRefused, match=r"^unknown proposer_options for fake: epoch$"):
            create(climb, METER)


GOOD_BRIEF = (
    "Epoch $epoch: propose $n arms in $slots on $include, at most $max_files_changed file(s), "
    "noise $noise_reading, reward $reward_id, about $$$budget. Edit arms/<slot>/tree/ and "
    "write arms/<slot>/manifest.json last.\n"
)


def _with_brief(tmp_path: Path, text: str) -> FakeProposer:
    path = tmp_path / "brief.md"
    path.write_text(text, "utf-8")
    climb = make_climb(tmp_path)
    climb = climb.model_copy(update={"proposer_options": {"epochs": [], "prompt_path": str(path)}})
    return create(climb, METER)


class TestBriefOffline:
    async def test_given_a_brief_when_a_epoch_is_proposed_then_its_rendering_is_the_session(
        self, tmp_path: Path
    ) -> None:
        proposer = _with_brief(tmp_path, GOOD_BRIEF)
        copy = workcopy(tmp_path / "copy", ("a1", "a2"))
        result = await proposer.propose(copy, brief(1, ("a1", "a2")), 2)
        assert result.session_path is not None
        [record] = [json.loads(line) for line in Path(result.session_path).read_text().splitlines()]
        assert record == {
            "type": "brief",
            "text": "Epoch 1: propose 2 arms in `a1`, `a2` on `prompt.txt`, at most 1 file(s), "
            "noise 0.0000, reward r, about $0.00. Edit arms/<slot>/tree/ and "
            "write arms/<slot>/manifest.json last.\n",
        }

    def test_given_a_blank_no_proposer_fills_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match=r"blanks no proposer fills: \$epochs"):
            _with_brief(tmp_path, GOOD_BRIEF + "Epoch $epochs.\n")

    def test_given_a_brief_with_no_output_contract_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match=r"never names manifest\.json"):
            _with_brief(tmp_path, "Propose $n arms.\n")

    async def test_given_no_brief_when_a_epoch_is_proposed_then_no_session_is_written(
        self, tmp_path: Path
    ) -> None:
        copy = workcopy(tmp_path / "copy", ("a1",))
        result = await FakeProposer([]).propose(copy, brief(1, ("a1",)), 1)
        assert result.session_path is None
