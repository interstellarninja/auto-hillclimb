"""A scripted owner: answers an interactive climb from a YAML script, at no cost and with no
model. ``--owner scripted:<script.yaml>``.

    name: careful-owner                      # recorded as by: simulated:<name>
    persona: "Reads every diff; refuses what does not cite."
    goal: {terminal: reported, winner: any}  # the one end state it works toward
    rules:                                   # the first rule matching an ask is its answer
      - {kind: review_arms, subject: "e*-a2", answer: refuse, reason: "too broad"}
      - {kind: review_arms, answer: approve}
    try:                                     # I-1: one epoch with this arm, no proposer
      files: {prompt.txt: "..."}
      changes: "..."
      provenance: "..."
    arms:                                    # I-2: its own arm, given at its n-th turn
      - {turn: 1, files: {prompt.txt: "..."}, changes: "...", provenance: "..."}
    messages:                                # said at its n-th turn, or while cells run
      - {turn: 1, text: "note keep it short"}
      - {before_cell: "e1-a1", text: "pause", policy: interrupt}
      - {after_cells: 12, text: "cap_usd 5"}
    redirect: {turn: 2, id: child-climb}     # I-4: end the climb, then write the child

A turn is one pause or the end, counted from 1. It sees only what the view holds; its goal
is read by nothing but the final check.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import Field

from auto_hillclimb.core.decisions import (
    MessagePolicy,
    OwnerInstruction,
    OwnerTurn,
    OwnerView,
    SimulatedAnswer,
    SimulatedArm,
    SimulatedMessage,
)
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import CellKey, Climb, Frozen

__all__ = ["OwnerScript", "ScriptedOwner", "create"]


class ScriptedMessage(Frozen):
    text: str
    policy: MessagePolicy = "enqueue"
    #: Said at this turn.
    turn: int | None = Field(default=None, ge=1)
    #: Said before the first cell of this arm starts.
    before_cell: str | None = None
    #: Said before the next call once this many cells are recorded.
    after_cells: int | None = Field(default=None, ge=0)


class ScriptedArm(SimulatedArm):
    turn: int = Field(default=1, ge=1)


class ScriptedRedirect(Frozen):
    turn: int = Field(ge=1)
    id: str


class OwnerScript(OwnerInstruction):
    try_: SimulatedArm | None = Field(default=None, alias="try")
    arms: tuple[ScriptedArm, ...] = ()
    messages: tuple[ScriptedMessage, ...] = ()
    redirect: ScriptedRedirect | None = None
    #: Stop at this turn though the climb has not ended.
    stop_at: int | None = Field(default=None, ge=1)


class ScriptedOwner:
    def __init__(self, script: OwnerScript) -> None:
        self._script = script
        self._turns = 0
        self._said: set[int] = set()
        self._redirected = False

    @property
    def instruction(self) -> OwnerInstruction:
        return OwnerInstruction(
            name=self._script.name,
            persona=self._script.persona,
            goal=self._script.goal,
            rules=self._script.rules,
        )

    @property
    def estimate_usd(self) -> float | None:
        return None

    def _answer(self, view: OwnerView) -> list[SimulatedAnswer]:
        answers: list[SimulatedAnswer] = []
        for ask in view.asks:
            for index, rule in enumerate(self._script.rules):
                if rule.kind == ask.kind and fnmatch.fnmatchcase(ask.subject, rule.subject):
                    answers.append(
                        SimulatedAnswer(
                            ask_id=ask.id, answer=rule.answer, reason=rule.reason, rule=index
                        )
                    )
                    break
        return answers

    async def turn(self, view: OwnerView) -> OwnerTurn:
        if view.phase == "start":
            return OwnerTurn(try_arm=self._script.try_)
        self._turns += 1
        n = self._turns
        messages = []
        for index, message in enumerate(self._script.messages):
            if message.turn == n and index not in self._said:
                self._said.add(index)
                messages.append(SimulatedMessage(text=message.text, policy=message.policy))
        redirect: str | None = None
        plan = self._script.redirect
        if plan is not None and (n == plan.turn or (self._redirected and view.phase == "ended")):
            redirect = plan.id
            self._redirected = True
        arms = [
            SimulatedArm(files=a.files, changes=a.changes, provenance=a.provenance)
            for a in self._script.arms
            if a.turn == n
        ]
        stop = view.phase == "ended" or (
            self._script.stop_at is not None and n >= self._script.stop_at
        )
        return OwnerTurn(
            answers=tuple(self._answer(view)),
            messages=tuple(messages),
            arms=tuple(arms),
            redirect=redirect,
            stop=stop,
        )

    def watch(self, key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]:
        said: list[SimulatedMessage] = []
        for index, message in enumerate(self._script.messages):
            if index in self._said:
                continue
            due = (message.before_cell is not None and key[0] == message.before_cell) or (
                message.after_cells is not None and cells_done >= message.after_cells
            )
            if due:
                self._said.add(index)
                said.append(SimulatedMessage(text=message.text, policy=message.policy))
        return said


def load_script(path: Path) -> OwnerScript:
    raw = yaml.safe_load(path.read_text("utf-8"))
    return OwnerScript.model_validate(raw)


def create(climb: Climb, meter: Meter, argument: str) -> ScriptedOwner:
    """``--owner scripted:<script.yaml>``."""
    del climb, meter
    return ScriptedOwner(load_script(Path(argument)))
