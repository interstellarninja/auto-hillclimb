from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import EpochPlan, Pool, Topology
from auto_hillclimb.steering.strategy import strategy_for
from auto_hillclimb.strategies.archive import ArchiveStrategy
from auto_hillclimb.strategies.frontier import FrontierStrategy
from auto_hillclimb.strategies.line import LineStrategy
from auto_hillclimb.strategies.race import RaceStrategy
from tests.support import make_climb


class TestStrategyFor:
    def test_given_a_race_when_built_then_it_is_the_race_with_the_declared_arms(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, arms_per_epoch=3)
        strategy = strategy_for(climb)
        assert isinstance(strategy, RaceStrategy)
        assert strategy.plan(Pool(incumbent_id="base"), 1) == EpochPlan(
            epoch=1, parent_id="base", arms=3, control=True
        )

    @pytest.mark.parametrize(
        ("name", "built"),
        [("line", LineStrategy), ("archive", ArchiveStrategy), ("frontier", FrontierStrategy)],
    )
    def test_given_a_built_topology_when_built_then_its_strategy_is_returned(
        self, tmp_path: Path, name: Topology, built: type
    ) -> None:
        climb = make_climb(tmp_path, arms_per_epoch=1).model_copy(
            update={"topology": name, "control": False}
        )
        assert isinstance(strategy_for(climb), built)

    @pytest.mark.parametrize(("arms", "control"), [(2, False), (1, True)])
    def test_given_a_line_with_more_than_one_arm_or_a_control_when_built_then_it_is_refused(
        self, tmp_path: Path, arms: int, control: bool
    ) -> None:
        climb = make_climb(tmp_path, arms_per_epoch=arms).model_copy(
            update={"topology": "line", "control": control}
        )
        with pytest.raises(ClimbRefused, match="a line runs one arm an epoch and no control"):
            strategy_for(climb)
