"""A deterministic failure classifier: it routes the cases it is told to, and has no opinion
on the rest. No model is called; with ``cost_usd`` it reports that play-money cost per call, as
a model-backed classifier would."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import TypeAdapter

from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import CaseResult, Classification, Climb, FailureRoute

__all__ = ["FakeClassifier", "create"]


class FakeClassifier:
    def __init__(
        self, routes: Mapping[str, FailureRoute], *, cost_usd: float | None = None
    ) -> None:
        self._routes = dict(routes)
        self._cost_usd = cost_usd
        #: Every case it was asked about, in order.
        self.asked: list[str] = []

    async def classify(
        self, case_id: str, cells: Sequence[CaseResult]
    ) -> FailureRoute | Classification | None:
        self.asked.append(case_id)
        route = self._routes.get(case_id)
        if self._cost_usd is None:
            return route
        return Classification(route=route, cost_usd=self._cost_usd)


_ROUTES = TypeAdapter(dict[str, FailureRoute])


def create(climb: Climb, meter: Meter) -> FakeClassifier:
    """``failure_routing: {classifier: fake, classifier_options: {routes: {case: route},
    cost_usd: 0.01}}``."""
    options = climb.failure_routing.classifier_options if climb.failure_routing else {}
    refuse_unknown(options, ("routes", "cost_usd"), "classifier_options", "fake")
    return FakeClassifier(
        _ROUTES.validate_python(options.get("routes", {})),
        cost_usd=number_option(options.get("cost_usd"), "classifier_options.cost_usd"),
    )
