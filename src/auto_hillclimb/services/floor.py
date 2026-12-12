"""A climb's floor: its own benchmark and the one ``Climb.floor`` names, run as one.

The engine reads the climb's own route (`core.routes`); the floor's cases sit on other routes
and are a floor an arm may not fall below. Built by the composition root for reading cases and
by the route wrapper for running (`steering.routes.route_adapters`).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import BenchmarkAdapter
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, CaseScore, Climb, Limits, RunOutcome, Split

__all__ = ["FloorBenchmark"]


class FloorBenchmark:
    """A climb's own benchmark and its floor's, as one: the cases of both, each scored by its
    own benchmark, and hashes over both. A floor case on the climb's own route, or a case id
    both benchmarks use, is refused."""

    def __init__(self, own: BenchmarkAdapter, floor: BenchmarkAdapter, climb: Climb) -> None:
        self._own = own
        self._floor = floor
        self._route = climb.route
        self._floor_ids: frozenset[str] | None = None

    def _ids(self) -> frozenset[str]:
        if self._floor_ids is None:
            splits: tuple[Split, ...] = ("spike", "full", "held_out")
            floor = [c for s in splits for c in self._floor.cases(s)]
            own = {c.id for s in splits for c in self._own.cases(s)}
            on_route = sorted(c.id for c in floor if c.route == self._route)
            if on_route:
                raise ClimbRefused(
                    f"a floor case is on the climb's own route {self._route}: "
                    + ", ".join(on_route)
                )
            both = sorted(own & {c.id for c in floor})
            if both:
                raise ClimbRefused(f"the floor and the climb share case ids: {', '.join(both)}")
            self._floor_ids = frozenset(c.id for c in floor)
        return self._floor_ids

    def _of(self, case_id: str) -> BenchmarkAdapter:
        return self._floor if case_id in self._ids() else self._own

    def cases(self, split: Split) -> tuple[Case, ...]:
        self._ids()
        return (*self._own.cases(split), *self._floor.cases(split))

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        return self._of(case.id).stage(case, workdir)

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        return await self._of(case.id).score(case, outcome, limits)

    def release(self, staged: CaseInput) -> None:
        self._of(staged.case_id).release(staged)

    def content_hash(self) -> str:
        return _pair("floor", self._own.content_hash(), self._floor.content_hash())

    def scorer_hash(self) -> str:
        return _pair("floor", self._own.scorer_hash(), self._floor.scorer_hash())


def _pair(kind: str, first: str, second: str) -> str:
    return hashlib.sha256(json.dumps([kind, first, second]).encode("utf-8")).hexdigest()
