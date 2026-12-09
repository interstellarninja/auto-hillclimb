"""A deterministic failure classifier: it routes the cases it is told to, and has no opinion
on the rest. No model is called."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import TypeAdapter

from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import CaseResult, Climb, FailureRoute

__all__ = ["FakeClassifier", "create"]


class FakeClassifier:
    def __init__(self, routes: Mapping[str, FailureRoute]) -> None:
        self._routes = dict(routes)

    async def classify(self, case_id: str, cells: Sequence[CaseResult]) -> FailureRoute | None:
        return self._routes.get(case_id)


_ROUTES = TypeAdapter(dict[str, FailureRoute])


def create(climb: Climb, meter: Meter) -> FakeClassifier:
    """``failure_routing: {classifier: fake, classifier_options: {routes: {case: route}}}``."""
    options = climb.failure_routing.classifier_options if climb.failure_routing else {}
    return FakeClassifier(_ROUTES.validate_python(options.get("routes", {})))
