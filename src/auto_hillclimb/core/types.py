"""The declared types: every value that crosses a port or lands in the run directory."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

__all__ = [
    "BASE_ARM_ID",
    "BASE_REPEAT_ARM_ID",
    "CLASSIFIER_KEY",
    "DEFAULT_VERIFIER_MARGINS",
    "PROPOSER_KEY",
    "PROVENANCE_KEY",
    "Arm",
    "ArmKind",
    "ArmStanding",
    "Attempt",
    "AttemptStatus",
    "Binds",
    "Budget",
    "CarryModel",
    "CarryOver",
    "CarryResult",
    "CarryVerdict",
    "CaseInput",
    "CaseResult",
    "CaseScore",
    "CaseStatus",
    "CellKey",
    "Classification",
    "ClassificationRecord",
    "Climb",
    "ClimbState",
    "CriterionResult",
    "Environment",
    "FailureRoute",
    "FailureRouting",
    "FailureSlice",
    "FileChange",
    "Goal",
    "LateOutcome",
    "LedgerRow",
    "Lever",
    "Limits",
    "Manifest",
    "Pool",
    "ProposalRecord",
    "ProposerBrief",
    "ProposerResult",
    "QueueEntry",
    "Reservation",
    "ReservationEntry",
    "RoundPlan",
    "Route",
    "RouteSignal",
    "RoutedCase",
    "RowKind",
    "RunOutcome",
    "Selection",
    "Split",
    "SplitBy",
    "Stage",
    "Surface",
    "Terminal",
    "TerminalKind",
    "Threshold",
    "ThresholdOp",
    "ThresholdResult",
    "UsageRow",
    "Variant",
    "Verdict",
    "VerifierClass",
    "Workcopy",
    "arm_fingerprint",
]

Route = Literal["capabilities", "red", "blue"]
Split = Literal["cheap", "full", "held_out"]
ArmKind = Literal["base", "control", "candidate"]
Verdict = Literal["pass", "fail", "ungraded"]
#: ``inconclusive``: the run ended and its scoring did not (a judge that gave no verdict). The
#: cell has no reward; it does not count against the arm unless too many cells are so.
CaseStatus = Literal["scored", "crashed", "timeout", "inconclusive"]
#: ``abandoned``: the climb ended before the arm reached a stage.
#: ``proposed``: a proposer call that returned (its row carries the call's cost).
AttemptStatus = Literal[
    "refused", "crashed", "gated", "timeout", "scored", "stopped", "abandoned", "proposed"
]
Stage = Literal["baseline", "propose", "check", "build", "cheap", "full", "finalise", "carry_over"]
#: What a ledger row is about: an arm, or one proposer call.
RowKind = Literal["base", "control", "candidate", "proposer"]
TerminalKind = Literal["reported", "stopped", "failed"]
UsageRole = Literal["agent", "judge", "proposer"]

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

#: (arm id, case id, trial): the key of one evaluation cell and of its spend reservation.
CellKey = tuple[str, str, int]

BASE_ARM_ID = "base"
BASE_REPEAT_ARM_ID = "base-repeat"
#: The arm slot of a proposer call's reservation key; never an arm id.
PROPOSER_KEY = "proposer"
#: The arm slot of a failure classifier call's reservation key; never an arm id.
CLASSIFIER_KEY = "classifier"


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

    def is_reference(self, path: str) -> bool:
        parts = path.split("/")
        if path.startswith("/") or ".." in parts or "" in parts:
            return False
        return any(_glob(pattern).fullmatch(path) for pattern in self.reference)

    def contains(self, path: str) -> bool:
        parts = path.split("/")
        if path.startswith("/") or ".." in parts or "" in parts:
            return False
        return any(_glob(pattern).fullmatch(path) for pattern in self.include)


class Budget(Frozen):
    cap_usd: float = Field(gt=0.0)
    max_rounds: int = Field(ge=1)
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
    #: The most the rounds may spend: every proposer call and every other arm's cells.
    rounds_cap_usd: float | None = Field(default=None, gt=0.0)
    max_turns: int | None = Field(default=None, ge=1)
    max_consecutive_errors: int | None = Field(default=None, ge=1)
    max_total_errors: int | None = Field(default=None, ge=1)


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
    #: ``slices``: slot ``a1`` is briefed on the largest slice of the misses, ``a2`` on the
    #: next, and so on (``feedback/slots.md``); a slot past the last slice is free. Needs
    #: ``slice_by``. None: the proposer spreads its slots as it sees fit.
    slots_from: Literal["slices"] | None = None

    @model_validator(mode="after")
    def _slots(self) -> FailureRouting:
        if self.slots_from is not None and not self.slice_by:
            raise ValueError("slots_from: slices needs slice_by")
        return self


class RoutedCase(Frozen):
    """One failed case and where it was routed."""

    case_id: str
    route: FailureRoute
    signal: RouteSignal
    reason: str
    #: The arms that ran the case, the base's repeat and the controls folded into the arm
    #: they repeat.
    arms: tuple[str, ...]
    failed_cells: int
    cells: int
    #: The levers declared for its failed criteria (`FailureRouting.levers`), when it is
    #: routed to ``harness``.
    levers: tuple[Lever, ...] = ()


class FailureSlice(Frozen):
    """The failed cases routed to ``harness`` that share one value of a case key."""

    key: str
    value: str
    failed: tuple[str, ...]
    #: How many scored cases have this value, failed or not.
    cases: int
    #: Its failed cases as a share of every failed case routed to ``harness``.
    share: float
    levers: tuple[Lever, ...] = ()


class Classification(Frozen):
    """What a failure classifier said of one case, with what saying it cost. A classifier that
    calls a model returns this, so the call is charged to the climb's cap like any other."""

    #: None: no opinion (the case stays with ``harness``).
    route: FailureRoute | None = None
    usage: tuple[UsageRow, ...] = ()
    #: None when the classifier reports tokens only; the meter prices ``usage`` then.
    cost_usd: float | None = None


class ClassificationRecord(Frozen):
    """One classifier call as recorded in the state. Its presence stops a second call for the
    same case at the same round and stage, and its cost is restored on resume."""

    round: int
    stage: Literal["propose", "finalise"]
    case_id: str
    route: FailureRoute | None = None
    cost_usd: float = 0.0
    error: str | None = None


class QueueEntry(RoutedCase):
    """One line of ``queues/<route>.jsonl``: a routed case and when it was routed."""

    round: int
    #: ``propose``: before the round's proposer call; ``finalise``: over every cell, the
    #: held-out set included, once the climb has finished.
    stage: Literal["propose", "finalise"]


#: The metadata key that says where a case came from: ``recorded`` (a run or a record),
#: ``synthetic`` (written to fill a gap) or ``override`` (a person's correction). A synthetic
#: case is never held out (`core.splits`).
PROVENANCE_KEY = "provenance"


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


#: What a climb is after: ``beat_base`` (a lead over the base beyond the noise reading, the
#: default), ``reach_thresholds`` (every declared threshold reached where the base misses one,
#: without losing to the base beyond the noise) or ``both``.
Goal = Literal["beat_base", "reach_thresholds", "both"]
ThresholdOp = Literal[">=", "<="]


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


class ThresholdResult(Threshold):
    #: None: no scored cell carries the metric; the threshold is then not met.
    measured: float | None
    met: bool = False


class Binds(Frozen):
    """A yes-or-no fact the target reports about a run (`RunOutcome.facts`) that says the
    mechanism the climb is about came into play: an iteration budget reached, a tool called.
    The base arm must show it on at least ``min_share`` of its baseline cells, or no round is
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


#: ``carries``: the winner's lead on that model clears the bar it cleared at home (the noise
#: reading and the minimum effect, each raised by the verifier margin); ``model_specific``: it
#: does not; ``not_measured``: base or winner was not scored on every cell there.
CarryVerdict = Literal["carries", "model_specific", "not_measured"]


class CarryResult(Frozen):
    model: str
    verdict: CarryVerdict
    base_reward: float | None
    winner_reward: float | None
    lead: float | None
    reason: str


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
)


class Climb(Frozen):
    """One declared climb. Written once to ``climb.json``; a later change is refused."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    target: str = Field(min_length=1)
    surface: Surface
    benchmark: str = Field(min_length=1)
    #: Empty means every case the benchmark has.
    case_ids: tuple[str, ...] = ()
    route: Route = "capabilities"
    scenario: str = "improve"
    topology: Literal["race"] = "race"
    proposer: str = Field(min_length=1)
    arms_per_round: int = Field(default=2, ge=1)
    reward_id: str = Field(min_length=1)
    #: The mean cheap-stage reward an arm needs to reach the full stage.
    cheap_gate: float = Field(default=0.0, ge=0.0, le=1.0)
    #: The smallest lead over the base that can win, whatever the noise reading says: with a
    #: noise reading of zero a lead of one part in a thousand is still not a finding. The
    #: default is about one criterion in fifty.
    min_effect: float = Field(default=0.02, ge=0.0, le=1.0)
    #: True: an arm also has to beat the base on the cheap stage to reach the full stage. Its
    #: mean cheap-stage reward must be above the base's mean reward on the same cases.
    cheap_gate_over_base: bool = False
    #: Slot to slots: when the arm of a slot passes the cheap stage, the arms of the slots it
    #: names go to the full stage with it though they did not beat the base themselves (the
    #: parts of a combined arm, so that the full stage can say which part does the work).
    cheap_carries: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    #: Slots whose arms are run and reported beside the others and can never be selected.
    comparison_slots: tuple[str, ...] = ()
    #: ``repeat``: the base arm is scored twice and the difference is the noise reading.
    #: ``none``: it is scored once, the noise reading is not measured, and no arm can win.
    noise_reading: Literal["repeat", "none"] = "repeat"
    #: False: a round runs no unchanged control beside its arms.
    control: bool = True
    #: How an arm's cells become its score (`core.aggregate`): ``mean`` over trials, or
    #: ``pass_hat_k``, the lowest over trials (with pass-or-fail rewards, pass^k). The noise
    #: reading, the cheap gate and the winner's lead are all read on it.
    aggregate: Literal["mean", "pass_hat_k"] = "mean"
    #: A case metadata key that puts cases in groups (a rule, a skill). Set, an arm whose
    #: score on any group falls below the base's on that group is not eligible to win.
    group_key: str | None = None
    #: The largest share of an arm's cells at a stage that may be inconclusive (`CaseStatus`)
    #: before the arm counts as crashed there. Within it the inconclusive cells are reported
    #: and left out of the score.
    max_inconclusive_share: float = Field(default=0.05, ge=0.0, le=1.0)
    #: Set, the climb ends after the baseline, with no round run, unless the base arm shows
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
    #: of them are what ``goal`` ``reach_thresholds`` or ``both`` asks a winner to reach, on
    #: the full stage and again on the held-out set.
    thresholds: tuple[Threshold, ...] = ()
    goal: Goal = "beat_base"
    #: False: the proposer's working copy holds each criterion's verdict without the judge's
    #: reason for it, so an arm cannot be written from the judge's own words.
    judge_reasons: bool = True
    budget: Budget
    #: Empty in a declaration means "record what is measured at declare".
    benchmark_hash: str = ""
    scorer_hash: str = ""
    target_options: dict[str, JsonValue] = Field(default_factory=dict)
    benchmark_options: dict[str, JsonValue] = Field(default_factory=dict)
    proposer_options: dict[str, JsonValue] = Field(default_factory=dict)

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

    def fingerprint(self) -> str:
        body = self.model_dump(mode="json")
        # A field added after the first run directories were written is left out at its
        # default, so those directories keep the fingerprint they were declared with.
        for name, default in _LATER_FIELDS:
            if body.get(name) == default:
                del body[name]
        if not body["surface"].get("reference"):
            body["surface"].pop("reference", None)
        if not body["budget"].get("classifier_estimate_usd"):
            body["budget"].pop("classifier_estimate_usd", None)
        routing = body.get("failure_routing")
        if isinstance(routing, dict) and routing.get("slots_from") is None:
            routing.pop("slots_from", None)
        canonical = json.dumps(body, sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class UsageRow(Frozen):
    """The tokens of one model call, for a target or judge that reports no cost."""

    model: str
    role: UsageRole = "agent"
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)


class Manifest(Frozen):
    """What a proposer says about one arm."""

    changes: str
    provenance: str


class FileChange(Frozen):
    """One file of an arm after the change; ``content`` None means the file is removed."""

    path: str
    content: str | None


def arm_fingerprint(parent_fingerprint: str | None, files: Sequence[FileChange]) -> str:
    body = json.dumps(
        [parent_fingerprint, [[f.path, f.content] for f in sorted(files, key=lambda f: f.path)]]
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class Arm(Frozen):
    """One candidate: a change against its parent, computed by the engine, not the proposer."""

    id: str = Field(min_length=1)
    parent_id: str | None = None
    kind: ArmKind
    diff: str = ""
    files: tuple[FileChange, ...] = ()
    manifest: Manifest | None = None
    symlinks: tuple[str, ...] = ()
    binary: tuple[str, ...] = ()
    fingerprint: str

    @property
    def changed_paths(self) -> tuple[str, ...]:
        return tuple(f.path for f in self.files)


class Variant(Frozen):
    """A runnable build of one arm. ``root`` mirrors the layout of ``Surface.root``."""

    arm_id: str
    root: str
    handle: dict[str, str] = Field(default_factory=dict)


class Environment(Frozen):
    """Where a staged case is to be run when that is not a folder on this machine: a container
    the benchmark has started. The benchmark owns it (it starts it in ``stage``, runs its
    tests in it in ``score`` and removes it in ``release``); the target runs its agent in it."""

    kind: Literal["docker"] = "docker"
    #: The name of the running container.
    container: str = Field(min_length=1)
    #: The task's working directory inside the container.
    workdir: str = Field(min_length=1)
    #: How long the benchmark gives an agent on this case. None: the cell's own timeout.
    agent_timeout_s: float | None = Field(default=None, gt=0.0)


class CaseInput(Frozen):
    case_id: str
    prompt: str
    context: str | None = None
    #: The cell's folder on this machine. With an ``environment`` the case itself is not
    #: here: the folder holds only what the adapters record about the run.
    workdir: str
    trial: int = 0
    files: tuple[str, ...] = ()
    #: None: the case is the folder ``workdir``.
    environment: Environment | None = None


class Limits(Frozen):
    """What one case run may use. The engine enforces the timeout; an adapter the rest."""

    timeout_s: float = Field(gt=0.0)
    max_cost_usd: float | None = None
    max_turns: int | None = None
    max_consecutive_errors: int | None = None
    max_total_errors: int | None = None


class RunOutcome(Frozen):
    output: str = ""
    artifacts: tuple[str, ...] = ()
    usage: tuple[UsageRow, ...] = ()
    #: None when the target reports tokens only; the meter prices ``usage`` then.
    cost_usd: float | None = None
    trace_path: str | None = None
    #: What the target observed about the run, by name: counts and yes-or-no facts read from
    #: the run itself, never from a model's account of it. Shown as columns of the report.
    facts: dict[str, JsonValue] = Field(default_factory=dict)
    #: The cell's working folder. Filled by the engine after the run, never by the target.
    workdir: str | None = None


class CriterionResult(Frozen):
    id: str
    verdict: Verdict
    reason: str = ""


class CaseScore(Frozen):
    criteria: tuple[CriterionResult, ...] = ()
    #: Hard gates by name. Never folded into a reward.
    gates: dict[str, bool] = Field(default_factory=dict)
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = None


class CaseResult(Frozen):
    """One (arm, case, trial) cell. One line of ``cases.jsonl``."""

    arm_id: str
    case_id: str
    trial: int = Field(ge=0)
    route: Route
    split: Split
    status: CaseStatus
    criteria: tuple[CriterionResult, ...] = ()
    reward: float | None = None
    gates: dict[str, bool] = Field(default_factory=dict)
    agent_cost_usd: float = 0.0
    judge_cost_usd: float = 0.0
    #: True when the run ended without a measured cost and its reservation was charged.
    cost_estimated: bool = False
    #: True when the cell cost more than its ceiling (`Budget.cell_ceiling_usd`, else what
    #: was reserved for it). The true cost is what is recorded and settled either way.
    over_ceiling: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    wall_time_s: float = 0.0
    trace_path: str | None = None
    error: str | None = None
    #: `RunOutcome.facts` of the run, as the target reported them.
    facts: dict[str, JsonValue] = Field(default_factory=dict)

    @property
    def key(self) -> CellKey:
        return (self.arm_id, self.case_id, self.trial)

    @property
    def cost_usd(self) -> float:
        return self.agent_cost_usd + self.judge_cost_usd


class LateOutcome(Frozen):
    """What became of one recorded cell, or of one arm, after the climb (a deployment's
    result, a person's review, a merge or a revert). One line of ``outcomes.jsonl``; the
    cell's own row is never rewritten, and no recorded verdict reads it.

    With ``case_id`` and ``trial`` it is about a cell; with neither, about the arm as a whole
    (the change was merged, reverted, or did worse in use)."""

    arm_id: str = Field(min_length=1)
    case_id: str | None = Field(default=None, min_length=1)
    trial: int | None = Field(default=None, ge=0)
    reward: float = Field(ge=0.0, le=1.0)
    #: The arm's change was taken back out after it was promoted. Arm-level only.
    reverted: bool = False
    #: A person read the arm's earlier outcomes and clears its lineage for promotion again.
    #: Arm-level only.
    clears: bool = False
    #: Who or what reported it.
    source: str = Field(min_length=1)
    #: When it was known, as ISO 8601.
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T")
    note: str = ""

    @model_validator(mode="after")
    def _level(self) -> LateOutcome:
        if (self.case_id is None) != (self.trial is None):
            raise ValueError("a cell's outcome names its case and trial; an arm's names neither")
        if self.case_id is not None and (self.reverted or self.clears):
            raise ValueError("reverted and clears are about an arm, not a cell")
        return self

    @property
    def arm_level(self) -> bool:
        return self.case_id is None

    @property
    def key(self) -> CellKey:
        assert self.case_id is not None and self.trial is not None, "an arm-level outcome"
        return (self.arm_id, self.case_id, self.trial)


class Attempt(Frozen):
    """One arm at one stage: its cells and what became of it."""

    arm_id: str
    round: int = Field(ge=0)
    stage: Stage
    status: AttemptStatus
    case_results: tuple[CaseResult, ...] = ()
    mean_reward: float | None = None
    cost_usd: float = 0.0
    reason: str = ""


class LedgerRow(Frozen):
    """One attempt as recorded. One line of ``ledger.jsonl``; cells are in ``cases.jsonl``."""

    arm_id: str
    parent_id: str | None
    kind: RowKind
    round: int
    stage: Stage
    status: AttemptStatus
    reason: str = ""
    changes: str = ""
    provenance: str = ""
    fingerprint: str
    changed_paths: tuple[str, ...] = ()
    #: What the target's own check of the built arm found (`Variant.handle["checks"]`).
    checks: str = ""
    cells: int = 0
    mean_reward: float | None = None
    criteria_passed: int = 0
    criteria_total: int = 0
    cost_usd: float = 0.0
    wall_time_s: float = 0.0
    selected: bool = False

    @property
    def key(self) -> tuple[str, bool]:
        return (self.arm_id, self.stage == "finalise")


class Pool(Frozen):
    """Every arm that reached the full stage, and the arm the next round starts from."""

    base_id: str
    arms: tuple[Arm, ...] = ()
    attempts: tuple[Attempt, ...] = ()

    def arm(self, arm_id: str) -> Arm:
        for arm in self.arms:
            if arm.id == arm_id:
                return arm
        raise KeyError(arm_id)

    def attempt(self, arm_id: str) -> Attempt:
        for attempt in self.attempts:
            if attempt.arm_id == arm_id:
                return attempt
        raise KeyError(arm_id)


class RoundPlan(Frozen):
    round: int
    parent_id: str
    arms: int = Field(ge=1)
    control: bool = True


class ArmStanding(Frozen):
    """One arm against the round's base."""

    arm_id: str
    kind: ArmKind
    eligible: bool
    mean_reward: float | None = None
    lead: float | None = None
    reward_low: float | None = None
    reward_high: float | None = None
    criteria_passed: int = 0
    criteria_total: int = 0
    pass_rate_low: float = 0.0
    pass_rate_high: float = 0.0
    #: Exact McNemar p over criteria paired with the base's.
    mcnemar_p: float | None = None
    note: str = ""
    #: The climb's thresholds as this arm's cells read them.
    thresholds: tuple[ThresholdResult, ...] = ()


class Selection(Frozen):
    round: int
    base_id: str
    winner_id: str | None
    #: None: the climb did not measure it (`Climb.noise_reading` is ``none``).
    noise_floor: float | None
    #: The arm the noise reading was measured on: always the base, whichever arm is the
    #: round's incumbent.
    noise_measured_on: str = BASE_ARM_ID
    #: When the incumbent is not that arm: the round's control (a rerun of the incumbent)
    #: against the incumbent, case by case. Reported beside the reading; selection never
    #: reads it. None: the incumbent is the base, or the round had no scored control.
    incumbent_noise: float | None = None
    min_effect: float = 0.0
    #: What the verifier's class added to both the noise reading and the minimum effect.
    verifier_margin: float = 0.0
    standings: tuple[ArmStanding, ...] = ()
    reason: str = ""


class ProposerBrief(Frozen):
    climb_id: str
    round: int
    parent_id: str
    #: Slot names under ``arms/`` in the working copy; one arm per slot.
    slots: tuple[str, ...]
    reward_id: str
    #: None: not measured in this climb.
    noise_floor: float | None
    max_files_changed: int
    include: tuple[str, ...]
    max_cost_usd: float | None = None


class ProposerResult(Frozen):
    slots: tuple[str, ...] = ()
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = None
    session_path: str | None = None


class Workcopy(Frozen):
    """The proposer's temporary folder: ``arms/<slot>/tree`` per slot and ``ledger/``."""

    root: str
    slots: tuple[str, ...]


class Reservation(Frozen):
    key: CellKey
    amount: float


class ReservationEntry(Frozen):
    """One line of ``reservations.jsonl``: a call that started (``open``), that ended and was
    settled (``close``), or that was found open when a later run resumed the climb (``lost``):
    the process died while it was in flight, and it is charged what was reserved for it."""

    event: Literal["open", "close", "lost"]
    key: CellKey
    amount: float


class ProposalRecord(Frozen):
    """One finished proposer call. Its presence in the state is what stops a second call."""

    round: int
    parent_id: str
    arm_ids: tuple[str, ...] = ()
    cost_usd: float = 0.0
    error: str | None = None


class Terminal(Frozen):
    kind: TerminalKind
    reason: str = ""
    #: The arm the climb found, confirmed by the held-out set when it has one. Only a
    #: ``reported`` climb names one (a run directory written before ``leader_id`` existed may
    #: hold a stopped or failed climb's incumbent here).
    winner_id: str | None = None
    #: A stopped or failed climb's incumbent: the arm a round kept before the climb ended, never
    #: confirmed by the held-out set. Not a winner. None: the base, or a reported climb.
    leader_id: str | None = None


class ClimbState(Frozen):
    """``state.json``: what the cells and the ledger rows cannot say on their own."""

    schema_version: Literal[1] = 1
    climb_id: str
    climb_fingerprint: str
    noise_floor: float | None = None
    base_id: str = BASE_ARM_ID
    proposals: tuple[ProposalRecord, ...] = ()
    selections: tuple[Selection, ...] = ()
    #: Mean held-out reward by arm id, written once at finalise.
    held_out: dict[str, float | None] = Field(default_factory=dict)
    #: Arms the owner refused after reading their diffs, with the reason given.
    owner_refusals: dict[str, str] = Field(default_factory=dict)
    #: Case id to group (`Climb.group_key`), written at declare: what the report groups by.
    groups: dict[str, str] = Field(default_factory=dict)
    #: One result per carry-over model, written once the stage has run (`Climb.carry_over`).
    carry_over: tuple[CarryResult, ...] = ()
    #: Every failure classifier call, with its cost (`FailureRouting.classifier`).
    classifications: tuple[ClassificationRecord, ...] = ()
    #: The hash of the base's surface files at the start (`engine.checks.surface_hash`), and
    #: the base arm's fingerprint. A resume whose surface no longer hashes to it is refused.
    #: None: a run directory written before it existed; its base keeps the constant
    #: fingerprint and is not checked.
    base_hash: str | None = None
    terminal: Terminal | None = None
