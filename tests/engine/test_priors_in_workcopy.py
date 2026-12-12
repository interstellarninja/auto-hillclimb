"""`Climb.priors`: what the other climbs on the same base kept, in the proposer's working copy."""

from __future__ import annotations

from pathlib import Path

from auto_hillclimb.core.types import Climb, ProposerBrief, ProposerResult
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CITES, CONCISE, SpyProposer, make_climb, run_climb


class PriorsReader(SpyProposer):
    """Keeps what ``feedback/priors.md`` said at each call, or None when it was not there."""

    def __init__(self) -> None:
        super().__init__([[CONCISE]])
        self.priors: list[str | None] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        path = workcopy / "feedback" / "priors.md"
        self.priors.append(path.read_text("utf-8") if path.is_file() else None)
        return await super().propose(workcopy, brief, n)


async def _earlier(tmp: Path) -> Climb:
    """A climb that kept ``e1-a1`` under ``<tmp>/runs/earlier``; the climb returned is a second
    one on the same base, declared under its own id."""
    climb = make_climb(tmp, max_epochs=1)
    await run_climb(
        climb.model_copy(update={"id": "earlier"}), tmp / "runs" / "earlier", script=[[CITES]]
    )
    return climb


class TestPriorsInTheWorkingCopy:
    async def test_given_priors_declared_when_proposed_then_the_earlier_kept_arm_is_shown(
        self, tmp_path: Path
    ) -> None:
        climb = await _earlier(tmp_path)
        base = FileLedger(tmp_path / "runs" / "earlier").load_state().base_hash
        assert base is not None
        proposer = PriorsReader()
        await run_climb(
            climb.model_copy(update={"priors": True}), tmp_path / "runs" / "now", proposer=proposer
        )
        assert proposer.priors == [
            "# What earlier climbs tried\n"
            "\n"
            f"## earlier (fake, case set {_case_set(tmp_path)}, base {base[:12]}): "
            "reported, kept e1-a1\n"
            "- kept: e1-a1: a change\n"
        ]
        events = FileLedger(tmp_path / "runs" / "now").events()
        assert [(e["epoch"], e["climbs"]) for e in events if e["event"] == "priors"] == [(1, 1)]

    async def test_given_priors_not_declared_when_proposed_then_the_working_copy_is_as_before(
        self, tmp_path: Path
    ) -> None:
        climb = await _earlier(tmp_path)
        proposer = PriorsReader()
        await run_climb(climb, tmp_path / "runs" / "now", proposer=proposer)
        assert proposer.priors == [None]
        assert "feedback/priors.md" not in proposer.seen[0]
        events = FileLedger(tmp_path / "runs" / "now").events()
        assert [e for e in events if e["event"] == "priors"] == []

    async def test_given_priors_declared_and_no_earlier_climb_when_proposed_then_none_is_shown(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"priors": True})
        proposer = PriorsReader()
        await run_climb(climb, tmp_path / "runs" / "now", proposer=proposer)
        assert proposer.priors == [None]

    def test_given_priors_at_its_default_when_hashed_then_the_fingerprint_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        declared = climb.model_copy(update={"priors": False})
        assert declared.fingerprint() == climb.fingerprint()
        assert climb.model_copy(update={"priors": True}).fingerprint() != climb.fingerprint()


def _case_set(tmp: Path) -> str:
    return FileLedger(tmp / "runs" / "earlier").load_climb().benchmark_hash[:12]
