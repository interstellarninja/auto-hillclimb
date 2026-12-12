"""A scripted driver: answers an auto steering goal from a YAML script, at no cost and with no
model. ``--driver scripted:<script.yaml>``.

    name: steady-driver
    steps:                                   # the n-th answer is the n-th step
      - {kind: climb, template: prompt, overrides: {max_epochs: 1}}
      - {kind: climb, template: prompt, source_climb: my-goal-c1}   # a ratchet step
      - {kind: hold, hold: release, subject: my-goal-c2}
      - {kind: stop, reason: "the goal is met"}

Past its last step it stops. It sees the view and does not read it: a step it gives that
auto steering refuses is recorded as refused, and the next step is the script's next.
``cost_usd`` on a step is play money a test charges through the spend gate.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from auto_hillclimb.core.auto import AutoGoal, DriverStep, DriverTurn, DriverView
from auto_hillclimb.core.ports import Meter

__all__ = ["DriverScript", "ScriptedDriver", "ScriptedStep", "create", "load_script"]


class ScriptedStep(DriverStep):
    cost_usd: float = Field(default=0.0, ge=0.0)


class DriverScript(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    steps: tuple[ScriptedStep, ...] = ()


class ScriptedDriver:
    def __init__(self, script: DriverScript) -> None:
        self._script = script

    async def step(self, view: DriverView) -> DriverTurn:
        if view.step > len(self._script.steps):
            return DriverTurn(
                step=DriverStep(kind="stop", reason="the script has no more steps"), cost_usd=0.0
            )
        given = self._script.steps[view.step - 1]
        return DriverTurn(
            step=DriverStep.model_validate(given.model_dump(exclude={"cost_usd"})),
            cost_usd=given.cost_usd,
        )


def load_script(path: Path) -> DriverScript:
    return DriverScript.model_validate(yaml.safe_load(path.read_text("utf-8")))


def create(goal: AutoGoal, meter: Meter, argument: str) -> ScriptedDriver:
    """``--driver scripted:<script.yaml>``."""
    del goal, meter
    return ScriptedDriver(load_script(Path(argument)))
