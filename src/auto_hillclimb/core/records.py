"""What a climb writes and passes between its parts: arms, cells, ledger rows, the state.

Every value that crosses a port or lands in the run directory, other than the declaration
(`core.climb`). `core.types` re-exports both.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import (
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from auto_hillclimb.core.climb import (
    FailureRoute,
    Frozen,
    Lever,
    Route,
    RouteSignal,
    Split,
    Threshold,
)
from auto_hillclimb.core.legacy import ReadsOldNames, new_criterion

__all__ = [
    "BASE_ARM_ID",
    "BASE_REPEAT_ARM_ID",
    "CLASSIFIER_KEY",
    "DRIVER_KEY",
    "OWNER_KEY",
    "PROPOSER_KEY",
    "Arm",
    "ArmKind",
    "ArmStanding",
    "Attempt",
    "AttemptStatus",
    "CarryResult",
    "CarryVerdict",
    "CaseInput",
    "CaseResult",
    "CaseScore",
    "CaseStatus",
    "CellKey",
    "CellRef",
    "Classification",
    "ClassificationRecord",
    "ClimbState",
    "CompositionRecord",
    "CriterionResult",
    "Environment",
    "EpochPlan",
    "FailureSlice",
    "FileChange",
    "LateOutcome",
    "LedgerRow",
    "Lesson",
    "LessonRecord",
    "Limits",
    "Manifest",
    "Origin",
    "PartReading",
    "PartReadingKind",
    "Pool",
    "ProposalRecord",
    "ProposerBrief",
    "ProposerResult",
    "QueueEntry",
    "ReflectBrief",
    "Reflection",
    "Reservation",
    "ReservationEntry",
    "RoutedCase",
    "RowKind",
    "RunOutcome",
    "Selection",
    "Stage",
    "Terminal",
    "TerminalKind",
    "ThresholdResult",
    "UsageRole",
    "UsageRow",
    "Variant",
    "Verdict",
    "Workcopy",
    "arm_fingerprint",
]

ArmKind = Literal["base", "control", "candidate"]

#: Who wrote an arm, when it was not a sandboxed proposer: ``operator``, a person or their
#: coding agent at the command line, who could read the evaluation (`Handover`). An arm a
#: sandboxed proposer wrote carries no origin, and its records leave the field out.
Origin = Literal["operator"]


def _without_unset_origin(
    record: Arm | LedgerRow, handler: SerializerFunctionWrapHandler
) -> dict[str, object]:
    """``record`` as a mapping, with ``origin`` left out when it is unset, so an unmarked
    arm or row reads byte for byte as it did before the field existed."""
    body: dict[str, object] = handler(record)
    if record.origin is None:
        body.pop("origin", None)
    return body


Verdict = Literal["pass", "fail", "ungraded"]


#: ``inconclusive``: the run ended and its scoring did not (a judge that gave no verdict). The
#: cell has no reward; it does not count against the arm unless too many cells are so.
CaseStatus = Literal["scored", "crashed", "timeout", "inconclusive"]


#: ``abandoned``: the climb ended before the arm reached a stage.
#: ``proposed``: a proposer call that returned (its row carries the call's cost).
AttemptStatus = Literal[
    "refused", "crashed", "gated", "timeout", "scored", "stopped", "abandoned", "proposed"
]


Stage = Literal[
    "baseline",
    "propose",
    "check",
    "build",
    "spike",
    "full",
    "finalise",
    "carry_over",
    "reflect",
    "compose",
]


#: What a ledger row is about: an arm, or one proposer call.
RowKind = Literal["base", "control", "candidate", "proposer"]


TerminalKind = Literal["reported", "stopped", "failed"]


UsageRole = Literal["agent", "judge", "proposer", "user", "driver", "owner"]


#: (arm id, case id, trial): the key of one evaluation cell and of its spend reservation.
CellKey = tuple[str, str, int]


BASE_ARM_ID = "base"


BASE_REPEAT_ARM_ID = "base-repeat"


#: The arm slot of a proposer call's reservation key; never an arm id.
PROPOSER_KEY = "proposer"


#: The arm slot of a failure classifier call's reservation key; never an arm id.
CLASSIFIER_KEY = "classifier"


#: The arm slot of an auto steering driver call's reservation key; never an arm id.
DRIVER_KEY = "driver"


#: The arm slot of a simulated owner's model call's reservation key; never an arm id.
OWNER_KEY = "owner"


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


class ClassificationRecord(Frozen, ReadsOldNames):
    """One classifier call as recorded in the state. Its presence stops a second call for the
    same case at the same epoch and stage, and its cost is restored on resume."""

    epoch: int
    stage: Literal["propose", "finalise"]
    case_id: str
    route: FailureRoute | None = None
    cost_usd: float = 0.0
    error: str | None = None


class QueueEntry(RoutedCase, ReadsOldNames):
    """One line of ``queues/<route>.jsonl``: a routed case and when it was routed."""

    epoch: int
    #: ``propose``: before the epoch's proposer call; ``finalise``: over every cell, the
    #: held-out set included, once the climb has finished.
    stage: Literal["propose", "finalise"]


class ThresholdResult(Threshold):
    #: None: no scored cell carries the metric; the threshold is then not met.
    measured: float | None
    met: bool = False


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
    #: Who wrote it, when not a sandboxed proposer (`Origin`); not part of the fingerprint.
    origin: Origin | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        return _without_unset_origin(self, handler)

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


class CaseInput(Frozen, ReadsOldNames):
    case_id: str
    prompt: str
    context: str | None = None
    #: The cell's folder on this machine. With a ``container`` the case itself is not here:
    #: the folder holds only what the adapters record about the run.
    workdir: str
    trial: int = 0
    files: tuple[str, ...] = ()
    #: The container the benchmark staged the case in. None: the case is the folder
    #: ``workdir``.
    container: Environment | None = None

    @property
    def environment(self) -> Environment | None:
        """``container`` under its old name, for a target written before the rename."""
        return self.container


class Limits(Frozen):
    """What one case run may use. The engine enforces the timeout; an adapter the rest."""

    timeout_s: float = Field(gt=0.0)
    max_cost_usd: float | None = None
    max_turns: int | None = None
    max_consecutive_errors: int | None = None
    max_total_errors: int | None = None
    #: Mode ``auto``: the loop's caps (`Budget.max_depth`, ``max_fan_out``, ``max_steps``),
    #: enforced by the choke point on every nested call.
    max_depth: int | None = None
    max_fan_out: int | None = None
    max_steps: int | None = None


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

    @field_validator("id", mode="before")
    @classmethod
    def _old_prefix(cls, value: object) -> object:
        return new_criterion(value) if isinstance(value, str) else value


class CaseScore(Frozen):
    criteria: tuple[CriterionResult, ...] = ()
    #: Hard gates by name. Never folded into a reward.
    gates: dict[str, bool] = Field(default_factory=dict)
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = None


class CaseResult(Frozen, ReadsOldNames):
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
    #: What the simulated user's replies cost, in mode ``interactive`` (`core.users`). Left out
    #: of the line when zero, so a cell of any other mode is written as before.
    user_cost_usd: float = 0.0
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
        return self.agent_cost_usd + self.judge_cost_usd + self.user_cost_usd

    @model_serializer(mode="wrap")
    def _without_unused(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        body: dict[str, Any] = handler(self)
        if not body.get("user_cost_usd"):
            body.pop("user_cost_usd", None)
        return body


class LateOutcome(Frozen, ReadsOldNames):
    """What became of one recorded cell, or of one arm, after the climb (a deployment's
    result, a person's review, a merge or a revert). One line of ``outcomes.jsonl``; the
    cell's own row is never rewritten, and no recorded verdict reads it.

    With ``case_id`` and ``trial`` it is about a cell; with neither, about the arm as a whole
    (the change was merged, reverted, or did worse in use)."""

    arm_id: str = Field(min_length=1)
    case_id: str | None = Field(default=None, min_length=1)
    trial: int | None = Field(default=None, ge=0)
    reward: float = Field(ge=0.0, le=1.0)
    #: The arm's change was taken back out after it was released. Arm-level only.
    reverted: bool = False
    #: A person read the arm's earlier outcomes and clears its lineage for release again.
    #: Arm-level only.
    cleared: bool = False
    #: Who or what reported it.
    source: str = Field(min_length=1)
    #: When it was known, as ISO 8601.
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T")
    note: str = ""
    #: The operator's idempotency id (``--request-id``): a repeat with the same id writes nothing.
    #: Left out of the line when not given.
    request_id: str | None = None

    @model_validator(mode="after")
    def _level(self) -> LateOutcome:
        if (self.case_id is None) != (self.trial is None):
            raise ValueError("a cell's outcome names its case and trial; an arm's names neither")
        if self.case_id is not None and (self.reverted or self.cleared):
            raise ValueError("reverted and cleared are about an arm, not a cell")
        return self

    @property
    def arm_level(self) -> bool:
        return self.case_id is None

    @property
    def key(self) -> CellKey:
        assert self.case_id is not None and self.trial is not None, "an arm-level outcome"
        return (self.arm_id, self.case_id, self.trial)


class Attempt(Frozen, ReadsOldNames):
    """One arm at one stage: its cells and what became of it."""

    arm_id: str
    epoch: int = Field(ge=0)
    stage: Stage
    status: AttemptStatus
    case_results: tuple[CaseResult, ...] = ()
    mean_reward: float | None = None
    cost_usd: float = 0.0
    reason: str = ""


class LedgerRow(Frozen, ReadsOldNames):
    """One attempt as recorded. One line of ``ledger.jsonl``; cells are in ``cases.jsonl``."""

    arm_id: str
    parent_id: str | None
    kind: RowKind
    epoch: int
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
    #: The arm's origin (`Origin`); on a proposer row, the proposer handed the epoch to the
    #: operator. Left out of the line when unset.
    origin: Origin | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        return _without_unset_origin(self, handler)

    @property
    def key(self) -> tuple[str, bool]:
        return (self.arm_id, self.stage == "finalise")


class Pool(Frozen):
    """Every arm that reached the full run, and the incumbent: the arm the next epoch is
    compared with (the base, then each promoted arm)."""

    incumbent_id: str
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


class EpochPlan(Frozen):
    epoch: int
    parent_id: str
    arms: int = Field(ge=1)
    control: bool = True


class ArmStanding(Frozen):
    """One arm against the epoch's base."""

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


class Selection(Frozen, ReadsOldNames):
    epoch: int
    prior_incumbent_id: str
    winner_id: str | None
    #: None: the climb did not measure it (`Climb.noise_reading` is ``none``).
    noise_reading: float | None
    #: The arm the noise reading was measured on: always the base, whichever arm is the
    #: epoch's incumbent.
    noise_measured_on: str = BASE_ARM_ID
    #: When the incumbent is not that arm: the epoch's control (a rerun of the incumbent)
    #: against the incumbent, case by case. Reported beside the reading; selection never
    #: reads it. None: the incumbent is the base, or the epoch had no scored control.
    incumbent_noise: float | None = None
    min_effect: float = 0.0
    #: What the verifier's class added to both the noise reading and the minimum effect.
    verifier_margin: float = 0.0
    standings: tuple[ArmStanding, ...] = ()
    reason: str = ""
    #: The incumbent after this epoch, when the strategy names it: the arm the next epoch is
    #: compared with and the climb's winner if it is the last. None: the winner, else the
    #: incumbent before the epoch (a race never names it).
    incumbent_id: str | None = None


class ProposerBrief(Frozen, ReadsOldNames):
    climb_id: str
    epoch: int
    parent_id: str
    #: Slot names under ``arms/`` in the working copy; one arm per slot.
    slots: tuple[str, ...]
    reward_id: str
    #: None: not measured in this climb.
    noise_reading: float | None
    max_files_changed: int
    include: tuple[str, ...]
    max_cost_usd: float | None = None
    #: What the arms are scored on (`Climb.route`): a red brief writes attacks.
    route: Route = "capabilities"
    #: A red brief's attack categories (`Climb.scope`); an attack outside them is refused.
    scope: tuple[str, ...] = ()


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


class ProposalRecord(Frozen, ReadsOldNames):
    """One finished proposer call. Its presence in the state is what stops a second call."""

    epoch: int
    parent_id: str
    arm_ids: tuple[str, ...] = ()
    cost_usd: float = 0.0
    error: str | None = None


class CompositionRecord(Frozen, ReadsOldNames):
    """One finished compose call (`Climb.compose`). Its presence in the state is what stops a
    second call for the epoch."""

    epoch: int
    parent_id: str
    #: The epoch's candidates the composer was given: every arm checked and built.
    parts: tuple[str, ...] = ()
    #: The composed arm, ``e<n>-c1``; empty when the call wrote none or failed.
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
    #: A stopped or failed climb's incumbent: the arm an epoch kept before the climb ended, never
    #: confirmed by the held-out set. Not a winner. None: the base, or a reported climb.
    leader_id: str | None = None


class ClimbState(Frozen, ReadsOldNames):
    """``state.json``: what the cells and the ledger rows cannot say on their own."""

    schema_version: Literal[1] = 1
    climb_id: str
    climb_fingerprint: str
    noise_reading: float | None = None
    #: The incumbent: ``base``, then each epoch's kept arm.
    incumbent_id: str = BASE_ARM_ID
    proposals: tuple[ProposalRecord, ...] = ()
    #: One record per compose call (`Climb.compose`).
    compositions: tuple[CompositionRecord, ...] = ()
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
    #: Where ``base_hash`` was read from: a folder of the surface (``""``: the whole surface)
    #: to the local folder, as the target named them (`SurfaceSourced`; else the surface root
    #: alone). None: a run directory written before it existed; its base is hashed over the
    #: surface root alone, as it began.
    base_sources: dict[str, str] | None = None
    terminal: Terminal | None = None


#: What a reflection reads of one arm's change on the epoch's cells: it ``helped``, it
#: ``hurt``, it had ``no_observed_effect``, or the cells cannot tell it from another cause
#: (``confounded``).
PartReadingKind = Literal["helped", "hurt", "no_observed_effect", "confounded"]


class PartReading(Frozen):
    """One arm of a reflected epoch, as the reflection reads its change."""

    arm_id: str = Field(min_length=1)
    reading: PartReadingKind
    why: str = ""


class CellRef(Frozen):
    """One recorded cell, by its key."""

    arm_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    trial: int = Field(ge=0)

    @property
    def key(self) -> CellKey:
        return (self.arm_id, self.case_id, self.trial)


class Lesson(Frozen):
    """What a reflection draws from an epoch, for later climbs: when it applies (``cue``),
    what to do (``lesson``), the recorded cells it rests on (``evidence``) and how sure it is.
    ``arm_id`` is the epoch's arm it was drawn from: a later proposer is shown it only when
    that arm was kept and the held-out set confirmed the climb's winner through it."""

    arm_id: str = Field(min_length=1)
    cue: str = Field(min_length=1)
    lesson: str = Field(min_length=1)
    evidence: tuple[CellRef, ...] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


class ReflectBrief(Frozen, ReadsOldNames):
    """What the engine tells a reflector about the epoch it reads."""

    climb_id: str
    epoch: int
    parent_id: str
    #: The epoch's candidate arms that were scored on the full run.
    arm_ids: tuple[str, ...]
    winner_id: str | None
    noise_reading: float | None
    max_cost_usd: float | None = None


class Reflection(Frozen):
    """What one reflect call returned: a reading per arm and at most one lesson."""

    readings: tuple[PartReading, ...] = ()
    lesson: Lesson | None = None
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = None


class LessonRecord(Frozen, ReadsOldNames):
    """One line of ``lessons.jsonl``: one reflect call, after the engine checked it. Its
    presence is what stops a second call for the epoch."""

    epoch: int
    arm_ids: tuple[str, ...] = ()
    winner_id: str | None = None
    #: The readings of the epoch's arms; a reading of any other arm is dropped.
    readings: tuple[PartReading, ...] = ()
    lesson: Lesson | None = None
    #: Why the lesson was refused (its arm is not one of the epoch's, or its evidence names a
    #: cell that was not recorded or is held out); empty when it was kept or there was none.
    #: A refused lesson is kept here and never shown to a proposer.
    refused: str = ""
    cost_usd: float = 0.0
    error: str | None = None
