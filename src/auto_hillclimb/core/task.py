"""One benchmark case. Adapted from deepgym envs/environment.py (``Task``)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_hillclimb.core.types import Route, Split

__all__ = ["Case"]


class Case(BaseModel):
    """One case of a benchmark: what the target is asked, on which route, in which split.

    ``split`` is where the case first runs: a ``cheap`` case is also part of the full stage.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    prompt: str
    context: str | None = None
    route: Route = "capabilities"
    split: Split = "full"
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
