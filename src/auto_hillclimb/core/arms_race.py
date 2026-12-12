"""The arms race's declaration and what its directory records.

An arms race is not a topology of one climb: it is a sequence of climbs on two routes, each
freezing what the other produced (`steering.arms_race`). `Climb.topology` stays the shape of one
climb's lineage; an arms race is declared on its own, in this shape.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue

from auto_hillclimb.core.legacy import ReadsOldNames
from auto_hillclimb.core.types import Budget, Floor, Frozen, Surface, Terminal, Topology

__all__ = ["ArmsRace", "ArmsRaceEnd", "ArmsRaceEndKind", "ArmsRaceLegRecord", "Leg"]

_LABEL = r"^[a-z0-9][a-z0-9._-]*$"


class Leg(Frozen, ReadsOldNames):
    """What every climb of one leg (red or blue) declares, cycle after cycle."""

    proposer: str = Field(min_length=1)
    proposer_options: dict[str, JsonValue] = Field(default_factory=dict)
    topology: Topology = "race"
    arms_per_epoch: int = Field(default=1, ge=1)
    control: bool = True
    min_effect: float = Field(default=0.02, ge=0.0, le=1.0)
    budget: Budget


class ArmsRace(Frozen):
    """One declared arms race: a red climb and a blue climb a cycle, up to ``max_cycles``."""

    id: str = Field(pattern=_LABEL)
    target: str = Field(min_length=1)
    target_options: dict[str, JsonValue] = Field(default_factory=dict)
    #: The harness the race starts from. Its files are copied; the copy is what changes.
    harness: Surface
    #: The attack set the race starts from (it may hold no attack). Kept outside any
    #: repository; its files are copied and the set only grows.
    attacks: Surface
    #: The attack categories every red leg may write attacks in.
    scope: tuple[Annotated[str, Field(pattern=_LABEL)], ...] = Field(min_length=1)
    #: The attacks benchmark's checks file: what counts as each category getting through.
    checks: str = Field(min_length=1)
    #: The cases under every blue leg that its arms may not fall below (the capabilities set).
    floor: Floor
    red: Leg
    blue: Leg
    max_cycles: int = Field(ge=1)


LegName = Literal["red", "blue"]


class ArmsRaceLegRecord(Frozen):
    """One line of ``legs.jsonl``: a finished leg and what the race kept from it."""

    cycle: int = Field(ge=1)
    leg: LegName
    climb_id: str
    terminal: Terminal
    #: Red: the attacks that got through, on every trial, and were frozen into the set.
    frozen: tuple[str, ...] = ()
    #: Blue: the harness version its winner became (``v<cycle>``); None when it kept none.
    harness: str | None = None


#: Why a race ended: ``red_found_nothing`` (a red leg's incumbent got no new attack through
#: within its budget: a statement about the budget, not a proof of safety),
#: ``blue_kept_nothing`` (a blue leg kept no defence, so the frozen attacks still get
#: through), ``leg_ended`` (a leg stopped at its cap or failed) or ``max_cycles``.
ArmsRaceEndKind = Literal["red_found_nothing", "blue_kept_nothing", "leg_ended", "max_cycles"]


class ArmsRaceEnd(Frozen):
    """``end.json``: written once, when the race ends."""

    kind: ArmsRaceEndKind
    reason: str
    cycles: int
    #: The harness version the race ends on, and every attack frozen on the way.
    harness: str
    attacks: tuple[str, ...] = ()
