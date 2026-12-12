"""Run modes (`Climb.mode`): how the target is exercised. A target names the modes it plays
(`ModeCapable`); one that names none plays ``workflow`` only, and a climb whose mode its
target does not play is refused before anything is spent."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.modes import RUN_MODES, refuse_mode, target_modes
from auto_hillclimb.core.ports import ModeCapable
from auto_hillclimb.core.types import Climb, RunMode
from auto_hillclimb.services.ledger import FileLedger
from tests.support import SpyTarget, make_climb, run_climb


class Plays(SpyTarget):
    """The spy target, saying it plays ``modes``."""

    def __init__(self, climb: Climb, modes: frozenset[RunMode]) -> None:
        super().__init__(climb)
        self._modes = modes

    def modes(self) -> frozenset[RunMode]:
        return self._modes


class TestRunModeDeclaration:
    def test_given_no_mode_when_declared_then_it_is_workflow(self, tmp_path: Path) -> None:
        assert make_climb(tmp_path).mode == "workflow"

    def test_given_the_default_mode_when_fingerprinted_then_the_hash_is_as_before(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        assert "mode" in climb.model_dump()
        stored = climb.model_dump(mode="json")
        del stored["mode"]
        assert Climb.model_validate(stored).fingerprint() == climb.fingerprint()

    def test_given_another_mode_when_fingerprinted_then_the_hash_moves(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        other = climb.model_copy(update={"mode": "interactive"})
        assert other.fingerprint() != climb.fingerprint()

    def test_given_the_modes_when_listed_then_they_are_the_three_in_order(self) -> None:
        assert RUN_MODES == ("workflow", "interactive", "auto")


class TestTargetModes:
    def test_given_a_target_naming_no_mode_when_asked_then_it_plays_workflow(
        self, tmp_path: Path
    ) -> None:
        target = SpyTarget(make_climb(tmp_path))
        assert not isinstance(target, ModeCapable)
        assert target_modes(target) == frozenset({"workflow"})

    def test_given_a_workflow_target_when_an_interactive_climb_is_checked_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        with pytest.raises(ClimbRefused) as caught:
            refuse_mode(climb, SpyTarget(climb))
        assert str(caught.value) == "target fake does not run mode interactive: it runs workflow"

    def test_given_a_target_naming_its_modes_when_another_is_asked_then_all_are_listed(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "auto"})
        with pytest.raises(ClimbRefused) as caught:
            refuse_mode(climb, Plays(climb, frozenset({"interactive", "workflow"})))
        assert str(caught.value) == (
            "target fake does not run mode auto: it runs workflow, interactive"
        )

    def test_given_interactive_named_and_no_converse_when_checked_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        with pytest.raises(ClimbRefused) as caught:
            refuse_mode(climb, Plays(climb, frozenset({"workflow", "interactive"})))
        assert str(caught.value) == (
            "target fake says it runs mode interactive and cannot hold a conversation "
            "(no `converse` method)"
        )

    def test_given_a_target_that_plays_the_mode_when_checked_then_accepted(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        refuse_mode(climb, FakeTarget(climb.surface))


class TestModeRefusedAtDeclare:
    async def test_given_an_interactive_climb_on_a_workflow_target_when_run_then_nothing_runs(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        target = SpyTarget(climb)
        with pytest.raises(ClimbRefused, match="does not run mode interactive"):
            await run_climb(climb, tmp_path / "run", target=target)
        assert target.ran == []
        assert not FileLedger(tmp_path / "run").exists()

    async def test_given_a_workflow_climb_on_the_fake_target_when_run_then_it_runs_as_before(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1)
        terminal = await run_climb(climb, tmp_path / "run", target=FakeTarget(climb.surface))
        assert terminal.kind == "reported"
