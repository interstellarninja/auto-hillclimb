from __future__ import annotations

from collections.abc import Mapping

import pytest

from auto_hillclimb.core.aggregate import aggregate_reward
from auto_hillclimb.core.types import (
    Arm,
    ArmKind,
    Attempt,
    AttemptStatus,
    CaseResult,
    CriterionResult,
    EpochPlan,
    Pool,
    Selection,
    Threshold,
    ThresholdResult,
    WinRule,
)
from auto_hillclimb.strategies.race import RaceStrategy

STRATEGY = RaceStrategy(arms_per_epoch=3, resamples=200)


def arm(arm_id: str, kind: ArmKind = "candidate") -> Arm:
    return Arm(id=arm_id, parent_id=None if kind == "base" else "base", kind=kind, fingerprint="f")


def attempt(
    arm_id: str,
    passes: tuple[int, int],
    *,
    status: AttemptStatus = "scored",
    cost: float = 0.02,
    gate: bool = True,
) -> Attempt:
    """Two cases of four criteria each; ``passes`` is how many pass in each."""
    results = tuple(
        CaseResult(
            arm_id=arm_id,
            case_id=f"c{i}",
            trial=0,
            route="capabilities",
            split="full",
            status="scored",
            criteria=tuple(
                CriterionResult(id=f"k{k}", verdict="pass" if k < n else "fail") for k in range(4)
            ),
            reward=n / 4,
            gates={"deliverable": gate},
        )
        for i, n in enumerate(passes)
    )
    return Attempt(
        arm_id=arm_id,
        epoch=1,
        stage="full",
        status=status,
        case_results=results,
        mean_reward=sum(passes) / 8,
        cost_usd=cost,
    )


def pool(*arm_ids: str) -> Pool:
    return Pool(
        incumbent_id="base",
        arms=(arm("base", "base"), arm("e1-control", "control"), *(arm(i) for i in arm_ids)),
        attempts=(attempt("base", (2, 2)),),
    )


def select(*attempts: Attempt, noise: float | None = 0.0, min_effect: float = 0.0) -> Selection:
    ids = [a.arm_id for a in attempts if a.arm_id != "e1-control"]
    strategy = RaceStrategy(arms_per_epoch=3, min_effect=min_effect, resamples=200)
    return strategy.select(pool(*ids), attempts, noise)


class TestRacePlan:
    def test_given_a_pool_when_planned_then_every_arm_starts_from_its_base_with_a_control(
        self,
    ) -> None:
        assert STRATEGY.plan(pool(), 2) == EpochPlan(
            epoch=2, parent_id="base", arms=3, control=True
        )


class TestRaceWithoutAControl:
    def test_given_control_off_when_planned_then_the_epoch_has_no_control(self) -> None:
        strategy = RaceStrategy(arms_per_epoch=1, control=False)
        assert strategy.plan(pool(), 1) == EpochPlan(
            epoch=1, parent_id="base", arms=1, control=False
        )


class TestRaceWithoutANoiseReading:
    def test_given_no_noise_reading_when_an_arm_leads_by_far_then_there_is_no_winner(self) -> None:
        selection = select(attempt("e1-a1", (4, 4)), noise=None)
        assert (selection.winner_id, selection.noise_reading) == (None, None)
        assert selection.reason == (
            "the noise reading was not measured (the base arm was scored once), so no lead "
            "over base can be told from noise and no arm is selected"
        )
        assert [(s.arm_id, s.lead, s.eligible) for s in selection.standings] == [
            ("e1-a1", 0.5, True)
        ]


class TestRaceVerifierMargin:
    def test_given_a_lead_clearing_both_bars_only_without_the_margin_when_selected_then_none_wins(
        self,
    ) -> None:
        strategy = RaceStrategy(arms_per_epoch=3, min_effect=0.1, margin=0.05, resamples=200)
        selection = strategy.select(pool("e1-a1"), (attempt("e1-a1", (3, 2)),), 0.0)
        assert selection.winner_id is None
        assert selection.verifier_margin == 0.05
        assert selection.reason == (
            "no arm leads base by more than the noise reading 0.0000 and by at least the "
            "minimum effect 0.1000, each raised by the verifier margin 0.0500"
        )

    def test_given_a_lead_clearing_both_bars_with_the_margin_when_selected_then_it_wins(
        self,
    ) -> None:
        strategy = RaceStrategy(arms_per_epoch=3, min_effect=0.1, margin=0.05, resamples=200)
        selection = strategy.select(pool("e1-a1"), (attempt("e1-a1", (4, 2)),), 0.0)
        assert selection.winner_id == "e1-a1"
        assert selection.reason == (
            "e1-a1 leads base by +0.2500, more than the noise reading 0.0000 and at least the "
            "minimum effect 0.1000, each raised by the verifier margin 0.0500"
        )


class TestRaceSelect:
    def test_given_an_arm_leading_by_more_than_the_noise_when_selected_then_it_wins(self) -> None:
        selection = select(attempt("e1-control", (2, 2)), attempt("e1-a1", (3, 3)), noise=0.1)
        assert (selection.winner_id, selection.prior_incumbent_id, selection.epoch) == (
            "e1-a1",
            "base",
            1,
        )
        assert selection.reason == (
            "e1-a1 leads base by +0.2500, more than the noise reading 0.1000 "
            "and at least the minimum effect 0.0000"
        )
        assert [(s.arm_id, s.lead, s.eligible) for s in selection.standings] == [
            ("e1-control", 0.0, True),
            ("e1-a1", 0.25, True),
        ]

    def test_given_a_lead_inside_the_noise_when_selected_then_there_is_no_winner(self) -> None:
        selection = select(attempt("e1-a1", (3, 2)), attempt("e1-a2", (2, 2)), noise=0.125)
        assert selection.winner_id is None
        assert selection.reason == (
            "no arm leads base by more than the noise reading 0.1250 "
            "and by at least the minimum effect 0.0000"
        )

    def test_given_no_noise_and_a_lead_below_the_minimum_effect_when_selected_then_no_arm_wins(
        self,
    ) -> None:
        selection = select(attempt("e1-a1", (3, 2)), noise=0.0, min_effect=0.2)
        assert (selection.winner_id, selection.min_effect) == (None, 0.2)
        assert selection.standings[0].lead == 0.125
        assert selection.reason == (
            "no arm leads base by more than the noise reading 0.0000 "
            "and by at least the minimum effect 0.2000"
        )

    def test_given_no_noise_and_a_lead_at_the_minimum_effect_when_selected_then_the_arm_wins(
        self,
    ) -> None:
        selection = select(attempt("e1-a1", (3, 2)), noise=0.0, min_effect=0.125)
        assert (selection.winner_id, selection.min_effect) == ("e1-a1", 0.125)

    def test_given_a_lead_over_the_minimum_effect_but_inside_the_noise_when_selected_then_none_wins(
        self,
    ) -> None:
        selection = select(attempt("e1-a1", (3, 2)), noise=0.125, min_effect=0.05)
        assert selection.winner_id is None

    def test_given_two_leading_arms_when_selected_then_the_larger_lead_wins(self) -> None:
        selection = select(attempt("e1-a1", (3, 2)), attempt("e1-a2", (4, 3)))
        assert selection.winner_id == "e1-a2"

    def test_given_a_tie_when_selected_then_the_cheaper_arm_wins(self) -> None:
        selection = select(attempt("e1-a1", (3, 3), cost=0.05), attempt("e1-a2", (3, 3), cost=0.01))
        assert selection.winner_id == "e1-a2"

    def test_given_a_control_that_leads_when_selected_then_it_cannot_win(self) -> None:
        selection = select(attempt("e1-control", (4, 4)), attempt("e1-a1", (2, 2)))
        assert selection.winner_id is None

    def test_given_a_leading_arm_in_a_comparison_slot_when_selected_then_the_next_arm_wins(
        self,
    ) -> None:
        strategy = RaceStrategy(arms_per_epoch=3, resamples=200, comparison_slots=("a2",))
        attempts = (attempt("e1-a1", (3, 2)), attempt("e1-a2", (4, 4)))
        selection = strategy.select(pool("e1-a1", "e1-a2"), attempts, 0.0)
        assert selection.winner_id == "e1-a1"
        assert [(s.arm_id, s.eligible, s.lead, s.note) for s in selection.standings] == [
            ("e1-a1", True, 0.125, ""),
            ("e1-a2", True, 0.5, "comparison only: never selected"),
        ]

    def test_given_only_a_comparison_arm_leading_when_selected_then_there_is_no_winner(
        self,
    ) -> None:
        strategy = RaceStrategy(arms_per_epoch=3, resamples=200, comparison_slots=("a1",))
        selection = strategy.select(pool("e1-a1"), (attempt("e1-a1", (4, 4)),), 0.0)
        assert selection.winner_id is None

    def test_given_a_leading_arm_with_a_failed_hard_gate_when_selected_then_it_cannot_win(
        self,
    ) -> None:
        selection = select(attempt("e1-a1", (4, 4), gate=False))
        assert selection.winner_id is None
        assert [(s.eligible, s.note) for s in selection.standings] == [
            (False, "hard gate failed: c0:deliverable, c1:deliverable")
        ]

    def test_given_a_leading_arm_that_timed_out_when_selected_then_it_cannot_win(self) -> None:
        selection = select(attempt("e1-a1", (4, 4), status="timeout"))
        assert selection.winner_id is None
        assert selection.standings[0].note == "not comparable: timeout"

    def test_given_a_scored_arm_when_selected_then_its_standing_carries_the_statistics(
        self,
    ) -> None:
        standing = select(attempt("e1-a1", (4, 4))).standings[0]
        assert (standing.criteria_passed, standing.criteria_total) == (8, 8)
        assert (standing.reward_low, standing.reward_high) == (1.0, 1.0)
        assert standing.pass_rate_low == pytest.approx(0.6756, abs=1e-4)
        assert standing.pass_rate_high == pytest.approx(1.0)
        assert standing.mcnemar_p == 0.125


def trials(arm_id: str, by_case: Mapping[str, tuple[float, ...]]) -> Attempt:
    """Pass-or-fail cells: per case, one reward per trial."""
    results = tuple(
        CaseResult(
            arm_id=arm_id,
            case_id=case,
            trial=t,
            route="capabilities",
            split="full",
            status="scored",
            criteria=(CriterionResult(id="task", verdict="pass" if r else "fail"),),
            reward=r,
        )
        for case, rewards in by_case.items()
        for t, r in enumerate(rewards)
    )
    return Attempt(arm_id=arm_id, epoch=1, stage="full", status="scored", case_results=results)


GROUPS = {"c1": "rule_a", "c2": "rule_b", "c3": "rule_b"}
BASE_CELLS = {"c1": (1.0, 1.0), "c2": (1.0, 0.0), "c3": (0.0, 0.0)}


class TestRaceGroups:
    def _select(self, arm_cells: dict[str, tuple[float, ...]]) -> Selection:
        base = trials("base", BASE_CELLS)
        base = base.model_copy(
            update={"mean_reward": aggregate_reward(base.case_results, "pass_hat_k")}
        )
        candidate = trials("e1-a1", arm_cells)
        candidate = candidate.model_copy(
            update={"mean_reward": aggregate_reward(candidate.case_results, "pass_hat_k")}
        )
        strategy = RaceStrategy(
            arms_per_epoch=1, resamples=50, aggregate="pass_hat_k", groups=GROUPS
        )
        state = Pool(
            incumbent_id="base", arms=(arm("base", "base"), arm("e1-a1")), attempts=(base,)
        )
        return strategy.select(state, (candidate,), 0.0)

    def test_given_an_arm_that_gains_overall_and_loses_a_group_when_selected_then_none(
        self,
    ) -> None:
        # pass^2: base 1/3 (c1 only); arm 2/3 (c2, c3) but rule_a falls from 1.0 to 0.0.
        selection = self._select({"c1": (1.0, 0.0), "c2": (1.0, 1.0), "c3": (1.0, 1.0)})
        (standing,) = selection.standings
        assert selection.winner_id is None
        assert standing.eligible is False
        assert standing.note == "a group regressed: rule_a 0.000 < 1.000"

    def test_given_an_arm_that_gains_with_no_group_falling_when_selected_then_it_wins(
        self,
    ) -> None:
        selection = self._select({"c1": (1.0, 1.0), "c2": (1.0, 1.0), "c3": (0.0, 1.0)})
        assert selection.winner_id == "e1-a1"
        assert selection.standings[0].lead == pytest.approx(1 / 3)


def select_with(
    *attempts: Attempt,
    thresholds: tuple[Threshold, ...],
    win_rule: WinRule = "beat_incumbent",
    noise: float = 0.0,
) -> Selection:
    ids = [a.arm_id for a in attempts]
    strategy = RaceStrategy(
        arms_per_epoch=3, resamples=200, thresholds=thresholds, win_rule=win_rule
    )
    return strategy.select(pool(*ids), attempts, noise)


class TestThresholds:
    """Bars declared before the climb: a hard one makes an arm ineligible; the win rule says
    whether a winner must beat the base, reach every bar, or both."""

    def test_given_a_hard_threshold_missed_when_selected_then_the_leader_is_ineligible(
        self,
    ) -> None:
        bar = (Threshold(metric="criterion:k1", op=">=", value=1.0, hard=True),)
        selection = select_with(attempt("e1-a", (4, 1)), attempt("e1-b", (3, 2)), thresholds=bar)
        standing = {s.arm_id: s for s in selection.standings}
        assert selection.winner_id == "e1-b"
        assert standing["e1-a"].note == "hard threshold missed: criterion:k1 0.5000 >= 1.0000"
        assert standing["e1-a"].thresholds == (
            ThresholdResult(metric="criterion:k1", op=">=", value=1.0, hard=True, measured=0.5),
        )

    def test_given_goal_both_when_the_leader_misses_a_soft_bar_then_the_next_arm_wins(
        self,
    ) -> None:
        bar = (Threshold(metric="criterion:k3", op=">=", value=0.5),)
        a, b = attempt("e1-a", (3, 3)), attempt("e1-b", (4, 1))
        assert select_with(a, b, thresholds=bar).winner_id == "e1-a"
        both = select_with(a, b, thresholds=bar, win_rule="both")
        assert (both.winner_id, both.reason) == (
            "e1-b",
            "e1-b leads base by +0.1250, more than the noise reading 0.0000 and at least the "
            "minimum effect 0.0000, and reaches every threshold",
        )

    def test_given_goal_reach_when_an_arm_reaches_the_bars_inside_the_noise_then_it_wins(
        self,
    ) -> None:
        bar = (Threshold(metric="criterion:k2", op=">=", value=1.0),)
        a = attempt("e1-a", (3, 3))
        assert select_with(a, thresholds=bar, noise=0.5).winner_id is None
        reach = select_with(a, thresholds=bar, win_rule="reach_thresholds", noise=0.5)
        assert (reach.winner_id, reach.reason) == (
            "e1-a",
            "e1-a reaches every threshold base misses, and its mean is not below base's by "
            "more than the noise reading 0.5000",
        )

    def test_given_goal_reach_when_the_base_already_reaches_the_bars_then_no_arm_wins(
        self,
    ) -> None:
        bar = (Threshold(metric="criterion:k0", op=">=", value=1.0),)
        reach = select_with(attempt("e1-a", (4, 4)), thresholds=bar, win_rule="reach_thresholds")
        assert (reach.winner_id, reach.reason) == (
            None,
            "base already reaches every threshold, so no arm is selected for reaching them",
        )


class TestRaceNoiseOfTheIncumbent:
    """The noise reading is measured on the base once; a later incumbent has none of its own.
    The selection says so, and reads the epoch's control against the incumbent beside it."""

    def incumbent_pool(self) -> Pool:
        return Pool(
            incumbent_id="e1-a1",
            arms=(
                arm("base", "base"),
                arm("e1-a1"),
                arm("e2-control", "control"),
                arm("e2-a1"),
            ),
            attempts=(attempt("base", (2, 2)), attempt("e1-a1", (3, 3))),
        )

    def test_given_a_later_incumbent_when_selected_then_the_reading_says_where_it_was_measured(
        self,
    ) -> None:
        selection = RaceStrategy(arms_per_epoch=1, resamples=200).select(
            self.incumbent_pool(),
            (attempt("e2-control", (3, 2)), attempt("e2-a1", (4, 4))),
            0.0,
        )
        assert (selection.winner_id, selection.noise_measured_on) == ("e2-a1", "base")
        assert selection.incumbent_noise == pytest.approx(0.125)
        assert selection.reason == (
            "e2-a1 leads e1-a1 by +0.2500, more than the noise reading 0.0000 and at least the "
            "minimum effect 0.0000; the noise reading was measured on base, not on e1-a1 "
            "(e2-control against e1-a1: 0.1250)"
        )

    def test_given_the_base_as_incumbent_when_selected_then_nothing_is_added(self) -> None:
        selection = select(attempt("e1-control", (2, 2)), attempt("e1-a1", (3, 3)), noise=0.1)
        assert (selection.noise_measured_on, selection.incumbent_noise) == ("base", None)
        assert "measured on" not in selection.reason
