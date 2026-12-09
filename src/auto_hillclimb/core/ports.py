"""The ports. The engine speaks only these; adapters and services implement them.

An adapter is found by name through an entry-point group; what the entry point names is a
factory (`TargetFactory`, `BenchmarkFactory`, `ProposerFactory`) that the composition root
calls with the climb and the meter that prices its usage rows.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import JsonValue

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
    FailureRoute,
    LedgerRow,
    Limits,
    Pool,
    ProposerBrief,
    ProposerResult,
    QueueEntry,
    Reservation,
    ReservationEntry,
    RoundPlan,
    RunOutcome,
    Selection,
    Split,
    Surface,
    Terminal,
    UsageRow,
    Variant,
    Workcopy,
)

__all__ = [
    "BenchmarkAdapter",
    "BenchmarkFactory",
    "ClassifierFactory",
    "FailureClassifier",
    "LedgerStore",
    "Meter",
    "Preflight",
    "Proposer",
    "ProposerFactory",
    "Sandbox",
    "SearchStrategy",
    "SpendGate",
    "TargetAdapter",
    "TargetFactory",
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


class BenchmarkAdapter(Protocol):
    """One task set and its scorer."""

    def cases(self, split: Split) -> Sequence[Case]:
        """The cases of one stage. ``full`` includes the ``cheap`` cases; ``held_out`` is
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


class Proposer(Protocol):
    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        """Edit up to ``n`` slots under ``workcopy/arms`` and write each one's manifest."""
        ...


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
    def plan(self, pool: Pool, round: int) -> RoundPlan: ...

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_floor: float | None
    ) -> Selection:
        """``noise_floor`` None means the climb did not measure it: nothing can be selected."""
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

    def save_session(self, round: int, arm_ids: Sequence[str], source: Path | None) -> None:
        """Keep a proposer call's session output: with the round, and beside each arm it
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

    def journal(self, event: str, reservation: Reservation) -> None:
        """Append one `ReservationEntry`: ``open`` before a call may spend, ``close`` once it is
        settled, ``lost`` for one a resume found still open."""
        ...

    def variant_dir(self, arm_id: str) -> Path: ...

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
    ) -> Workcopy:
        """``attempts``: earlier arms of the climb, whose diffs the proposer may read.
        ``notes``: file name to text, written read-only under ``feedback/``."""
        ...

    def collect(self, workcopy: Workcopy, parent: Arm, ids: Mapping[str, str]) -> Sequence[Arm]:
        """One arm per slot the proposer touched, each diffed against the snapshot."""
        ...

    def close(self, workcopy: Workcopy) -> None: ...


class Meter(Protocol):
    def cost(self, rows: Sequence[UsageRow]) -> float: ...


class SpendGate(Protocol):
    """The hard cap. Nothing in this protocol can raise it."""

    @property
    def cap_usd(self) -> float: ...

    @property
    def spent_usd(self) -> float: ...

    def reserve(self, key: CellKey) -> Reservation | None: ...

    def settle(self, reservation: Reservation, actual_usd: float) -> None: ...

    def release(self, reservation: Reservation) -> None: ...


type TargetFactory = Callable[[Climb, Meter], TargetAdapter]
type BenchmarkFactory = Callable[[Climb, Meter], BenchmarkAdapter]
type ProposerFactory = Callable[[Climb, Meter], Proposer]
type ClassifierFactory = Callable[[Climb, Meter], FailureClassifier]
