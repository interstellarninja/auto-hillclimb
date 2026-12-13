from __future__ import annotations

import pytest

from auto_hillclimb.core.types import PROPOSER_KEY, CellKey, Reservation
from auto_hillclimb.services.budget import BudgetGuard

A1: CellKey = ("arm", "c1", 0)
A2: CellKey = ("arm", "c2", 0)
B1: CellKey = ("other", "c1", 0)
PROPOSE: CellKey = (PROPOSER_KEY, "epoch-1", 0)


def guard(cap: float = 1.0, proposer: float = 0.0) -> BudgetGuard:
    return BudgetGuard(cap_usd=cap, cell_estimate_usd=0.25, proposer_estimate_usd=proposer)


class TestBudgetGuardRate:
    def test_given_nothing_measured_when_rated_then_it_is_the_cell_estimate(self) -> None:
        assert guard().rate(A1) == 0.25

    def test_given_a_measured_case_when_rated_then_it_is_its_largest_spend(self) -> None:
        budget = guard()
        budget.restore(A1, 0.1)
        budget.restore(B1, 0.4)
        assert budget.rate(("new", "c1", 3)) == 0.4

    def test_given_another_case_measured_when_rated_then_it_is_the_largest_anywhere(self) -> None:
        budget = guard()
        budget.restore(A1, 0.1)
        assert budget.rate(A2) == 0.1

    def test_given_a_proposer_call_when_rated_then_cell_spend_is_not_used(self) -> None:
        budget = guard(proposer=0.5)
        budget.restore(A1, 0.1)
        assert budget.rate(PROPOSE) == 0.5
        budget.restore(PROPOSE, 0.7)
        assert (budget.rate((PROPOSER_KEY, "epoch-2", 0)), budget.rate(A2)) == (0.7, 0.1)


class TestBudgetGuardReserve:
    def test_given_room_under_the_cap_when_reserved_then_the_amount_is_held(self) -> None:
        budget = guard()
        assert budget.reserve(A1) == Reservation(key=A1, amount=0.25)
        assert (budget.spent_usd, budget.reserved_usd) == (0.0, 0.25)

    def test_given_reservations_filling_the_cap_when_one_more_is_asked_then_it_is_refused(
        self,
    ) -> None:
        budget = guard(cap=0.5)
        held = [budget.reserve(A1), budget.reserve(A2)]
        assert budget.reserve(B1) is None
        assert [r is not None for r in held] == [True, True]
        assert budget.skipped == [B1]

    def test_given_spend_at_the_cap_when_reserved_then_it_is_refused(self) -> None:
        budget = guard(cap=0.5)
        budget.restore(A1, 0.3)
        assert budget.reserve(A2) is None
        assert budget.spent_usd == 0.3

    def test_given_spend_that_leaves_exactly_one_cell_when_reserved_then_it_is_allowed(
        self,
    ) -> None:
        budget = guard(cap=0.3)
        for _ in range(2):
            reservation = budget.reserve(A1)
            assert reservation is not None
            budget.settle(reservation, 0.1)
        assert budget.reserve(A1) == Reservation(key=A1, amount=0.1)

    def test_given_a_reservation_when_settled_then_the_actual_cost_replaces_it(self) -> None:
        budget = guard()
        reservation = budget.reserve(A1)
        assert reservation is not None
        budget.settle(reservation, 0.07)
        assert (budget.spent_usd, budget.reserved_usd, budget.rate(A1)) == (0.07, 0.0, 0.07)

    def test_given_a_reservation_when_released_then_nothing_is_spent(self) -> None:
        budget = guard()
        reservation = budget.reserve(A1)
        assert reservation is not None
        budget.release(reservation)
        assert (budget.spent_usd, budget.reserved_usd, budget.rate(A1)) == (0.0, 0.0, 0.25)

    def test_given_a_settled_reservation_when_settled_again_then_it_is_an_error(self) -> None:
        budget = guard()
        reservation = budget.reserve(A1)
        assert reservation is not None
        budget.settle(reservation, 0.1)
        with pytest.raises(ValueError):
            budget.settle(reservation, 0.1)

    def test_given_spend_restored_from_an_earlier_process_when_read_then_it_counts(self) -> None:
        budget = guard(cap=0.5)
        budget.restore(A1, 0.2)
        budget.restore(PROPOSE, 0.2)
        assert budget.spent_usd == pytest.approx(0.4)
        assert budget.cap_usd == 0.5


BASE: CellKey = ("base", "c1", 0)
REPEAT: CellKey = ("base-repeat", "c1", 0)


def phased(cap: float = 10.0, baseline: float = 0.5, epochs: float = 0.6) -> BudgetGuard:
    return BudgetGuard(
        cap_usd=cap,
        cell_estimate_usd=0.25,
        proposer_estimate_usd=0.2,
        baseline_cap_usd=baseline,
        epochs_cap_usd=epochs,
    )


class TestBudgetGuardPhaseCaps:
    def test_given_a_baseline_cap_when_the_base_arm_fills_it_then_a_third_base_cell_is_refused(
        self,
    ) -> None:
        budget = phased()
        held = [budget.reserve(BASE), budget.reserve(REPEAT)]
        assert [r is not None for r in held] == [True, True]
        assert budget.reserve(("base", "c2", 0)) is None

    def test_given_a_full_baseline_phase_when_a_epoch_cell_is_asked_then_it_is_still_served(
        self,
    ) -> None:
        budget = phased()
        budget.restore(BASE, 0.5)
        assert budget.reserve(BASE) is None
        assert budget.reserve(A1) == Reservation(key=A1, amount=0.5)

    def test_given_a_epochs_cap_when_the_proposer_and_arms_fill_it_then_the_next_is_refused(
        self,
    ) -> None:
        budget = phased()
        budget.restore(PROPOSE, 0.2)
        budget.restore(A1, 0.2)
        assert (budget.phase_spent_usd("epochs"), budget.phase_spent_usd("baseline")) == (0.4, 0.0)
        assert budget.reserve(A2) == Reservation(key=A2, amount=0.2)
        assert budget.reserve(B1) is None
        assert budget.reserve(BASE) == Reservation(key=BASE, amount=0.2)

    def test_given_no_phase_caps_when_reserved_then_only_the_whole_cap_applies(self) -> None:
        budget = guard(cap=0.5)
        assert budget.reserve(BASE) is not None
        assert budget.reserve(A1) is not None
        assert budget.reserve(A2) is None


class TestWallTime:
    def test_given_no_bound_when_time_passes_then_calls_are_still_reserved(self) -> None:
        now = [0.0]
        budget = BudgetGuard(cap_usd=1.0, cell_estimate_usd=0.0, clock=lambda: now[0])
        now[0] = 1e9
        assert budget.reserve(A1) is not None

    def test_given_a_free_model_when_the_wall_time_is_up_then_no_call_is_started(self) -> None:
        now = [100.0]
        budget = BudgetGuard(
            cap_usd=1.0, cell_estimate_usd=0.0, max_wall_s=60.0, clock=lambda: now[0]
        )
        first = budget.reserve(A1)
        assert first is not None
        budget.settle(first, 0.0)
        now[0] = 160.0
        assert budget.reserve(A2) is not None
        now[0] = 160.5
        assert budget.reserve(B1) is None
        assert budget.skipped == [B1]
