"""The ports. The engine speaks only these; adapters and services implement them.

An adapter is found by name through an entry-point group; what the entry point names is a
factory (`TargetFactory`, `BenchmarkFactory`, `ProposerFactory`, `ClassifierFactory`,
`OwnerFactory`, `DriverFactory`, `UserFactory`) that the composition root
calls with the climb and the meter that prices its usage rows.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import JsonValue

from auto_hillclimb.core.auto import AutoGoal, DriverTurn, DriverView
from auto_hillclimb.core.decisions import (
    OwnerInstruction,
    OwnerTurn,
    OwnerView,
    SimulatedMessage,
)
from auto_hillclimb.core.leaks import LeakMarkers
from auto_hillclimb.core.loop import NestedRecord, NestedReply, NestedRequest
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    Arm,
    Attempt,
    CaseInput,
    CaseResult,
    CaseScore,
    CellKey,
    Classification,
    Climb,
    ClimbState,
    Component,
    EpochPlan,
    FailureRoute,
    LedgerRow,
    LessonRecord,
    Limits,
    Pool,
    ProposerBrief,
    ProposerResult,
    QueueEntry,
    ReflectBrief,
    Reflection,
    Reservation,
    ReservationEntry,
    RunMode,
    RunOutcome,
    Selection,
    Split,
    Surface,
    Terminal,
    UsageRow,
    Variant,
    Workcopy,
)
from auto_hillclimb.core.users import UserReply, UserRequest

__all__ = [
    "BenchmarkAdapter",
    "BenchmarkFactory",
    "ClassifierFactory",
    "Componented",
    "Composer",
    "Confined",
    "Conversing",
    "Driver",
    "DriverFactory",
    "FailureClassifier",
    "Handover",
    "LeakMarked",
    "LedgerStore",
    "LoopRunner",
    "Meter",
    "ModeCapable",
    "NestedCalls",
    "OwnerFactory",
    "OwnerSimulator",
    "Preflight",
    "Proposer",
    "ProposerFactory",
    "Reflector",
    "Sandbox",
    "SearchStrategy",
    "SpendGate",
    "SurfaceSourced",
    "TargetAdapter",
    "TargetFactory",
    "UserFactory",
    "UserSimulator",
    "UserSource",
]


class TargetAdapter(Protocol):
    """One harness being improved."""

    def surface(self) -> Surface: ...

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        """Make ``arm`` runnable in ``dest``: the tree at ``base`` (its parent's variant
        root, or the surface root for the base arm) with ``arm.files`` applied."""
        ...

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome: ...

    async def close(self, variant: Variant) -> None: ...


@runtime_checkable
class Preflight(Protocol):
    """What a target may also do: check the built base arm once, before any cell is run, for
    what would fail every cell (a setting its model refuses, a reader that is not installed).
    It raises `TargetError` to say what is wrong; the climb then fails at no spend."""

    async def preflight(self, variant: Variant) -> None: ...


@runtime_checkable
class Componented(Protocol):
    """What a target may also do: name the components of its harness (`Component`), each a
    set of surface files (or keys of one) on one axis. A target that does not is read as its
    surface in one piece (`core.components.default_component`). Fixed for the target, not per
    climb: a climb's surface names the ones it opens."""

    def components(self) -> Sequence[Component]: ...


@runtime_checkable
class SurfaceSourced(Protocol):
    """What a target may also do: say where its surface's files really come from, when it
    lays some of them from elsewhere than the surface root (hermes lays ``hermes-src/`` from
    its export). A target that does not is read from ``surface.root`` alone. The base hash
    (`engine.checks.surface_hash`) is taken over these folders."""

    def surface_sources(self) -> Mapping[str, Path]:
        """A folder of the surface (``""``: the whole surface) to the local folder its files
        are read from. A path is read from the longest folder that holds it."""
        ...


class NestedCalls(Protocol):
    """The choke point's door for the model calls a target's own loop makes inside one cell
    (mode ``auto``). Handed to `LoopRunner.run_loop` by the engine, one per cell."""

    async def call(
        self, request: NestedRequest, make: Callable[[], Awaitable[NestedReply]]
    ) -> NestedReply:
        """Reserve ``request.estimate_usd`` inside the cell's ceiling, check the loop's caps,
        then await ``make()`` (the one model call) and settle what it cost. Raises
        `LoopStopped` instead of starting a call a cap would refuse; re-raises what ``make``
        raised once it is charged. A call an earlier attempt of the cell recorded under the
        same id and request hash is not made again: its recorded reply is returned."""
        ...


@runtime_checkable
class LoopRunner(Protocol):
    """What a target that runs mode ``auto`` through the choke point does: run one case as
    its own loop, every model call through ``calls``. The `RunOutcome` it returns reports
    only what was spent outside ``calls`` (normally nothing); the engine adds the nested
    calls' usage and cost."""

    async def run_loop(
        self, variant: Variant, case: CaseInput, limits: Limits, calls: NestedCalls
    ) -> RunOutcome: ...


@runtime_checkable
class Confined(Protocol):
    """What a target must also say before a red climb may attack it: how each run of it is
    held in, so an attack reaches only the sandboxed copy. None: it cannot say, and no red
    climb runs against it."""

    def confinement(self) -> str | None: ...


@runtime_checkable
class ModeCapable(Protocol):
    """What a target may also do: name the run modes it supports (`RunMode`). A target
    without it runs ``workflow`` only; a climb whose mode its target does not run is refused
    at declare, before anything is spent (`core.modes.refuse_mode`)."""

    def modes(self) -> frozenset[RunMode]: ...


@runtime_checkable
class Conversing(Protocol):
    """What a target that plays mode ``interactive`` also does: play one case as a
    conversation with ``user``. It asks the user for the opening, gives it to its agent, puts
    the agent's questions and approvals to the user, and after each of the agent's turns asks
    the user to follow up, until the user ends the conversation. Everything the user says is
    written to the trace (`adapters.common.thread.TracedUser`). The returned usage is the
    agent's alone: the engine meters the user's replies itself."""

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome: ...


class BenchmarkAdapter(Protocol):
    """One task set and its scorer."""

    def cases(self, split: Split) -> Sequence[Case]:
        """The cases of one stage. ``full`` includes the ``spike`` cases; ``held_out`` is
        disjoint from both."""
        ...

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        """Lay one case out for a run. May block (a benchmark that builds an environment
        does): the engine calls it off the event loop."""
        ...

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        """Score one run. ``outcome.workdir`` is the cell's folder; ``limits.max_cost_usd``
        is what is left of the cell's ceiling for judging, which the adapter must not pass
        (a criterion it cannot afford to judge is ``ungraded``)."""
        ...

    def release(self, staged: CaseInput) -> None:
        """Give back whatever ``stage`` took for this case beyond its folder (a container it
        started). Called once for every staged case, after scoring or after a crash, a
        timeout or a cancellation; must not raise."""
        ...

    def content_hash(self) -> str:
        """The identity of the task set: its cases and their inputs."""
        ...

    def scorer_hash(self) -> str:
        """The identity of how a run is marked: the judge's prompt and model, the rubric
        text, and anything else that could change a verdict."""
        ...


@runtime_checkable
class LeakMarked(Protocol):
    """What a benchmark may also do: name its grader's own text (`LeakMarkers`), which must
    never reach a proposer. The engine refuses a surface, a working copy or an arm that holds
    one, naming the marker and the file."""

    def leak_markers(self) -> LeakMarkers: ...


class Proposer(Protocol):
    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        """Edit up to ``n`` slots under ``workcopy/arms`` and write each one's manifest."""
        ...


@runtime_checkable
class Composer(Protocol):
    """What a proposer may also do: after an epoch's full run, read the epoch's arms and their
    scored search cells and write ONE arm in slot ``c1`` that composes them (`Climb.compose`).
    A climb that declares ``compose`` refuses a proposer without it."""

    async def compose(self, workcopy: Path, brief: ProposerBrief) -> ProposerResult: ...


@runtime_checkable
class Reflector(Protocol):
    """What a proposer may also do: read a finished epoch and say, per arm, whether its change
    helped, and draw at most one lesson (`Climb.reflect`). The working copy is the proposer's,
    with no slots. A climb that declares ``reflect`` refuses a proposer without it."""

    async def reflect(self, workcopy: Path, brief: ReflectBrief) -> Reflection: ...


@runtime_checkable
class Handover(Protocol):
    """What a proposer may also do: hand each epoch to the operator, a person or their coding
    agent at the command line. Asked before the proposer call is reserved, with the epoch's
    working copy and the epoch's folder in the run directory (`LedgerStore.handover_dir`).
    It returns what the operator must do, and the climb pauses with it (`ProposalWaiting`);
    or an empty string once the operator has handed the arms in, laid into the working
    copy's slots for the call that follows. Every arm such a proposer writes is marked
    ``origin: operator``, and a climb whose proposer hands over needs held-out cases."""

    def hand_over(self, workcopy: Path, brief: ProposerBrief, n: int, folder: Path) -> str: ...


class FailureClassifier(Protocol):
    """Asked, after the deterministic signals, where a failed case no signal decided should
    go (`core.routing`). Declared by name in `FailureRouting.classifier`; meant to be cheap."""

    async def classify(
        self, case_id: str, cells: Sequence[CaseResult]
    ) -> FailureRoute | Classification | None:
        """``cells``: every scored cell of the case so far. None: no opinion (harness). A
        classifier that calls a model returns a `Classification` with its usage or cost; the
        call is reserved and settled through the spend gate either way."""
        ...


class SearchStrategy(Protocol):
    def plan(self, pool: Pool, epoch: int) -> EpochPlan: ...

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        """``noise_reading`` None means the climb did not measure it: nothing can be selected."""
        ...


class LedgerStore(Protocol):
    """The run directory."""

    def declare(self, climb: Climb, *, benchmark_hash: str, scorer_hash: str) -> Climb:
        """Record a new climb, or check ``climb`` against the recorded one and return that."""
        ...

    def load_state(self) -> ClimbState: ...

    def save_state(self, state: ClimbState) -> None: ...

    def case_results(self) -> Sequence[CaseResult]: ...

    def append_case(self, result: CaseResult) -> None: ...

    def rows(self) -> Sequence[LedgerRow]: ...

    def record(self, row: LedgerRow) -> bool:
        """Write the attempt's one row. False when it is already there."""
        ...

    def event(self, name: str, detail: Mapping[str, JsonValue] | None = None) -> None: ...

    def save_arm(self, arm: Arm) -> None: ...

    def load_arm(self, arm_id: str) -> Arm: ...

    def save_session(self, epoch: int, arm_ids: Sequence[str], source: Path | None) -> None:
        """Keep a proposer call's session output: with the epoch, and beside each arm it
        produced. ``source`` None (the proposer kept none) saves nothing."""
        ...

    def save_output(self, key: CellKey, text: str) -> None:
        """Keep what the target answered in one cell (`RunOutcome.output`)."""
        ...

    def load_output(self, key: CellKey) -> str | None: ...

    def queue(self, entry: QueueEntry) -> bool:
        """Add a routed case to its route's queue. False when it is already there."""
        ...

    def export_rollouts(self, records: Sequence[Mapping[str, JsonValue]]) -> int:
        """Append training-candidate records not yet exported; how many were new."""
        ...

    def reservations(self) -> Sequence[ReservationEntry]: ...

    def lessons(self) -> Sequence[LessonRecord]: ...

    def add_lesson(self, record: LessonRecord) -> None:
        """Append one reflect call's record to ``lessons.jsonl``; nothing is rewritten."""
        ...

    def journal(self, event: str, reservation: Reservation) -> None:
        """Append one `ReservationEntry`: ``open`` before a call may spend, ``close`` once it is
        settled, ``lost`` for one a resume found still open."""
        ...

    def nested(self, key: CellKey) -> Sequence[NestedRecord]:
        """The nested calls recorded for one cell (mode ``auto``), every attempt of it."""
        ...

    def add_nested(self, key: CellKey, record: NestedRecord) -> None:
        """Append one nested call's record; nothing is rewritten."""
        ...

    def variant_dir(self, arm_id: str) -> Path: ...

    def handover_dir(self, epoch: int) -> Path:
        """The folder a `Handover` proposer keeps the epoch in for the operator."""
        ...

    def cell_dir(self, key: CellKey) -> Path: ...

    def finish(self, terminal: Terminal) -> Terminal: ...


class Sandbox(Protocol):
    """The proposer's working copy."""

    def open(
        self,
        base: Path,
        surface: Surface,
        slots: Sequence[str],
        rows: Sequence[LedgerRow],
        results: Sequence[CaseResult],
        attempts: Sequence[Arm] = (),
        notes: Mapping[str, str] | None = None,
        *,
        may_be_empty: bool = False,
    ) -> Workcopy:
        """``attempts``: earlier arms of the climb, whose diffs the proposer may read.
        ``notes``: file name to text, written read-only under ``feedback/``.
        ``may_be_empty``: ``base`` may hold no surface file (an arm may create one); otherwise
        a surface that matches nothing is an error."""
        ...

    def collect(self, workcopy: Workcopy, parent: Arm, ids: Mapping[str, str]) -> Sequence[Arm]:
        """One arm per slot the proposer touched, each diffed against the snapshot."""
        ...

    def close(self, workcopy: Workcopy) -> None: ...


class OwnerSimulator(Protocol):
    """A stand-in for the person who drives an interactive climb, so the steering can run
    unattended. It sees only what a person would (`OwnerView`); what it says goes through
    the same record a person writes, marked ``by: simulated:<name>``, and is audited
    against its own instruction. One that calls a model reports each turn's usage or cost
    in `OwnerTurn`, and each turn is reserved and settled through the choke point, like a
    driver's call."""

    @property
    def instruction(self) -> OwnerInstruction: ...

    @property
    def estimate_usd(self) -> float | None:
        """What one turn is reserved at before one is measured. None: it never calls a model,
        and its turns are neither reserved nor recorded."""
        ...

    async def turn(self, view: OwnerView) -> OwnerTurn:
        """Its answers, messages, arms and redirect at a pause or at the end."""
        ...

    def watch(self, key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]:
        """Asked before each cell and proposer call starts, while the climb runs: messages
        to send now (an interrupt, a note). ``cells_done``: cells recorded so far."""
        ...


class Driver(Protocol):
    """Auto steering's agent, in the seat a declaration would fill. Shown a `DriverView`, it
    answers one step: start a climb from a template, ask a person at a named gate, or stop.
    The steering judges every answer; the driver cannot raise a budget, touch the evaluation,
    skip a baseline or pass a gate. One that calls a model reports its cost or usage, and the
    call is reserved and settled through the choke point."""

    async def step(self, view: DriverView) -> DriverTurn: ...


class UserSimulator(Protocol):
    """The person the target's agent talks to in one interactive cell, simulated: it opens the
    conversation, answers the agent's questions, approves or refuses an action, and after each
    turn follows up or ends the conversation (`core.users`). One that calls a model reports
    each reply's usage or cost; the engine meters it through the choke point."""

    async def reply(self, request: UserRequest) -> UserReply: ...

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        """Take ``reply`` as said, without saying it again: a resumed cell is given the
        replies its earlier run recorded, and the simulator's place in the conversation must
        follow them."""
        ...


class UserSource(Protocol):
    """What a simulated user's entry point builds for a climb: one simulator per cell, and a
    check, at declare, that a case gives it what it needs (a script, or a persona and a goal)."""

    def refusal(self, case: Case) -> str | None:
        """Why this source cannot play ``case``; None when it can."""
        ...

    def simulator(self, case: CaseInput) -> UserSimulator:
        """A fresh simulated user for one cell of ``case``."""
        ...


class Meter(Protocol):
    def cost(self, rows: Sequence[UsageRow]) -> float: ...


class SpendGate(Protocol):
    """The hard cap. Nothing in this protocol can raise it."""

    @property
    def cap_usd(self) -> float: ...

    @property
    def spent_usd(self) -> float: ...

    @property
    def wall_refused(self) -> bool:
        """Whether the last reservation failed because time ran out."""
        ...

    def reserve(self, key: CellKey) -> Reservation | None: ...

    def settle(self, reservation: Reservation, actual_usd: float) -> None: ...

    def release(self, reservation: Reservation) -> None: ...


type TargetFactory = Callable[[Climb, Meter], TargetAdapter]
type BenchmarkFactory = Callable[[Climb, Meter], BenchmarkAdapter]
type ProposerFactory = Callable[[Climb, Meter], Proposer]
type ClassifierFactory = Callable[[Climb, Meter], FailureClassifier]
#: An owner simulator's factory: the climb, the meter, and the text after ``<name>:`` in
#: ``--owner <name>:<argument>`` (a script's path for ``scripted``).
type OwnerFactory = Callable[[Climb, Meter, str], OwnerSimulator]
#: A driver's factory: the goal, the meter, and the text after ``<name>:`` in
#: ``--driver <name>:<argument>`` (a script's path for ``scripted``).
type DriverFactory = Callable[[AutoGoal, Meter, str], Driver]
#: A simulated user's factory, named by `Climb.user`: the climb and the meter.
type UserFactory = Callable[[Climb, Meter], UserSource]
