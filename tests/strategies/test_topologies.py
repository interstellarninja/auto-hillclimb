"""The line, the archive and the frontier on hand-built pools: their parents, and the keep rule
they all apply."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.core.types import (
    Arm,
    ArmKind,
    Attempt,
    AttemptStatus,
    CaseResult,
    Climb,
    CriterionResult,
    EpochPlan,
    Pool,
    Topology,
)
from auto_hillclimb.steering.strategy import strategy_for
from auto_hillclimb.strategies.archive import ArchiveStrategy
from auto_hillclimb.strategies.frontier import FrontierStrategy
from auto_hillclimb.strategies.keep import KeepRule
from auto_hillclimb.strategies.line import LineStrategy
from auto_hillclimb.strategies.sampling import epoch_rng
from tests.support import make_climb

KEEP = KeepRule(resamples=200)


def arm(arm_id: str, kind: ArmKind = "candidate", parent: str | None = "base") -> Arm:
    return Arm(id=arm_id, parent_id=None if kind == "base" else parent, kind=kind, fingerprint="f")


def attempt(
    arm_id: str,
    rewards: Sequence[float],
    *,
    status: AttemptStatus = "scored",
    gate: bool = True,
) -> Attempt:
    """One cell per case, case ``c<i>`` scoring ``rewards[i]``; one criterion per case."""
    results = tuple(
        CaseResult(
            arm_id=arm_id,
            case_id=f"c{i}",
            trial=0,
            route="capabilities",
            split="full",
            status="scored",
            criteria=(CriterionResult(id="k", verdict="pass" if r >= 0.5 else "fail"),),
            reward=r,
            gates={"deliverable": gate},
        )
        for i, r in enumerate(rewards)
    )
    return Attempt(
        arm_id=arm_id,
        epoch=1,
        stage="full",
        status=status,
        case_results=results,
        mean_reward=sum(rewards) / len(rewards),
        cost_usd=0.02,
    )


def climb_for(tmp: Path, topology: Topology) -> Climb:
    climb = make_climb(tmp, arms_per_epoch=2)
    if topology == "line":
        return climb.model_copy(
            update={"topology": topology, "arms_per_epoch": 1, "control": False}
        )
    return climb.model_copy(update={"topology": topology})


class TestLinePlan:
    def test_given_any_incumbent_when_planned_then_one_arm_starts_from_it_with_no_control(
        self,
    ) -> None:
        pool = Pool(incumbent_id="e1-a1", arms=(arm("base", "base"), arm("e1-a1")))
        assert LineStrategy(KEEP).plan(pool, 2) == EpochPlan(
            epoch=2, parent_id="e1-a1", arms=1, control=False
        )


class TestArchiveWeights:
    def pool(self) -> Pool:
        return Pool(
            incumbent_id="base",
            arms=(
                arm("base", "base"),
                arm("e1-control", "control"),
                arm("e1-a1"),
                arm("e1-a2"),
                arm("e1-a3"),
                arm("e1-a4"),
                arm("e2-a1", parent="e1-a1"),
            ),
            attempts=(
                attempt("base", (0.5, 0.5)),
                attempt("e1-control", (0.5, 0.5)),
                attempt("e1-a1", (0.75, 0.75)),
                attempt("e1-a2", (0.25, 0.25)),
                attempt("e1-a3", (1.0, 1.0), gate=False),
                attempt("e1-a4", (1.0, 1.0), status="crashed"),
                attempt("e2-a1", (1.0, 0.5)),
            ),
        )

    def test_given_a_pool_when_weighed_then_score_and_children_set_each_weight(self) -> None:
        def s(score: float) -> float:
            return 1 / (1 + math.exp(-10 * (score - 0.5)))

        weights = ArchiveStrategy(KEEP, arms_per_epoch=2, control=True, seed="x").weights(
            self.pool()
        )
        # The control, a failed hard gate and a crash are never parents. The base has four
        # children at the full run, e1-a1 one.
        assert list(weights) == ["base", "e1-a1", "e1-a2", "e2-a1"]
        assert weights == pytest.approx(
            {"base": s(0.5) / 5, "e1-a1": s(0.75) / 2, "e1-a2": s(0.25), "e2-a1": s(0.75)}
        )

    def test_given_many_epochs_when_planned_then_parents_follow_the_weights_and_repeat(
        self,
    ) -> None:
        strategy = ArchiveStrategy(KEEP, arms_per_epoch=2, control=True, seed="climb")
        pool = self.pool()
        plans = [strategy.plan(pool, r) for r in range(1, 4001)]
        assert plans == [strategy.plan(pool, r) for r in range(1, 4001)]
        weights = strategy.weights(pool)
        total = sum(weights.values())
        drawn = Counter(p.parent_id for p in plans)
        for parent, weight in weights.items():
            assert drawn[parent] / 4000 == pytest.approx(weight / total, abs=0.03)
        assert all(p.control == (p.parent_id == "base") for p in plans)
        assert {p.arms for p in plans} == {2}

    def test_given_another_climb_id_when_planned_then_the_draws_differ(self) -> None:
        pool = self.pool()
        one = ArchiveStrategy(KEEP, arms_per_epoch=2, control=True, seed="one")
        two = ArchiveStrategy(KEEP, arms_per_epoch=2, control=True, seed="two")
        assert [one.plan(pool, r) for r in range(1, 50)] != [
            two.plan(pool, r) for r in range(1, 50)
        ]


class TestEpochRng:
    def test_given_a_seed_and_epoch_when_drawn_twice_then_the_draws_match(self) -> None:
        assert epoch_rng("c", 3).random() == epoch_rng("c", 3).random()
        assert epoch_rng("c", 3).random() != epoch_rng("c", 4).random()


class TestFrontier:
    def strategy(self) -> FrontierStrategy:
        return FrontierStrategy(KEEP, arms_per_epoch=2, control=True, seed="x")

    def pool(self, *extra: tuple[str, tuple[float, ...]]) -> Pool:
        scored = (
            ("base", (0.0, 0.0, 0.0)),
            ("e1-a1", (0.9, 0.2, 0.5)),
            ("e1-a2", (0.4, 0.8, 0.5)),
            ("e1-a3", (0.3, 0.3, 0.4)),
            *extra,
        )
        return Pool(
            incumbent_id="base",
            arms=tuple(arm(i, "base" if i == "base" else "candidate") for i, _ in scored),
            attempts=tuple(attempt(i, r) for i, r in scored),
        )

    def test_given_arms_best_on_different_cases_when_fronted_then_each_holds_its_cases(
        self,
    ) -> None:
        strategy = self.strategy()
        assert strategy.fronts(self.pool()) == {
            "c0": frozenset({"e1-a1"}),
            "c1": frozenset({"e1-a2"}),
            "c2": frozenset({"e1-a1", "e1-a2"}),
        }
        assert strategy.weights(self.pool()) == {"e1-a1": 2, "e1-a2": 2}

    def test_given_an_arm_whose_every_front_is_shared_when_fronted_then_it_is_pruned(
        self,
    ) -> None:
        # e1-a4 ties e1-a1 on c0 only and has the lower mean: e1-a1 covers that case.
        pool = self.pool(("e1-a4", (0.9, 0.0, 0.0)))
        assert self.strategy().fronts(pool)["c0"] == frozenset({"e1-a1"})
        assert self.strategy().weights(pool) == {"e1-a1": 2, "e1-a2": 2}

    def test_given_a_front_when_planned_then_the_parent_is_on_it_and_the_draw_repeats(
        self,
    ) -> None:
        strategy, pool = self.strategy(), self.pool()
        plans = [strategy.plan(pool, r) for r in range(1, 200)]
        assert {p.parent_id for p in plans} == {"e1-a1", "e1-a2"}
        assert plans == [strategy.plan(pool, r) for r in range(1, 200)]
        assert not any(p.control for p in plans)


class TestKeepRuleInEveryTopology:
    """A lead inside the noise is kept by none of them; a lead beyond it by all of them."""

    @pytest.mark.parametrize("topology", ["race", "line", "archive", "frontier"])
    def test_given_a_lead_inside_the_noise_when_selected_then_no_topology_keeps_it(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        strategy = strategy_for(climb_for(tmp_path, topology))
        pool = Pool(
            incumbent_id="base",
            arms=(arm("base", "base"), arm("e1-a1")),
            attempts=(attempt("base", (0.5, 0.5)),),
        )
        lead = (attempt("e1-a1", (0.625, 0.625)),)
        assert strategy.select(pool, lead, 0.2).winner_id is None
        assert strategy.select(pool, lead, 0.1).winner_id == "e1-a1"

    @pytest.mark.parametrize("topology", ["archive", "frontier"])
    def test_given_a_child_of_another_parent_when_selected_then_the_incumbent_is_the_bar(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        strategy = strategy_for(climb_for(tmp_path, topology))
        pool = Pool(
            incumbent_id="e1-a1",
            arms=(arm("base", "base"), arm("e1-a1"), arm("e1-a2"), arm("e2-a1", parent="e1-a2")),
            attempts=(
                attempt("base", (0.25, 0.25)),
                attempt("e1-a1", (0.75, 0.75)),
                attempt("e1-a2", (0.5, 0.5)),
            ),
        )
        # Far above its parent e1-a2, inside the bar against the incumbent e1-a1.
        selection = strategy.select(pool, (attempt("e2-a1", (0.75, 0.875)),), 0.1)
        assert (selection.prior_incumbent_id, selection.winner_id) == ("e1-a1", None)
