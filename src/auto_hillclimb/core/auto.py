"""Auto steering's declared types: a goal, what a driver may answer, what it is shown, and the
record of each answer.

    goal      what a person delegates: a text, a budget, the climb templates the driver may
              start from, and the most answers it may give (`AutoGoal`)
    driver    the agent in the seat a declaration would fill: at each step it starts a climb
              from a template, asks a person at a named hold, or stops (`DriverStep`)
    step      one driver answer, recorded once in ``drive.jsonl`` with the steering's verdict on
              it (`DriveEntry`); a recorded step is never asked for again
    hold      a decision only a person makes: the issue to climb, anything public, and the
              release of a winner (`HoldName`); each is a ``person_only`` ask

Nothing here knows how a climb is run. What the driver may change in a template is a closed
list (`OVERRIDES`); every other field of the declaration, the evaluation first, is the
template's. Every text a person is shown is made by a fixed template from recorded facts.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Any, Literal

from pydantic import Field, JsonValue, field_validator

from auto_hillclimb.core.decisions import Answer
from auto_hillclimb.core.legacy import ReadsOldNames, upgrade_overrides
from auto_hillclimb.core.types import Frozen, TerminalKind, Topology, UsageRow

__all__ = [
    "HOLD_SUBJECT",
    "OVERRIDES",
    "AutoGoal",
    "ClimbStatus",
    "ClimbSummary",
    "DriveEntry",
    "DriverStep",
    "DriverTurn",
    "DriverView",
    "GoalEnd",
    "GoalEndKind",
    "HoldAnswer",
    "HoldName",
    "HoldSummary",
    "StepKind",
    "StepStatus",
    "StepSummary",
    "TemplateSummary",
    "climb_id_for",
    "hold_hash",
    "hold_summary",
]

#: ``climb``: start a climb from a template; ``hold``: ask a person at a named hold;
#: ``stop``: the driver has nothing more to do.
StepKind = Literal["climb", "hold", "stop"]
#: ``issue_pick``: which issue a climb is for; ``public``: anything public (a push, a pull
#: request, a post); ``release``: a climb's confirmed winner may be released.
HoldName = Literal["issue_pick", "public", "release"]
#: The steering's verdict on a step: ``started`` (a climb was declared from it), ``asked`` (a
#: hold's ask was written), ``refused`` (with the reason), ``done`` (the driver stopped), or
#: ``failed`` (the driver call raised; its cost is charged).
StepStatus = Literal["started", "asked", "refused", "done", "failed"]
#: How a goal ends: ``done`` (the driver stopped), ``budget`` (the next driver call cannot be
#: covered), ``steps`` (the most answers the goal allows were given), ``failed`` (a driver call
#: raised).
GoalEndKind = Literal["done", "budget", "steps", "failed"]
#: A climb an auto goal started, as its summary shows it: ``running`` or its terminal.
ClimbStatus = Literal["running"] | TerminalKind
#: A hold's ask as its summary shows it: ``waiting`` or the answer recorded.
HoldAnswer = Literal["waiting"] | Answer

#: The fields of a template a driver may set for one climb. Everything else is the template's.
OVERRIDES = frozenset({"topology", "arms_per_epoch", "max_epochs", "proposer_options"})

#: What a hold's subject may be: an id, an issue reference, a climb id. Never free text.
HOLD_SUBJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._#/:-]{0,79}$")


class AutoGoal(Frozen, ReadsOldNames):
    """``goal.yaml``. Written to ``goal.json`` once; a changed goal is refused on resume."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    #: What the person wants, in their words; shown to the driver.
    goal: str = Field(min_length=1)
    #: The most the climbs' declared caps and the driver's own calls may add up to.
    cap_usd: float = Field(gt=0.0)
    #: The most driver answers the goal takes, refused ones included.
    max_steps: int = Field(default=20, ge=1)
    #: What one driver call is reserved at before one is measured.
    driver_estimate_usd: float = Field(default=0.0, ge=0.0)
    #: Template name to a climb declaration, read against the goal file's folder.
    templates: dict[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")], str] = Field(
        min_length=1
    )


class DriverStep(Frozen, ReadsOldNames):
    """One answer of the driver. Its fields are what it asked for; the steering judges them."""

    kind: StepKind
    #: ``climb``: the template's name.
    template: str = ""
    #: ``climb``: template fields to set for this climb; any key outside `OVERRIDES` is
    #: refused, with nothing run, but ``case_ids`` in a widen step (with ``source_climb``):
    #: every case (empty) or a strict superset of the source climb's, on its winner's files
    #: (else its promoted leader's).
    overrides: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("overrides", mode="before")
    @classmethod
    def _old_override_keys(cls, value: Any) -> Any:
        return upgrade_overrides(value)

    #: ``climb``: an earlier climb of this goal, from the same template, whose incumbent's
    #: files are this climb's base (a ratchet step; a widen step's base is its winner, else
    #: its promoted leader). None: the template's own surface.
    source_climb: str | None = None
    #: ``hold``: which one.
    hold: str = ""
    #: ``hold``: what it is about: an issue reference, or for ``release`` a climb id.
    subject: str = ""
    #: ``stop``: why, in the driver's words; recorded, never shown to a person as a summary.
    reason: str = ""


class DriverTurn(Frozen):
    step: DriverStep
    #: What the call cost; None: price ``usage``.
    cost_usd: float | None = Field(default=None, ge=0.0)
    usage: tuple[UsageRow, ...] = ()


class TemplateSummary(Frozen):
    climb_id: str
    target: str
    benchmark: str
    topology: Topology
    arms_per_epoch: int
    max_epochs: int
    cap_usd: float


class ClimbSummary(Frozen, ReadsOldNames):
    """A climb of the goal as the driver sees it: its search stages, never a held-out score
    or case, never a terminal's text."""

    id: str
    template: str
    source_climb: str | None = None
    #: The cases the climb runs, as declared; empty: every case. A climb narrowed by them can
    #: be widened (a step with ``source_climb`` and the ``case_ids`` override).
    case_ids: tuple[str, ...] = ()
    status: ClimbStatus
    winner_id: str | None = None
    leader_id: str | None = None
    epochs: int = 0
    #: The lead over the base, on the full run, of the last arm an epoch kept.
    kept_lead: float | None = None
    spent_usd: float = 0.0
    cap_usd: float


class HoldSummary(Frozen, ReadsOldNames):
    step: int
    hold: HoldName
    subject: str
    ask_id: str
    answer: HoldAnswer


class StepSummary(Frozen):
    step: int
    kind: StepKind
    status: StepStatus
    reason: str = ""
    climb_id: str | None = None


class DriverView(Frozen, ReadsOldNames):
    """What the driver is shown before each answer, and nothing more."""

    goal_id: str
    goal: str
    #: The step this answer will be.
    step: int
    max_steps: int
    cap_usd: float
    #: The declared caps of the climbs started so far.
    committed_usd: float
    driver_spent_usd: float
    left_usd: float
    templates: dict[str, TemplateSummary]
    steps: tuple[StepSummary, ...] = ()
    climbs: tuple[ClimbSummary, ...] = ()
    holds: tuple[HoldSummary, ...] = ()


class DriveEntry(Frozen, ReadsOldNames):
    """One line of ``drive.jsonl``: a driver answer and the steering's verdict on it."""

    step: int = Field(ge=1)
    at: str
    action: DriverStep
    status: StepStatus
    #: Why it was refused, or the driver call's error; from a fixed template.
    reason: str = ""
    #: ``started``: the climb declared from it, an ordinary run directory under the runs root.
    climb_id: str | None = None
    #: ``asked``: the ask written, and the run directory it is in (None: the goal's folder).
    ask_id: str | None = None
    ask_run: str | None = None
    cost_usd: float = Field(default=0.0, ge=0.0)


class GoalEnd(Frozen, ReadsOldNames):
    """``end.json``: how the goal ended. Written once."""

    kind: GoalEndKind
    reason: str
    at: str
    steps: int
    climbs: tuple[str, ...] = ()


def climb_id_for(goal_id: str, number: int) -> str:
    """The id of the goal's ``number``-th climb: fixed by the order climbs were started."""
    return f"{goal_id}-c{number}"


def hold_hash(goal_id: str, step: int, hold: str, subject: str) -> str:
    # "gate" is the name a hold was first written with: an ask asked before the rename keeps
    # the hash it is bound to.
    body = json.dumps(["gate", goal_id, step, hold, subject], sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


_HOLD_TEXT = {
    "issue_pick": "climbing on issue {subject}",
    "public": "a public action on {subject} (a push, a pull request or a post)",
}


def hold_summary(goal_id: str, step: int, hold: HoldName, subject: str) -> str:
    """What a person is shown for an ``issue_pick`` or ``public`` hold."""
    what = _HOLD_TEXT[hold].format(subject=subject)
    return (
        f"goal {goal_id}, step {step}: the driver asks a person to approve {what}; the loop "
        "never acts on it itself, and the goal waits until a person answers"
    )
