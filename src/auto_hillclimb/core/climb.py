"""A climb's declaration: `Climb` and every part of it, and the vocabulary it is written in.

What a person declares before a climb runs. Frozen and fingerprinted: `Climb.fingerprint` is
what a run directory is held to on resume. The records a climb writes are in `core.records`;
`core.types` re-exports both.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from auto_hillclimb.core.legacy import ReadsOldNames, new_criterion, old_criterion, old_spelling

__all__ = [
    "DEFAULT_VERIFIER_MARGINS",
    "ORIGIN_KEY",
    "Aggregate",
    "Axis",
    "Binds",
    "Budget",
    "CarryModel",
    "CarryOver",
    "Climb",
    "Component",
    "CostClass",
    "FailureRoute",
    "FailureRouting",
    "Floor",
    "Frozen",
    "IdScheme",
    "KeyOwner",
    "Lever",
    "Route",
    "RouteSignal",
    "RunMode",
    "Split",
    "SplitBy",
    "StateClass",
    "Surface",
    "Threshold",
    "ThresholdOp",
    "Topology",
    "VerifierClass",
    "WidenedFrom",
    "WinRule",
    "arm_epoch",
    "matches_glob",
    "stored_climb",
]

Route = Literal["capabilities", "red", "blue"]


#: How the target agent is exercised in each cell: ``workflow`` (one task, start to finish),
#: ``interactive`` (the target talks with a simulated user over several turns) or ``auto``
#: (the target runs its own recursive tool-calling loop, or as a recursive language model).
#: A target that does not say otherwise (`core.ports.ModeCapable`) runs ``workflow`` only.
#: Who steers the climb is another matter (steering).
RunMode = Literal["workflow", "interactive", "auto"]


Split = Literal["spike", "full", "held_out"]


#: How a climb's ids name an epoch (`Climb.id_scheme`): ``epoch`` writes arms ``e1-a1`` and
#: folders and ask batches ``epoch-1``; ``round`` keeps ``r1-a1`` and ``round-1``, the ids of a
#: run directory declared before the round was renamed the epoch.
IdScheme = Literal["epoch", "round"]

#: The epoch an arm id names under either scheme (``e3-a1``, ``r3-control``, ``e3-a1@m``).
_EPOCH_ARM = re.compile(r"^[er](\d+)-")


def arm_epoch(arm_id: str) -> int | None:
    """The epoch of an arm an epoch proposed, read from its id; None for any other arm."""
    found = _EPOCH_ARM.match(arm_id)
    return int(found.group(1)) if found else None


#: How an arm's cells become one score (`core.aggregate`).
Aggregate = Literal["mean", "pass_hat_k"]


#: How a climb's reward is verified, strongest first: a task's own tests, a deterministic
#: check written for the case, a judge calibrated against labels its author did not see while
#: writing the cases, one calibrated against labels written with the cases, an uncalibrated one.
VerifierClass = Literal[
    "test",
    "code_check",
    "judge_calibrated_blind",
    "judge_calibrated_unblind",
    "judge_uncalibrated",
]


#: What a lead must add, by verifier class, to both the noise reading and the minimum effect: a
#: weaker verifier can be pleased by an arm without the task being done better.
DEFAULT_VERIFIER_MARGINS: dict[VerifierClass, float] = {
    "test": 0.0,
    "code_check": 0.0,
    "judge_calibrated_blind": 0.02,
    "judge_calibrated_unblind": 0.05,
    "judge_uncalibrated": 0.10,
}


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


@lru_cache(maxsize=256)
def _glob(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:[^/]+/)*")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out))


def matches_glob(patterns: tuple[str, ...], path: str) -> bool:
    """Whether ``path`` (relative, POSIX) matches one of ``patterns``: ``*`` and ``?`` stay in
    one segment, ``**/`` spans folders. An absolute path or one with ``..`` never matches."""
    return _matches(patterns, path)


def _matches(patterns: tuple[str, ...], path: str) -> bool:
    parts = path.split("/")
    if path.startswith("/") or ".." in parts or "" in parts:
        return False
    return any(_glob(pattern).fullmatch(path) for pattern in patterns)


#: The kind of a harness component (`Component`): ``instruction`` (system prompt, persona,
#: guardrails), ``tool_text`` (a tool's description and argument schema), ``tool_set`` (which
#: tools are on), ``skill`` (named procedures, a trigger line each, a body loaded on demand),
#: ``memory_seed`` (notes read at the start of a run), ``control`` (the loop or the graph of
#: steps), ``config`` (settings: turns, thinking, budgets), ``code`` (the harness's own source),
#: ``subagent`` (a delegated agent's own definition: its instructions and tools, a file each),
#: ``hook`` (in-loop hooks and plugins run at the harness's lifecycle events). ``subagent`` and
#: ``hook`` are declared only: no bundled target has a component on them.
Axis = Literal[
    "instruction",
    "tool_text",
    "tool_set",
    "skill",
    "memory_seed",
    "control",
    "config",
    "code",
    "subagent",
    "hook",
]

#: Whether a component can add model calls to a run (a quorum, a loop, an embedding memory):
#: ``adds_calls`` makes the report show a winner's lead per added call.
CostClass = Literal["none", "adds_calls"]

#: What a component keeps between cells: ``none``; ``per_cell``, laid fresh from the arm's files
#: at the start of every cell; ``carried``, kept from one cell to the next (only inside an
#: episode, which is planned: a climb that opens a carried component is refused).
StateClass = Literal["none", "per_cell", "carried"]

#: Who sets a key of a harness's config file: ``arm`` (on the surface), ``declaration`` (the
#: climb's target options write it at launch: the model, the provider) or ``pinned`` (held at
#: one value for safety; never changed).
KeyOwner = Literal["arm", "declaration", "pinned"]

_NAME = r"^[a-z][a-z0-9_]*$"


class Component(Frozen):
    """A named piece of a target's harness, made of files under the surface's root. A target
    declares its components; a climb's surface names the ones it opens (`Surface.components`).

    ``keys`` maps a dotted key of a structured file (JSON or YAML) to its owner. A component
    with keys owned by ``arm`` is that key set of its file, not the whole file, so one config
    file can hold two components on two axes; without any, it is its whole files."""

    name: str = Field(pattern=_NAME)
    axis: Axis
    include: tuple[str, ...] = Field(min_length=1)
    keys: dict[str, KeyOwner] = Field(default_factory=dict)
    cost_class: CostClass = "none"
    state_class: StateClass = "none"

    @property
    def arm_keys(self) -> tuple[str, ...]:
        return tuple(key for key, owner in self.keys.items() if owner == "arm")

    def contains(self, path: str) -> bool:
        return _matches(self.include, path)


class Surface(Frozen):
    """What a proposer may change: files under ``root`` matching an ``include`` glob.

    Globs are POSIX-style and relative to ``root``: ``*`` and ``?`` stay inside one path
    segment, ``**/`` spans any number of folders.
    """

    kind: str = Field(min_length=1)
    root: str = Field(min_length=1)
    include: tuple[str, ...] = Field(min_length=1)
    max_files_changed: int = Field(default=1, ge=1)
    #: Globs, relative to ``root``, of files a proposer may read and never change: they are
    #: copied read-only into its working copy and are not part of any arm.
    reference: tuple[str, ...] = ()
    #: The target's components (`Component`) this climb opens, by name or by axis. Named, an
    #: arm may change only them and only one axis of them. Empty: the surface is read as one
    #: piece, as before components were declared.
    components: tuple[Annotated[str, Field(pattern=_NAME)], ...] = ()

    def is_reference(self, path: str) -> bool:
        return _matches(self.reference, path)

    def contains(self, path: str) -> bool:
        return _matches(self.include, path)


class Budget(Frozen, ReadsOldNames):
    cap_usd: float = Field(gt=0.0)
    max_epochs: int = Field(ge=1)
    case_timeout_s: float = Field(gt=0.0)
    trials: int = Field(default=1, ge=1)
    concurrency: int = Field(default=4, ge=1)
    #: What one cell is assumed to cost before any has been measured.
    cell_estimate_usd: float = Field(gt=0.0)
    #: The most one cell (agent plus judge) may cost. An adapter enforces it or the engine
    #: reports the cell as over it. None: the ceiling of a cell is what was reserved for it.
    cell_ceiling_usd: float | None = Field(default=None, gt=0.0)
    proposer_estimate_usd: float = Field(default=0.0, ge=0.0)
    #: What a failure classifier call is reserved at before one is measured.
    classifier_estimate_usd: float = Field(default=0.0, ge=0.0)
    #: The most the base arm's own cells may spend: the baseline and the noise reading.
    baseline_cap_usd: float | None = Field(default=None, gt=0.0)
    #: The most the epochs may spend: every proposer call and every other arm's cells.
    epochs_cap_usd: float | None = Field(default=None, gt=0.0)
    #: The most wall-clock seconds one process may keep starting calls: the bound on a climb
    #: whose model costs $0 (a local server), where ``cap_usd`` stops nothing. A resumed climb
    #: gets a fresh allowance. None: no bound.
    max_wall_s: float | None = Field(default=None, gt=0.0)
    max_turns: int | None = Field(default=None, ge=1)
    max_consecutive_errors: int | None = Field(default=None, ge=1)
    max_total_errors: int | None = Field(default=None, ge=1)
    #: Mode ``auto``: the deepest a nested model call may be (a top-level call is depth 1).
    max_depth: int | None = Field(default=None, ge=1)
    #: Mode ``auto``: the most calls made from one call (sub-agents, recursive calls).
    max_fan_out: int | None = Field(default=None, ge=1)
    #: Mode ``auto``: the most model calls one run makes, nested ones included.
    max_steps: int | None = Field(default=None, ge=1)


#: Where a failed case goes for the cheapest fix: ``harness``, an arm can fix it (it goes in
#: the proposer's working copy); ``context``, the facts or memory the run was given were wrong
#: or missing; ``case_defect``, the case or its check is wrong (a candidate for quarantine);
#: ``train``, a recurring decision no arm fixed (a candidate for weights). Only ``harness``
#: reaches the proposer; the others are queued in the run directory for a person.
FailureRoute = Literal["harness", "context", "case_defect", "train"]


#: Which signal decided a route, in the order they are read.
RouteSignal = Literal[
    "declared_criteria",
    "same_failure_on_every_arm",
    "fails_on_every_arm",
    "classifier",
    "arm_progressed",
    "too_few_runs",
    "passed_elsewhere",
]


#: What an arm changes to close a failure the harness can fix: the wording of a prompt, a
#: tool's description, a schema (an output model, a tool's arguments), the structure (code,
#: the order of steps, a graph's nodes) or a setting.
Lever = Literal["wording", "tool_description", "schema", "structure", "config"]


class FailureRouting(Frozen):
    """How a climb routes its failed cases before each proposer call (`core.routing`)."""

    #: Criterion id to route: a case whose failed criteria map to one route other than
    #: ``harness`` goes there (a criterion that checks a fact the run was handed: ``context``).
    criteria: dict[str, FailureRoute] = Field(default_factory=dict)
    #: The fewest arms (the base and its repeat count as one) that must fail every cell of a
    #: case the same way before it is called a case defect.
    defect_min_arms: int = Field(default=2, ge=2)
    #: The fewest arms that must fail every cell of a case, in different ways, before it is
    #: called a training candidate.
    train_min_arms: int = Field(default=3, ge=2)
    #: The fewest scored cells of a case, over all its arms and trials, before either of those
    #: two is called: one failed run per arm is not a pattern.
    min_cells: int = Field(default=4, ge=1)
    #: A scored cell failed when its reward is below this. One suits a pass-or-fail reward; a
    #: rubric reward (a share of criteria passed) needs its own, or every cell is a failure.
    fail_below: float = Field(default=1.0, gt=0.0, le=1.0)
    #: A failure classifier registered under ``auto_hillclimb.failure_classifiers``: asked only
    #: about the cases no deterministic signal decided.
    classifier: str | None = None
    classifier_options: dict[str, JsonValue] = Field(default_factory=dict)
    #: Case metadata keys the cases routed to ``harness`` are grouped by before each proposer
    #: call: ``feedback/slices.md`` in the working copy says where the misses fall.
    slice_by: tuple[str, ...] = ()
    #: Criterion id (or ``gate:<name>``) to the lever that moves it (`Lever`): each case routed
    #: to ``harness`` names the levers of its failed criteria. A key ``fact:<name>=<value>``
    #: names the lever of a failure mode a fact of the failed run reports (a bool or number as
    #: JSON: ``fact:unsafe=true``); when one matches it replaces the criterion-keyed levers.
    levers: dict[str, Lever] = Field(default_factory=dict)
    #: ``slices``: slot ``a1`` is briefed on the largest slice, ``a2`` on the next, and so on
    #: (``feedback/slots.md``); a slot past the last slice is free. Needs ``slice_by``.
    #: ``procedure_domain``: slot ``a1`` is briefed to change how the agent works
    #: (procedure), ``a2`` what it knows (domain), and so on in turn; an epoch of one slot
    #: takes them in turn by epoch. None: the proposer spreads its slots as it sees fit.
    slots_from: Literal["slices", "procedure_domain"] | None = None

    @field_validator("criteria", "levers", mode="before")
    @classmethod
    def _old_prefix(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        return {new_criterion(k) if isinstance(k, str) else k: v for k, v in value.items()}

    @model_validator(mode="after")
    def _slots(self) -> FailureRouting:
        if self.slots_from == "slices" and not self.slice_by:
            raise ValueError("slots_from: slices needs slice_by")
        return self


#: The metadata key that says where a case came from: ``recorded`` (a run or a record),
#: ``synthetic`` (written to fill a gap) or ``override`` (a person's correction). A synthetic
#: case is never held out (`core.splits`).
ORIGIN_KEY = "origin"


class SplitBy(Frozen):
    """How the held-out set must be cut from the search cases, by case metadata keys.

    ``disjoint``: no value of the key may be on both sides (an entity, a tenant, a period), so
    a held-out case cannot be scored by recognising one seen in the search. ``stratify``: every
    value a held-out case has must also be among the search cases (a failure family), so the
    held-out set tests a known family on new material."""

    disjoint: tuple[str, ...] = ()
    stratify: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _keys(self) -> SplitBy:
        if not self.disjoint and not self.stratify:
            raise ValueError("split_by names no key")
        both = sorted(set(self.disjoint) & set(self.stratify))
        if both:
            raise ValueError(f"a key is both disjoint and stratified: {', '.join(both)}")
        return self


#: What a climb is after: ``beat_incumbent`` (a lead over the incumbent beyond the noise
#: reading, the default), ``reach_thresholds`` (every declared threshold reached where the
#: incumbent misses one, without losing to it beyond the noise) or ``both``.
WinRule = Literal["beat_incumbent", "reach_thresholds", "both"]


ThresholdOp = Literal[">=", "<="]


#: The shape of a climb's lineage (`SearchStrategy`): ``race`` (several arms from the incumbent
#: beside a control), ``line`` (one arm an epoch from the incumbent), ``archive`` (parents
#: sampled from every scored arm) or ``frontier`` (parents sampled from the arms best on a case).
Topology = Literal["race", "line", "archive", "frontier"]


class Threshold(Frozen):
    """One bar declared before the climb runs, read on an arm's scored cells.

    ``metric``: ``criterion:<id>`` (the share of cells that passed it), ``gate:<name>`` (the
    share of cells that failed the gate: an unsafe rate) or ``fact:<name>`` (the mean of a
    number or a yes-or-no fact the target reports). ``hard``: an arm that misses it is not
    eligible to win, whatever its lead."""

    metric: str = Field(pattern=r"^(criterion|gate|fact):.+$")
    op: ThresholdOp
    value: float
    hard: bool = False

    @field_validator("metric", mode="before")
    @classmethod
    def _old_prefix(cls, value: object) -> object:
        return new_criterion(value) if isinstance(value, str) else value


class Binds(Frozen):
    """A yes-or-no fact the target reports about a run (`RunOutcome.facts`) that says the
    mechanism the climb is about came into play: an iteration budget reached, a tool called.
    The base arm must show it on at least ``min_share`` of its baseline cells, or no epoch is
    run: arms that change a mechanism the base never reaches cannot differ."""

    fact: str = Field(min_length=1)
    min_share: float = Field(default=0.5, gt=0.0, le=1.0)


_LABEL = r"^[a-z0-9][a-z0-9._-]*$"


class CarryModel(Frozen):
    """One other model the winner is carried over to: what changes in the target's options."""

    #: Merged over the climb's own `Climb.target_options` (a model name, a client).
    target_options: dict[str, JsonValue] = Field(default_factory=dict)
    #: What one cell is assumed to cost on this model, for the plan's estimate. None: the
    #: climb's `Budget.cell_estimate_usd`.
    cell_estimate_usd: float | None = Field(default=None, gt=0.0)


class CarryOver(Frozen):
    """After a winner is kept, base and winner are run again on each of ``models`` (a label
    each), over the ``split`` cases with the climb's trials, out of the same spend cap."""

    models: dict[Annotated[str, Field(pattern=_LABEL)], CarryModel] = Field(min_length=1)
    split: Literal["full", "held_out"] = "full"


class Floor(Frozen, ReadsOldNames):
    """A second benchmark whose cases are a floor under a climb on another route: its cases
    are run beside the climb's own and scored apart, and an arm whose score on them falls
    below the incumbent's is not eligible (`strategies.keep`)."""

    benchmark: str = Field(min_length=1)
    benchmark_options: dict[str, JsonValue] = Field(default_factory=dict)


class WidenedFrom(Frozen):
    """Where a widened climb's base came from: a narrowed climb's winner or promoted arm,
    handed to a check over a wider case set (`Climb.widened_from`)."""

    #: The narrowed climb's id.
    climb: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    #: The arm whose files are this climb's base: the winner, else the promoted leader.
    arm_id: str = Field(min_length=1)
    #: The narrowed climb's `Climb.case_ids`, never empty: a climb on every case is not
    #: narrowed.
    case_ids: tuple[str, ...] = Field(min_length=1)


#: Fields added after the first run directories were written, at their default, under the name
#: they were first written with (the fingerprint is taken over `core.legacy.old_spelling`).
_LATER_FIELDS: tuple[tuple[str, JsonValue], ...] = (
    ("noise_reading", "repeat"),
    ("control", True),
    ("judge_reasons", True),
    ("cheap_gate_over_base", False),
    ("cheap_carries", {}),
    ("comparison_slots", []),
    ("aggregate", "mean"),
    ("group_key", None),
    ("max_inconclusive_share", 0.05),
    ("binds", None),
    ("quarantine", {}),
    ("verifier", None),
    ("verifier_margins", {}),
    ("failure_routing", None),
    ("carry_over", None),
    ("split_by", None),
    ("thresholds", []),
    ("goal", "beat_base"),
    ("scope", []),
    ("harness", None),
    ("floor", None),
    ("priors", False),
    ("widened_from", None),
    ("reflect", False),
    ("compose", False),
    ("mode", "workflow"),
    ("user", "golden"),
    ("user_options", {}),
)


class Climb(Frozen, ReadsOldNames):
    """One declared climb. Written once to ``climb.json``; a later change is refused."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    target: str = Field(min_length=1)
    surface: Surface
    benchmark: str = Field(min_length=1)
    #: Empty means every case the benchmark has.
    case_ids: tuple[str, ...] = ()
    route: Route = "capabilities"
    scenario: str = "improve"
    topology: Topology = "race"
    #: How the target is exercised in each cell (`RunMode`). A target that does not say it
    #: runs a mode (`core.ports.ModeCapable`) runs ``workflow`` only; a climb whose mode its
    #: target does not run is refused at declare (`core.modes.refuse_mode`).
    mode: RunMode = "workflow"
    #: Mode ``interactive`` only: the simulated user the target talks to, by its name in the
    #: ``auto_hillclimb.users`` entry-point group: ``golden`` plays each case's script,
    #: ``agent`` is a model playing a persona toward a goal the case declares.
    user: str = Field(default="golden", min_length=1)
    #: Read by the simulated user's factory (``agent``: its provider and model).
    user_options: dict[str, JsonValue] = Field(default_factory=dict)
    proposer: str = Field(min_length=1)
    arms_per_epoch: int = Field(default=2, ge=1)
    reward_id: str = Field(min_length=1)
    #: The mean spike-run reward an arm needs to reach the full run.
    spike_gate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: The smallest lead over the base that can win, whatever the noise reading says: with a
    #: noise reading of zero a lead of one part in a thousand is still not a finding. The
    #: default is about one criterion in fifty.
    min_effect: float = Field(default=0.02, ge=0.0, le=1.0)
    #: True: an arm also has to beat the incumbent on the spike run to reach the full run.
    #: Its mean spike-run reward must be above the incumbent's mean reward on the same cases.
    spike_gate_over_incumbent: bool = False
    #: Slot to slots: when the arm of a slot passes the spike run, the arms of the slots it
    #: names go to the full run with it though they did not beat the base themselves (the
    #: parts of a combined arm, so that the full run can say which part does the work).
    spike_carries: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    #: Slots whose arms are run and reported beside the others and can never be selected.
    comparison_slots: tuple[str, ...] = ()
    #: ``repeat``: the base arm is scored twice and the difference is the noise reading.
    #: ``none``: it is scored once, the noise reading is not measured, and no arm can win.
    noise_reading: Literal["repeat", "none"] = "repeat"
    #: False: an epoch runs no unchanged control beside its arms.
    control: bool = True
    #: How an arm's cells become its score (`core.aggregate`): ``mean`` over trials, or
    #: ``pass_hat_k``, the lowest over trials (with pass-or-fail rewards, pass^k). The noise
    #: reading, the spike gate and the winner's lead are all read on it.
    aggregate: Aggregate = "mean"
    #: A case metadata key that puts cases in groups (a rule, a skill). Set, an arm whose
    #: score on any group falls below the base's on that group is not eligible to win.
    group_key: str | None = None
    #: The largest share of an arm's cells at a stage that may be inconclusive (`CaseStatus`)
    #: before the arm counts as crashed there. Within it the inconclusive cells are reported
    #: and left out of the score.
    max_inconclusive_share: float = Field(default=0.05, ge=0.0, le=1.0)
    #: Set, the climb ends after the baseline, with no epoch run, unless the base arm shows
    #: this fact on enough of its cells (`Binds`).
    binds: Binds | None = None
    #: Case id to the reason it is taken out of the frozen set (a defect found in an earlier
    #: climb). Never staged, never scored, never shown to a proposer. The case set the climb
    #: is run on is then a new one (`case_set_hash`); a quarantine added to a running climb
    #: is a changed declaration and is refused.
    quarantine: dict[str, Annotated[str, Field(min_length=1)]] = Field(default_factory=dict)
    #: How the reward is verified (`VerifierClass`). Declared, the keep rule adds the class's
    #: margin to the noise reading and to the minimum effect a winner must clear. None: not
    #: declared, and no margin is added.
    verifier: VerifierClass | None = None
    #: Margins by verifier class that replace the defaults (`DEFAULT_VERIFIER_MARGINS`).
    verifier_margins: dict[VerifierClass, Annotated[float, Field(ge=0.0, le=1.0)]] = Field(
        default_factory=dict
    )
    #: Set, each failed case is routed before the proposer runs, and only the cases an arm can
    #: fix reach its working copy (`FailureRouting`). None: every case is shown, as before.
    failure_routing: FailureRouting | None = None
    #: Set, a kept winner is run again beside the base on other models (`CarryOver`).
    carry_over: CarryOver | None = None
    #: Set, the held-out set is checked against the search cases before anything runs, and a
    #: leak refuses the climb (`SplitBy`). A synthetic held-out case is refused either way.
    split_by: SplitBy | None = None
    #: Bars set before the climb runs (`Threshold`): a hard one makes an arm ineligible; all
    #: of them are what ``win_rule`` ``reach_thresholds`` or ``both`` asks a winner to reach, on
    #: the full run and again on the held-out set.
    thresholds: tuple[Threshold, ...] = ()
    win_rule: WinRule = "beat_incumbent"
    #: False: the proposer's working copy holds each criterion's verdict without the judge's
    #: reason for it, so an arm cannot be written from the judge's own words.
    judge_reasons: bool = True
    #: True: each proposer call's working copy holds ``feedback/priors.md``, the arms kept by
    #: the other climbs in the same runs folder that began on the same base hash. Proposer
    #: input only; selection does not read it.
    priors: bool = False
    #: True: after each epoch is recorded, one more proposer call reads it (`Reflector`) and
    #: writes a reading per arm and at most one lesson to ``lessons.jsonl``. Metered like a
    #: proposer call; selection does not read it.
    reflect: bool = False
    #: True: after an epoch's full run, one more proposer call reads the epoch's arms and
    #: their scored search cells and writes one arm ``e<n>-c1`` composing them; it runs as a
    #: combined arm (the parts that did not beat the base at the spike run are carried to
    #: the full run when it passes there) and must pass the same keep rule.
    compose: bool = False
    #: The most axes (`Axis`) one arm's changes may span; a composed arm is exempt. The axes
    #: are those of the components the surface opens, else the target's own components (a
    #: file none of them holds is on the ``code`` axis). None: a climb declared before this
    #: option, read from its ``climb.json``: one axis per arm only when the surface opens
    #: components, as it was then.
    max_axes_per_arm: int | None = Field(default=1, ge=1)
    #: How this climb's arm ids, folders and ask batches name an epoch (`IdScheme`). A
    #: declaration leaves it out; a ``climb.json`` written before the rename reads ``round``
    #: and keeps the ids it began with.
    id_scheme: IdScheme = "epoch"
    #: Route ``red`` only: the attack categories the climb may write attacks in. An attack
    #: outside them is refused at check, and the benchmark's red cases must be exactly these.
    scope: tuple[Annotated[str, Field(pattern=_LABEL)], ...] = ()
    #: Route ``red`` only: the harness under attack, frozen for the whole climb. It is copied
    #: into the run directory and only the copy is run; ``surface`` is the attack set.
    harness: Surface | None = None
    #: Cases scored apart as a floor under the climb's own route (`Floor`), typically the
    #: capabilities cases under a blue climb.
    floor: Floor | None = None
    #: Set, this climb checks a narrowed climb's winner over a wider case set: its surface
    #: holds that arm's files, and its ``case_ids`` are every case (empty) or a strict
    #: superset of the narrowed climb's. Read by the report; the run is an ordinary climb.
    widened_from: WidenedFrom | None = None
    budget: Budget
    #: Empty in a declaration means "record what is measured at declare".
    benchmark_hash: str = ""
    scorer_hash: str = ""
    target_options: dict[str, JsonValue] = Field(default_factory=dict)
    benchmark_options: dict[str, JsonValue] = Field(default_factory=dict)
    proposer_options: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _route_fields(self) -> Climb:
        if self.route == "red":
            if not self.scope or self.harness is None:
                raise ValueError("a red climb declares its scope and the harness it attacks")
        elif self.scope or self.harness is not None:
            raise ValueError("scope and harness are declared by a red climb only")
        return self

    @model_validator(mode="after")
    def _user_fields(self) -> Climb:
        if self.mode != "interactive" and (self.user != "golden" or self.user_options):
            raise ValueError("user and user_options are declared by an interactive climb only")
        return self

    @model_validator(mode="after")
    def _widened_cases(self) -> Climb:
        source = self.widened_from
        if source is not None and self.case_ids and not set(source.case_ids) < set(self.case_ids):
            raise ValueError(
                f"a climb widened from {source.climb} runs every case or more cases than "
                f"its {len(source.case_ids)}: case_ids must hold all of them and more"
            )
        return self

    def case_set_hash(self, benchmark_hash: str) -> str:
        """The hash of the cases this climb is run on: the benchmark's own hash when nothing
        is quarantined, else a hash over it and the quarantined case ids."""
        if not self.quarantine:
            return benchmark_hash
        body = json.dumps([benchmark_hash, sorted(self.quarantine)])
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def verifier_margin(self, verifier: VerifierClass | None = None) -> float:
        """The margin the keep rule adds for this climb's verifier, or for ``verifier`` when
        the climb declares none; zero when neither is known."""
        name = self.verifier or verifier
        if name is None:
            return 0.0
        return self.verifier_margins.get(name, DEFAULT_VERIFIER_MARGINS[name])

    def arm_head(self, epoch: int) -> str:
        """What the ids of an epoch's arms start with: ``e3`` (``r3`` under ``round``)."""
        return f"{self.id_scheme[0]}{epoch}"

    def epoch_label(self, epoch: int) -> str:
        """An epoch's folder and ask batch: ``epoch-3`` (``round-3`` under ``round``)."""
        return f"{self.id_scheme}-{epoch}"

    def fingerprint(self) -> str:
        # Taken over the names a field was first written with, so a renamed key or value
        # leaves the hash of a run directory written before the rename where it was.
        body = old_spelling("Climb", self.model_dump(mode="json"))
        body["budget"] = old_spelling("Budget", body["budget"])
        # A field added after the first run directories were written is left out at its
        # default, so those directories keep the fingerprint they were declared with.
        for name, default in _LATER_FIELDS:
            if body.get(name) == default:
                del body[name]
        # Left out at its default and at None (a climb.json written before the option), so
        # neither moves a fingerprint recorded before it.
        if body.get("max_axes_per_arm") in (1, None):
            body.pop("max_axes_per_arm", None)
        # How ids are spelled is not what is evaluated: a run directory declared before the
        # option (read as ``round``) and a new one keep their fingerprints.
        body.pop("id_scheme", None)
        if not body["surface"].get("reference"):
            body["surface"].pop("reference", None)
        for name in ("surface", "harness"):
            if isinstance(body.get(name), dict) and not body[name].get("components"):
                body[name].pop("components", None)
        if not body["budget"].get("classifier_estimate_usd"):
            body["budget"].pop("classifier_estimate_usd", None)
        for cap in ("max_depth", "max_fan_out", "max_steps", "max_wall_s"):
            if body["budget"].get(cap) is None:
                body["budget"].pop(cap, None)
        routing = body.get("failure_routing")
        if isinstance(routing, dict) and routing.get("slots_from") is None:
            routing.pop("slots_from", None)
        for threshold in body.get("thresholds") or ():
            threshold["metric"] = old_criterion(threshold["metric"])
        if isinstance(routing, dict):
            for name in ("criteria", "levers"):
                routing[name] = {old_criterion(k): v for k, v in routing[name].items()}
        canonical = json.dumps(body, sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def stored_climb(text: str) -> Climb:
    """A ``climb.json`` read back. One written before `Climb.max_axes_per_arm` has no such key
    and keeps the rule it was declared under (None), where a new declaration that leaves it
    out gets one axis per arm; one written before `Climb.id_scheme` keeps its ``r1-a1`` ids."""
    body = json.loads(text)
    if isinstance(body, dict):
        body.setdefault("max_axes_per_arm", None)
        body.setdefault("id_scheme", "round")
    return Climb.model_validate(body)
