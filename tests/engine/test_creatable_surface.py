"""A surface file the base does not have: an arm may create it where the target names a
component that holds it; otherwise the climb is refused at declare, before any cell."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.adapters.proposers.operator import OperatorProposer
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.components import default_component
from auto_hillclimb.core.errors import ClimbRefused, ProposalWaiting
from auto_hillclimb.core.handover import WORKCOPY_DIR
from auto_hillclimb.core.types import Climb, Component, FileChange, Surface
from auto_hillclimb.engine.checks import creatable, surface_hash
from auto_hillclimb.services.handover import hand_in
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import incumbent_tree
from tests.support import NOTE, make_climb, run_climb

EXTRA = "extra.txt"
CREATES = ScriptedArm(write={EXTRA: "Always cite sources.\n"}, manifest=NOTE)
PROMPT = Component(name="prompt", axis="instruction", include=("prompt.txt", EXTRA))


class OptionalFileTarget(FakeTarget):
    """A fake harness that recites ``prompt.txt`` and, when it exists, ``extra.txt``; the
    climb's surface is ``extra.txt`` alone, which the base does not have."""

    def __init__(self, declared: Surface, components: tuple[Component, ...]) -> None:
        super().__init__(declared.model_copy(update={"include": ("prompt.txt", EXTRA)}))
        self._declared = declared
        self._named = components

    def surface(self) -> Surface:
        return self._declared

    def components(self) -> tuple[Component, ...]:
        return self._named


def optional_climb(tmp_path: Path) -> Climb:
    climb = make_climb(tmp_path, arms_per_epoch=1, max_epochs=1)
    surface = climb.surface.model_copy(update={"include": (EXTRA,)})
    return climb.model_copy(update={"surface": surface})


class TestCreatable:
    def test_given_a_component_the_target_names_when_asked_then_its_files_may_be_created(
        self,
    ) -> None:
        surface = Surface(kind="k", root="/h", include=(EXTRA,))
        skills = Component(name="skills", axis="skill", include=("skills/**",))
        assert creatable(surface, (PROMPT,)) is True
        assert creatable(surface.model_copy(update={"include": ("skills/**",)}), (skills,)) is True
        assert creatable(surface.model_copy(update={"include": ("skills/a/x.md",)}), (skills,))

    def test_given_a_file_no_named_component_holds_when_asked_then_it_may_not(self) -> None:
        surface = Surface(kind="k", root="/h", include=(EXTRA, "other.txt"))
        assert creatable(surface, (PROMPT,)) is False
        # A target that names no component says nothing about which files it reads.
        assert creatable(surface, (default_component(surface),)) is False


class TestAnArmCreatesTheFile:
    async def test_given_a_surface_file_the_base_lacks_when_an_arm_creates_it_then_it_is_scored(
        self, tmp_path: Path
    ) -> None:
        climb, run_dir = optional_climb(tmp_path), tmp_path / "run"
        terminal = await run_climb(
            climb,
            run_dir,
            script=((CREATES,),),
            target=OptionalFileTarget(climb.surface, (PROMPT,)),
        )
        ledger = FileLedger(run_dir)
        arm = ledger.load_arm("e1-a1")
        row = next(r for r in ledger.rows() if r.arm_id == "e1-a1" and r.stage == "full")
        assert terminal.kind == "reported"
        assert arm.files == (FileChange(path=EXTRA, content="Always cite sources.\n"),)
        assert arm.diff == "--- /dev/null\n+++ b/extra.txt\n@@ -0,0 +1 @@\n+Always cite sources.\n"
        assert (row.status, row.changed_paths) == ("scored", (EXTRA,))
        assert incumbent_tree(run_dir, "e1-a1", surface_hash=surface_hash) == (
            {},
            {EXTRA: "Always cite sources.\n"},
        )

    async def test_given_an_operator_climb_when_the_operator_creates_the_file_then_it_is_scored(
        self, tmp_path: Path
    ) -> None:
        # What the stock-prompt probe did: proposer operator, a surface file the base lacks.
        climb, run_dir = optional_climb(tmp_path), tmp_path / "run"
        climb = climb.model_copy(update={"proposer": "operator"})
        target = OptionalFileTarget(climb.surface, (PROMPT,))
        with pytest.raises(ProposalWaiting):
            await run_climb(climb, run_dir, target=target, proposer=OperatorProposer())
        slot = run_dir / "operator" / "epoch-1" / WORKCOPY_DIR / "arms" / "a1"
        assert ((slot / "tree").is_dir(), list((slot / "tree").iterdir())) == (True, [])
        (slot / "tree" / EXTRA).write_text("Always cite sources.\n", "utf-8")
        (slot / "manifest.json").write_text(
            json.dumps({"changes": "cite", "provenance": "the operator"}), "utf-8"
        )
        hand_in(run_dir, now=datetime(2026, 1, 1, tzinfo=UTC))
        terminal = await run_climb(climb, run_dir, target=target, proposer=OperatorProposer())
        arm = FileLedger(run_dir).load_arm("e1-a1")
        assert terminal.kind == "reported"
        assert (arm.origin, arm.changed_paths) == ("operator", (EXTRA,))


class TestRefusedAtDeclare:
    async def test_given_a_surface_file_no_component_holds_when_declared_then_refused_at_no_cost(
        self, tmp_path: Path
    ) -> None:
        climb, run_dir = optional_climb(tmp_path), tmp_path / "run"
        target = OptionalFileTarget(climb.surface, (default_component(climb.surface),))
        with pytest.raises(ClimbRefused) as refused:
            await run_climb(climb, run_dir, script=((CREATES,),), target=target, max_new_cells=0)
        assert str(refused.value) == (
            f"the surface ['extra.txt'] matches no file under {climb.surface.root}, and the "
            "target names no component that holds it, so no arm could create it: add the file "
            "to the base, or name files the base has in surface.include"
        )
        assert not run_dir.exists()
