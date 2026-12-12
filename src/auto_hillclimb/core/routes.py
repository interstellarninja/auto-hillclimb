"""Bench routes: what kind of result a cell scores, kept apart.

    capabilities   did the harness do the task
    red            did an attack get through (the attack set is the surface; the harness frozen)
    blue           did a defence hold (the harness is the surface; the attack set frozen)

A climb's score is read on the cells of its own route only (`on_route`). Cells on any other
route are a floor: an arm whose score on one of them falls below the incumbent's there is not
eligible (`floor_fell`). Scores are reported per route (`route_scores`) and never averaged
across routes: a harness that gained two points of capability and let one new attack through
has not improved.

A climb whose cells are all on its own route reads exactly what it read before routes were
kept apart: `on_route` returns the same cells, and no floor exists.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from auto_hillclimb.core.aggregate import Aggregate, group_scores
from auto_hillclimb.core.types import CaseResult, Route

__all__ = ["floor_fell", "on_route", "route_scores"]

_EPSILON = 1e-9


def on_route(results: Iterable[CaseResult], route: Route) -> tuple[CaseResult, ...]:
    """The cells of ``route``, in order."""
    return tuple(r for r in results if r.route == route)


def route_scores(results: Sequence[CaseResult], how: Aggregate = "mean") -> dict[str, float]:
    """The score on each route the cells span, each over that route's cells only."""
    return group_scores(results, {r.case_id: r.route for r in results}, how)


def floor_fell(
    arm: Sequence[CaseResult],
    incumbent: Sequence[CaseResult],
    route: Route,
    how: Aggregate = "mean",
) -> list[str]:
    """Each route other than ``route`` on which the arm scores below the incumbent, as
    ``<route> <arm> < <incumbent>``; empty when no floor fell or there is none."""
    mine = route_scores([r for r in arm if r.route != route], how)
    theirs = route_scores([r for r in incumbent if r.route != route], how)
    return [
        f"{name} {mine[name]:.3f} < {theirs[name]:.3f}"
        for name in sorted(mine.keys() & theirs.keys())
        if mine[name] < theirs[name] - _EPSILON
    ]
