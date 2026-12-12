"""`Climb.mode`: how the target agent is exercised. A target names the modes it runs
(`ModeCapable`); one that does not runs ``workflow`` only, and a climb in a mode its target
does not run is refused at declare, before anything is written or spent."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import ModeCapable
from auto_hillclimb.core.types import Climb, RunMode
from tests.support import SpyTarget, make_climb, run_climb


class _Moded(SpyTarget):
    def __init__(self, climb: Climb, modes: frozenset[RunMode]) -> None:
        super().__init__(climb)
        self._modes = modes

    def modes(self) -> frozenset[RunMode]:
        return self._modes


class TestRunModeDeclared:
    def test_given_no_mode_when_declared_then_it_is_workflow_and_the_hash_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        assert climb.mode == "workflow"
        assert climb.model_copy(update={"mode": "workflow"}).fingerprint() == climb.fingerprint()
        assert climb.model_copy(update={"mode": "auto"}).fingerprint() != climb.fingerprint()

    def test_given_an_unknown_mode_when_validated_then_it_is_refused(self, tmp_path: Path) -> None:
        body = make_climb(tmp_path).model_dump(mode="json")
        with pytest.raises(ValueError, match="mode"):
            Climb.model_validate({**body, "mode": "batch"})


class TestRunModeRefusedAtDeclare:
    async def test_given_a_target_without_modes_when_a_climb_asks_auto_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "auto"})
        target = SpyTarget(climb)
        assert isinstance(target, ModeCapable) is False
        with pytest.raises(ClimbRefused) as refused:
            await run_climb(climb, tmp_path / "run", target=target)
        assert str(refused.value) == "target fake does not run mode auto: it runs workflow"
        assert (tmp_path / "run").exists() is False
        assert target.ran == []

    async def test_given_a_target_that_runs_auto_when_a_climb_asks_interactive_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        target = _Moded(climb, frozenset({"workflow", "auto"}))
        with pytest.raises(ClimbRefused) as refused:
            await run_climb(climb, tmp_path / "run", target=target)
        assert str(refused.value) == (
            "target fake does not run mode interactive: it runs workflow, auto"
        )

    async def test_given_a_target_that_runs_the_mode_when_declared_then_the_climb_runs(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"mode": "auto"})
        target = _Moded(climb, frozenset({"workflow", "auto"}))
        terminal = await run_climb(climb, tmp_path / "run", target=target)
        assert terminal.kind == "reported"
        assert target.ran != []
