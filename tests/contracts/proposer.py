"""The proposer contract: what every proposer must do, as tests any proposer inherits. A
proposer's test file subclasses `ProposerContract` and supplies a `ProposerKit` from a
``kit`` fixture.

The working copy a proposer is handed holds the arms' slots (``arms/<slot>/tree``) and
read-only evidence beside them. A proposer writes inside its slots, and beside them only
the record of its own session; it changes nothing it was handed. The frozen evaluation
depends on it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from auto_hillclimb.core.errors import ProposerError
from auto_hillclimb.core.ports import Proposer
from auto_hillclimb.core.types import Manifest, ProposerBrief

__all__ = ["ProposerContract", "ProposerKit"]


@dataclass
class ProposerKit:
    """What a proposer's test file hands the contract."""

    #: A proposer that writes at least one arm for ``brief``.
    make: Callable[[], Proposer]
    #: The working copy, with a tree in each of the brief's slots.
    workcopy: Path
    brief: ProposerBrief
    #: A proposer with nothing left to propose; None: the kit cannot make one.
    exhausted: Callable[[], Proposer] | None = None
    #: A proposer whose run fails; None: the kit cannot make one.
    broken: Callable[[], Proposer] | None = None
    #: Files the proposer leaves beside the slots for the engine to keep (its session).
    records: tuple[str, ...] = ()


def _outside_arms(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.relative_to(root).parts[0] != "arms"
    }


class ProposerContract:
    """Every proposer. Not collected on its own: a proposer's file subclasses it."""

    @pytest.fixture
    def kit(self, tmp_path: Path) -> ProposerKit:
        raise NotImplementedError

    async def test_given_n_slots_when_proposed_then_at_most_n_come_back_each_with_a_manifest(
        self, kit: ProposerKit
    ) -> None:
        n = len(kit.brief.slots)
        result = await kit.make().propose(kit.workcopy, kit.brief, n)
        assert 0 < len(result.slots) <= n
        assert set(result.slots) <= set(kit.brief.slots)
        for manifest in (kit.workcopy / "arms").glob("*/manifest.json"):
            Manifest.model_validate(json.loads(manifest.read_text("utf-8")))

    async def test_given_evidence_beside_the_slots_when_proposed_then_nothing_outside_arms_moves(
        self, kit: ProposerKit
    ) -> None:
        evidence = kit.workcopy / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "trace.jsonl").write_text('{"kind": "result"}\n', "utf-8")
        (kit.workcopy / "brief.md").write_text("The brief.\n", "utf-8")
        before = _outside_arms(kit.workcopy)
        await kit.make().propose(kit.workcopy, kit.brief, len(kit.brief.slots))
        after = _outside_arms(kit.workcopy)
        assert {name: after.get(name) for name in before} == before
        assert set(after) - set(before) <= set(kit.records)

    async def test_given_nothing_left_to_propose_when_asked_then_no_slot_and_no_error(
        self, kit: ProposerKit
    ) -> None:
        if kit.exhausted is None:
            pytest.skip("the kit cannot make an exhausted proposer")
        result = await kit.exhausted().propose(kit.workcopy, kit.brief, len(kit.brief.slots))
        assert result.slots == ()

    async def test_given_a_run_that_fails_when_proposed_then_it_is_a_proposer_error(
        self, kit: ProposerKit
    ) -> None:
        if kit.broken is None:
            pytest.skip("the kit cannot make a failing proposer")
        with pytest.raises(ProposerError):
            await kit.broken().propose(kit.workcopy, kit.brief, len(kit.brief.slots))
