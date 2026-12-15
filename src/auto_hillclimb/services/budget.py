"""A hard spend cap, measured, never guessed.

Before a call starts the guard reserves what it is expected to cost at the rate already
measured; if the cap cannot cover it, the call is not started. Calls in flight hold their
reservation, so parallel starts cannot overshoot together.

```
rate(arm, case, trial) = largest measured spend on that case
                         else the largest measured anywhere (cells only)
                         else cell_estimate
rate(proposer call)    = largest measured proposer call, else proposer_estimate
rate(classifier call)  = largest measured classifier call, else classifier_estimate
rate(driver call)      = largest measured driver call, else driver_estimate
rate(owner call)       = largest measured owner call, else owner_estimate
start only if  spent + reserved + rate <= cap
          and  the same holds inside the call's phase, when that phase declares a cap
          and  this process has run for no more than max_wall_s, when one is declared
```

A model that costs $0 (a local server) never raises ``spent``, so the cap alone bounds nothing
for it; ``max_wall_s`` is the bound then. It counts from the moment the guard is made, so a
resumed climb gets a fresh allowance, and it stops starting calls (the ones in flight finish).

Two phases can carry a cap of their own, so one part of a climb cannot spend the other's
share: ``baseline`` is the base arm's cells, ``epochs`` is every proposer, classifier and owner call
and every other arm's cells.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    CLASSIFIER_KEY,
    DRIVER_KEY,
    OWNER_KEY,
    PROPOSER_KEY,
    CellKey,
    Reservation,
)

__all__ = ["BudgetGuard"]

_EPSILON = 1e-9
#: Reservation slots that are calls, not cells: each is rated on its own measurements.
_CALLS = (PROPOSER_KEY, CLASSIFIER_KEY, DRIVER_KEY, OWNER_KEY)


class BudgetGuard:
    def __init__(
        self,
        *,
        cap_usd: float,
        cell_estimate_usd: float,
        proposer_estimate_usd: float = 0.0,
        classifier_estimate_usd: float = 0.0,
        driver_estimate_usd: float = 0.0,
        owner_estimate_usd: float = 0.0,
        baseline_cap_usd: float | None = None,
        epochs_cap_usd: float | None = None,
        max_wall_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cap_usd = cap_usd
        self._max_wall_s = max_wall_s
        self.wall_refused = False
        self._clock = clock
        self._started = clock()
        self._phase_caps = {"baseline": baseline_cap_usd, "epochs": epochs_cap_usd}
        self._phase_spent = {"baseline": 0.0, "epochs": 0.0}
        self._cell_estimate_usd = cell_estimate_usd
        self._proposer_estimate_usd = proposer_estimate_usd
        self._classifier_estimate_usd = classifier_estimate_usd
        self._driver_estimate_usd = driver_estimate_usd
        self._owner_estimate_usd = owner_estimate_usd
        self._spent_usd = 0.0
        self._measured: dict[str, list[float]] = {}
        self._in_flight: list[Reservation] = []
        self.skipped: list[CellKey] = []

    @property
    def cap_usd(self) -> float:
        return self._cap_usd

    @property
    def spent_usd(self) -> float:
        return self._spent_usd

    @property
    def reserved_usd(self) -> float:
        return sum(r.amount for r in self._in_flight)

    @property
    def wall_spent(self) -> bool:
        """True once this process has run longer than ``max_wall_s`` (never, when none)."""
        return self._max_wall_s is not None and self._clock() - self._started > self._max_wall_s

    @staticmethod
    def _slot(key: CellKey) -> str:
        return key[0] if key[0] in _CALLS else f"case:{key[1]}"

    @staticmethod
    def phase(key: CellKey) -> str:
        return "baseline" if key[0] in (BASE_ARM_ID, BASE_REPEAT_ARM_ID) else "epochs"

    def phase_spent_usd(self, phase: str) -> float:
        return self._phase_spent[phase]

    def _phase_full(self, key: CellKey, amount: float) -> bool:
        phase = self.phase(key)
        cap = self._phase_caps[phase]
        if cap is None:
            return False
        held = sum(r.amount for r in self._in_flight if self.phase(r.key) == phase)
        return self._phase_spent[phase] + held + amount > cap + _EPSILON

    def rate(self, key: CellKey) -> float:
        slot = self._slot(key)
        if slot in self._measured:
            return max(self._measured[slot])
        if slot == PROPOSER_KEY:
            return self._proposer_estimate_usd
        if slot == CLASSIFIER_KEY:
            return self._classifier_estimate_usd
        if slot == DRIVER_KEY:
            return self._driver_estimate_usd
        if slot == OWNER_KEY:
            return self._owner_estimate_usd
        cells = [v for s, vs in self._measured.items() if s not in _CALLS for v in vs]
        return max(cells) if cells else self._cell_estimate_usd

    def reserve(self, key: CellKey) -> Reservation | None:
        """Hold the expected cost of one call, or None when the cap cannot cover it or the wall
        time is up."""
        amount = self.rate(key)
        over = self._spent_usd + self.reserved_usd + amount > self._cap_usd + _EPSILON
        self.wall_refused = not over and self.wall_spent
        if over or self.wall_refused or self._phase_full(key, amount):
            self.skipped.append(key)
            return None
        reservation = Reservation(key=key, amount=amount)
        self._in_flight.append(reservation)
        return reservation

    def settle(self, reservation: Reservation, actual_usd: float) -> None:
        """Replace the reservation with what the call really cost."""
        self._in_flight.remove(reservation)
        self.restore(reservation.key, actual_usd)

    def release(self, reservation: Reservation) -> None:
        """A call that never ran to an end and spent nothing measurable."""
        self._in_flight.remove(reservation)

    def restore(self, key: CellKey, actual_usd: float) -> None:
        """Count spend recorded by an earlier process: a resumed climb keeps one cap."""
        self._spent_usd += actual_usd
        self._phase_spent[self.phase(key)] += actual_usd
        self._measured.setdefault(self._slot(key), []).append(actual_usd)
