"""``failure_routing.slots_from: procedure_domain``: each slot is briefed on one side of the
harness, how the agent works or what it knows."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
from pydantic import ValidationError

from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.core.routing import render_procedure_domain
from auto_hillclimb.core.types import FailureRouting, ProposerBrief, ProposerResult
from tests.support import CITES, CONCISE, STEPS, SpyProposer, make_climb, run_climb

PROCEDURE = (
    "procedure: change how the agent works: the order of its steps, when and how it uses its "
    "tools, how it checks its own work, when it stops. Leave what it knows as it is."
)
DOMAIN = (
    "domain: change what the agent knows: the facts, rules, definitions and worked examples "
    "of the subject. Leave how it works as it is."
)
HEAD = (
    "# One aim per slot: procedure or domain\n"
    "\n"
    "Each slot changes one side of the harness, so a win names which side did the work. "
    "Every arm is still scored on every case.\n"
    "\n"
)


class SlotsReader(SpyProposer):
    """Keeps what ``feedback/slots.md`` said at each call, or None when it was not there."""

    def __init__(self, script: Sequence[Sequence[ScriptedArm]]) -> None:
        super().__init__(script)
        self.slots: list[str | None] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        path = workcopy / "feedback" / "slots.md"
        self.slots.append(path.read_text("utf-8") if path.is_file() else None)
        return await super().propose(workcopy, brief, n)


class TestProcedureDomainSlots:
    async def test_given_three_slots_when_proposed_then_the_aims_alternate_from_procedure(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(slots_from="procedure_domain")
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=3).model_copy(
            update={"failure_routing": routing}
        )
        proposer = SlotsReader([[CITES, CONCISE, STEPS]])
        await run_climb(climb, tmp_path / "run", proposer=proposer)
        assert proposer.slots == [f"{HEAD}- a1: {PROCEDURE}\n- a2: {DOMAIN}\n- a3: {PROCEDURE}\n"]

    def test_given_one_slot_when_rendered_by_epoch_then_the_aims_take_turns(self) -> None:
        assert [render_procedure_domain(("a1",), r) for r in (1, 2, 3)] == [
            f"{HEAD}- a1: {PROCEDURE}\n",
            f"{HEAD}- a1: {DOMAIN}\n",
            f"{HEAD}- a1: {PROCEDURE}\n",
        ]

    def test_given_procedure_domain_without_slice_by_when_declared_then_it_is_accepted(
        self,
    ) -> None:
        assert FailureRouting(slots_from="procedure_domain").slice_by == ()
        with pytest.raises(ValidationError, match="slots_from: slices needs slice_by"):
            FailureRouting(slots_from="slices")

    def test_given_the_new_value_when_hashed_then_only_a_climb_declaring_it_hashes_otherwise(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"failure_routing": FailureRouting()})
        explicit = climb.model_copy(update={"failure_routing": FailureRouting(slots_from=None)})
        aimed = climb.model_copy(
            update={"failure_routing": FailureRouting(slots_from="procedure_domain")}
        )
        assert explicit.fingerprint() == climb.fingerprint()
        assert aimed.fingerprint() != climb.fingerprint()
