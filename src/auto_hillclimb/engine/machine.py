"""The climb state machine.

    declare ─▶ baseline ─▶ ┌─ propose ─▶ check ─▶ build ─▶ spike ─▶ full ─▶ select ─▶ record ─┐
                           └──────────────── next epoch, while epochs remain ◀────────────────┘
                                                                                  │
                                                       finalise (held-out set, once) ─▶ terminal

    record ─▶ reflect (`Climb.reflect` only): one more proposer call reads the recorded epoch
              and writes a reading per arm and at most one lesson to ``lessons.jsonl``

Promote happens in record: when the epoch has a winner, it becomes the incumbent, the harness
the next epoch starts from (v1, v2, ...), and a ``promote`` event says so. Record also writes
every arm's ledger row and the selection, winner or not.

A run is a replay: the machine always walks from the start, and three things on disk make
finished work free. A recorded cell is never run again (the runner), a recorded proposal is
never asked for again (the state), and an attempt's row is written once (the ledger). So an
interrupted climb and an uninterrupted one write the same ledger.

Every exit from a gate is one ledger row: refused at check, crashed at build, gated at the
spike run, crashed or timed out at a stage, scored at record, stopped by the cap, and
abandoned when the climb ended before the arm reached a stage.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from auto_hillclimb.core.aggregate import aggregate_reward, case_disagreement, cells_status
from auto_hillclimb.core.carry import carry_verdict, overall_verdict
from auto_hillclimb.core.components import (
    default_component,
    open_components,
    target_components,
)
from auto_hillclimb.core.errors import (
    ArmRefused,
    AutoHillclimbError,
    BaselineFailed,
    BudgetExhausted,
    ClimbDrift,
    ClimbPaused,
    ClimbRefused,
    ProposalWaiting,
    SandboxError,
    TargetError,
)
from auto_hillclimb.core.leaks import find_leak
from auto_hillclimb.core.modes import refuse_mode
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    Composer,
    FailureClassifier,
    Handover,
    LeakMarked,
    LedgerStore,
    Meter,
    Preflight,
    Proposer,
    Reflector,
    Sandbox,
    SearchStrategy,
    SpendGate,
    TargetAdapter,
    UserSource,
)
from auto_hillclimb.core.reward import Reward, get_reward
from auto_hillclimb.core.routes import on_route
from auto_hillclimb.core.routing import (
    render_procedure_domain,
    render_slices,
    render_slot_aims,
    rollout_records,
    route_failures,
    slice_failures,
    undecided,
)
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.thresholds import ENDED_AFTER_BASELINE, held_out_verdict, winner_reason
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    PROPOSER_KEY,
    Arm,
    Attempt,
    AttemptStatus,
    CarryResult,
    CaseResult,
    CellKey,
    ClassificationRecord,
    Climb,
    ClimbState,
    Component,
    CompositionRecord,
    EpochPlan,
    FailureRoute,
    LedgerRow,
    LessonRecord,
    Pool,
    ProposalRecord,
    ProposerBrief,
    QueueEntry,
    ReflectBrief,
    Reservation,
    Split,
    Stage,
    Terminal,
    Variant,
    arm_fingerprint,
)
from auto_hillclimb.engine.checks import (
    ParentText,
    arm_axes,
    check_arm,
    control_arm,
    creatable,
    has_surface_file,
    scorer_identity,
    surface_hash,
    surface_sources,
    verify_frozen,
)
from auto_hillclimb.engine.runner import (
    Cell,
    ReflectCall,
    Runner,
    classifier_key,
    compose_key,
    proposer_key,
    reflect_key,
)

__all__ = ["ClimbMachine", "case_groups"]

_EPSILON = 1e-9
#: The working copy's slot a compose call writes its one arm in (`Climb.compose`).
COMPOSE_SLOT = "c1"
#: Opens the reason of an arm the spike run stopped only because it did not beat the base.
_NOT_OVER_BASE = "not over the base: "


def _named(stage: Stage) -> str:
    """A stage as the text names it: the spike run, the full run, the finalise stage."""
    return f"{stage} run" if stage in ("spike", "full") else f"{stage} stage"


def _tree(root: Path) -> Iterator[tuple[str, str | None]]:
    """Every file under ``root`` by path, with its text (None for a file that is not text)."""
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            try:
                text: str | None = path.read_text("utf-8")
            except UnicodeDecodeError:
                text = None
            yield path.relative_to(root).as_posix(), text


def case_groups(
    benchmark: BenchmarkAdapter, key: str, skip: Collection[str] = ()
) -> dict[str, str]:
    """Case id to its group: the value of ``key`` in each case's metadata, over every split,
    leaving out the cases in ``skip`` (quarantined). A case without one is refused: a climb
    that groups by a key groups every case."""
    groups: dict[str, str] = {}
    splits: tuple[Split, ...] = ("spike", "full", "held_out")
    for split in splits:
        for case in benchmark.cases(split):
            if case.id in skip:
                continue
            value = case.metadata.get(key)
            if not isinstance(value, str) or not value:
                raise ClimbRefused(
                    f"case {case.id} has no {key!r} in its metadata, which the climb groups by"
                )
            groups[case.id] = value
    return groups


class ClimbMachine:
    def __init__(
        self,
        *,
        climb: Climb,
        target: TargetAdapter,
        benchmark: BenchmarkAdapter,
        proposer: Proposer,
        strategy: SearchStrategy,
        ledger: LedgerStore,
        sandbox: Sandbox,
        gate: SpendGate,
        meter: Meter,
        clock: Callable[[], float] = time.monotonic,
        max_new_cells: int | None = None,
        review: bool = False,
        owner_refusals: Mapping[str, str] | None = None,
        last_epoch: int | None = None,
        classifier: FailureClassifier | None = None,
        carry_targets: Mapping[str, TargetAdapter] | None = None,
        pause: Callable[[CellKey], str | None] | None = None,
        priors: Callable[[str], tuple[int, str]] | None = None,
        users: UserSource | None = None,
    ) -> None:
        """
        Args:
            review: Pause, with no terminal, once an epoch's arms are checked and built and
                before any of them is run, so the owner can read the diffs first.
            owner_refusals: Arm id to reason: arms the owner refuses after that reading. They
                are kept in the state, so a later run refuses them too.
            last_epoch: End the climb after this epoch though more were declared.
            classifier: The failure classifier the climb's routing declares, if it does.
            carry_targets: Carry-over model label to the target built for that model.
            pause: Asked before each cell and proposer call starts, with its key; a reason
                pauses the climb there (`ClimbPaused`). Calls in flight finish first.
            priors: Given the base hash, how many earlier climbs the proposer is shown and
                ``feedback/priors.md`` for them; read at each proposer call of a climb that
                declares `Climb.priors`.
        """
        self._pause = pause
        self._priors = priors
        self._users = users
        self._classifier = classifier
        self._carry_targets = dict(carry_targets or {})
        #: Carry-over variants, each closed by the target that built it.
        self._carry_variants: list[tuple[TargetAdapter, Variant]] = []
        self._max_new_cells = max_new_cells
        self._review = review
        self._owner_refusals = dict(owner_refusals or {})
        self._last_epoch = last_epoch
        self._given = climb
        self._target = target
        self._benchmark = benchmark
        self._proposer = proposer
        self._strategy = strategy
        self._ledger = ledger
        self._sandbox = sandbox
        self._gate = gate
        self._meter = meter
        self._clock = clock
        self._variants: dict[str, Variant] = {}
        #: The target's components the surface opens; empty when it names none.
        self._components: tuple[Component, ...] = ()
        #: The target's own components, whose axes an arm is counted on when none is opened.
        self._declared: tuple[Component, ...] = ()
        #: An arm may create a surface file the base lacks (`engine.checks.creatable`).
        self._creatable = False
        #: The benchmark's grader text, which no surface, working copy or arm may hold.
        self._markers = benchmark.leak_markers() if isinstance(benchmark, LeakMarked) else None
        #: Every arm this process built, with its epoch: what `_abandon` may have to record.
        self._built: dict[str, tuple[Arm, int]] = {}
        #: Feedback notes for the next proposer call (``slices.md``, ``slots.md``, set by
        #: `_route`; ``priors.md``).
        self._notes: dict[str, str] = {}
        #: The slots of the proposer call being prepared, for ``slots.md``.
        self._slots: tuple[str, ...] = ()

    async def run(self) -> Terminal:
        """Run the climb to its terminal, or return the terminal it already has. Raises
        `ClimbPaused`, with no terminal written, when the limit on new cells is reached."""
        reward = get_reward(self._given.reward_id)
        routing = self._given.failure_routing
        if routing is not None and routing.classifier and self._classifier is None:
            raise ClimbRefused(
                f"the climb declares the failure classifier {routing.classifier!r} and none "
                "was given"
            )
        refuse_mode(self._given, self._target)
        if self._given.mode == "interactive":
            self._refuse_users()
        if self._given.compose and not isinstance(self._proposer, Composer):
            raise ClimbRefused(
                "the climb declares compose and its proposer cannot compose (no `compose` method)"
            )
        if self._given.reflect and not isinstance(self._proposer, Reflector):
            raise ClimbRefused(
                "the climb declares reflect and its proposer cannot reflect (no `reflect` method)"
            )
        if isinstance(self._proposer, Handover) and not _cases_of(
            self._given, self._benchmark, "held_out"
        ):
            raise ClimbRefused(
                "the climb's proposer hands each epoch to the operator, who could read the "
                "evaluation, and the climb has no held-out cases: an arm the operator wrote "
                "(origin operator) is released only after a held-out confirmation, so declare "
                "held-out cases or another proposer"
            )
        carry = self._given.carry_over
        missing = sorted(set(carry.models) - set(self._carry_targets)) if carry else []
        if missing:
            raise ClimbRefused(
                f"no target was given for the carry-over model(s): {', '.join(missing)}"
            )
        self._climb = self._declare(reward)
        self._reward = reward
        state = self._ledger.load_state()
        if state.terminal is not None:
            return state.terminal
        self._base_fingerprint = self._check_base(state)
        if self._climb.group_key is not None and not state.groups:
            self._save(
                groups=case_groups(self._benchmark, self._climb.group_key, self._climb.quarantine)
            )
        if self._owner_refusals:
            self._save(owner_refusals={**state.owner_refusals, **self._owner_refusals})
            self._ledger.event("owner_refusal", {"arms": ", ".join(sorted(self._owner_refusals))})
        self._runner = self._make_runner(self._target)
        self._no_winner: str | None = None
        try:
            winner_id = await self._walk()
            terminal = Terminal(
                kind="reported",
                winner_id=winner_id,
                reason=winner_reason(bool(self._cases("held_out")))
                if winner_id
                else self._no_winner
                if self._no_winner
                else "no arm cleared the noise reading"
                if self._climb.noise_reading == "repeat"
                else "the noise reading was not measured, so no arm could be selected",
            )
        except BudgetExhausted as exc:
            self._abandon(f"the climb stopped before this arm was staged: {exc}")
            terminal = Terminal(kind="stopped", reason=str(exc), leader_id=self._leader())
        except AutoHillclimbError as exc:
            self._abandon(f"the climb failed before this arm was staged: {type(exc).__name__}")
            terminal = Terminal(
                kind="failed", reason=f"{type(exc).__name__}: {exc}", leader_id=self._leader()
            )
        finally:
            for variant in self._variants.values():
                await self._target.close(variant)
            for target, variant in self._carry_variants:
                await target.close(variant)
        return self._ledger.finish(terminal)

    def _check_base(self, state: ClimbState) -> str:
        """The base arm's fingerprint: the hash of its surface files, recorded when the climb
        starts and checked on every resume. A new climb reads them where the target lays them
        from (`surface_sources`) and records where (``base_sources``); a run directory without
        that record is hashed over the surface root alone, as it began. One that began before
        the hash was recorded keeps the old constant and is not checked."""
        sources = surface_sources(self._target, self._climb.surface)
        if state.base_hash is None:
            started = any(
                c.arm_id in (BASE_ARM_ID, BASE_REPEAT_ARM_ID) for c in self._ledger.case_results()
            )
            if started:
                return arm_fingerprint(None, ())
            measured = surface_hash(self._climb.surface, sources)
            self._save(base_hash=measured, base_sources={k: str(v) for k, v in sources.items()})
            return measured
        measured = surface_hash(
            self._climb.surface, None if state.base_sources is None else sources
        )
        if measured != state.base_hash:
            raise ClimbDrift(
                "the base's surface changed since the climb began: its files hash to "
                f"{measured[:12]}, the climb began on {state.base_hash[:12]}; start a new climb "
                "on the new base"
            )
        return state.base_hash

    def _refuse_users(self) -> None:
        """An interactive climb needs a simulated user that can play every one of its cases
        (a script, or a persona and a goal): refused at no cost otherwise."""
        if self._users is None:
            raise ClimbRefused(
                f"the climb runs mode interactive and no simulated user {self._given.user!r} "
                "was given"
            )
        cases = [*self._benchmark.cases("full"), *self._benchmark.cases("held_out")]
        for case in cases:
            if case.id in self._given.quarantine:
                continue
            why = self._users.refusal(case)
            if why:
                raise ClimbRefused(f"user {self._given.user} cannot play case {case.id}: {why}")

    def _make_runner(self, target: TargetAdapter) -> Runner:
        return Runner(
            target=target,
            benchmark=self._benchmark,
            reward=self._reward,
            gate=self._gate,
            meter=self._meter,
            ledger=self._ledger,
            budget=self._climb.budget,
            clock=self._clock,
            max_new_cells=self._max_new_cells,
            pause=self._pause,
            mode=self._climb.mode,
            users=self._users,
        )

    def _declare(self, reward: Reward) -> Climb:
        given = self._given
        if self._target.surface() != given.surface:
            raise ClimbRefused("the declared surface is not the surface the target exposes")
        try:
            self._declared = target_components(self._target)
            self._components = open_components(given.surface, self._declared)
        except ValueError as exc:
            raise ClimbRefused(str(exc)) from exc
        leak = find_leak(self._markers, _tree(Path(given.surface.root)))
        if leak:
            raise ClimbRefused(f"grader text under the surface's root: {leak}")
        self._creatable = creatable(given.surface, self._declared)
        if not self._creatable and not has_surface_file(
            given.surface, surface_sources(self._target, given.surface)
        ):
            raise ClimbRefused(
                f"the surface {list(given.surface.include)} matches no file under "
                f"{given.surface.root}, and the target names no component that holds it, so "
                "no arm could create it: add the file to the base, or name files the base has "
                "in surface.include"
            )
        known = {case.id for split in ("full", "held_out") for case in self._benchmark.cases(split)}
        unknown = sorted(set(given.case_ids) - known)
        if unknown:
            raise ClimbRefused(f"the benchmark has no case named: {', '.join(unknown)}")
        every = known | {case.id for case in self._benchmark.cases("spike")}
        stray = sorted(set(given.quarantine) - every)
        if stray:
            raise ClimbRefused(
                f"the climb quarantines a case the benchmark has not: {', '.join(stray)}"
            )
        wanted = set(given.case_ids)

        def kept(split: Split) -> list[Case]:
            return [
                c
                for c in self._benchmark.cases(split)
                if (not wanted or c.id in wanted) and c.id not in given.quarantine
            ]

        check_split(kept("full"), kept("held_out"), given.split_by)
        if not any(case.route == given.route for case in kept("full")):
            raise ClimbRefused(
                f"the climb is on the {given.route} route and selects no {given.route} case"
            )
        declared = self._ledger.declare(
            given,
            benchmark_hash=self._benchmark.content_hash(),
            scorer_hash=scorer_identity(self._benchmark, reward),
        )
        self._ledger.event("declare", {"climb": declared.id})
        if self._components:
            self._ledger.event(
                "components",
                {
                    "opened": [
                        {
                            "name": c.name,
                            "axis": c.axis,
                            "cost_class": c.cost_class,
                            "state_class": c.state_class,
                        }
                        for c in self._components
                    ]
                },
            )
        if declared.quarantine:
            self._ledger.event(
                "quarantine",
                {
                    "cases": ", ".join(sorted(declared.quarantine)),
                    "case_set_hash": declared.case_set_hash(declared.benchmark_hash),
                },
            )
        return declared

    def _cases(self, split: Split) -> tuple[Case, ...]:
        return _cases_of(self._climb, self._benchmark, split)

    def _leader(self) -> str | None:
        incumbent_id = self._ledger.load_state().incumbent_id
        return None if incumbent_id == BASE_ARM_ID else incumbent_id

    def _enter(self, state: str, detail: Mapping[str, JsonValue] | None = None) -> None:
        self._ledger.event(state, detail)

    def _verify(self) -> None:
        verify_frozen(self._climb, self._benchmark, self._reward)

    async def _walk(self) -> str | None:
        climb = self._climb
        full, spike, held_out = self._cases("full"), self._cases("spike"), self._cases("held_out")
        if not full:
            raise BaselineFailed("the climb selects no case to score")
        trials = tuple(range(climb.budget.trials))

        self._enter("baseline")
        self._verify()
        fingerprint = self._base_fingerprint
        base = Arm(id=BASE_ARM_ID, kind="base", fingerprint=fingerprint)
        repeat = Arm(
            id=BASE_REPEAT_ARM_ID, parent_id=BASE_ARM_ID, kind="base", fingerprint=fingerprint
        )
        # With ``noise_reading: none`` the base arm is scored once and no noise is measured.
        bases = (base, repeat) if climb.noise_reading == "repeat" else (base,)
        for arm in bases:
            self._ledger.save_arm(arm)
            try:
                await self._build(arm, 0)
            except Exception as exc:
                raise BaselineFailed(f"the base arm cannot be built: {exc}") from exc
        if isinstance(self._target, Preflight):
            try:
                await self._target.preflight(self._variants[BASE_ARM_ID])
            except TargetError as exc:
                raise BaselineFailed(
                    f"the target's check of the base arm failed before any cell: {exc}"
                ) from exc
        baseline = await self._stage(bases, full, trials, 0, "baseline")
        self._stop_if_cut(bases, baseline)
        for arm in bases:
            self._record(arm, baseline[arm.id])
        broken = [a for a in baseline.values() if a.status != "scored" or a.mean_reward is None]
        if broken:
            raise BaselineFailed(
                "the base arm was not scored on every case: "
                + ", ".join(f"{a.arm_id} {a.status}" for a in broken)
            )
        noise_reading: float | None = None
        if climb.noise_reading == "repeat":
            noise_reading = case_disagreement(
                on_route(baseline[BASE_ARM_ID].case_results, climb.route),
                on_route(baseline[BASE_REPEAT_ARM_ID].case_results, climb.route),
                climb.aggregate,
            )
            assert noise_reading is not None
            self._save(noise_reading=noise_reading)
        self._enter("noise", {"noise_reading": noise_reading})
        unbound = self._unbound([r for a in baseline.values() for r in a.case_results])
        if unbound:
            self._no_winner = unbound
            self._enter("unbound", {"fact": climb.binds.fact if climb.binds else ""})
            return None

        pool = Pool(incumbent_id=BASE_ARM_ID, arms=(base,), attempts=(baseline[BASE_ARM_ID],))
        epochs = climb.budget.max_epochs
        if self._last_epoch is not None and self._last_epoch < epochs:
            epochs = max(self._last_epoch, 0)
            self._enter("epochs_cut", {"last_epoch": epochs, "declared": climb.budget.max_epochs})
            if epochs == 0 and not self._ledger.load_state().proposals:
                # Ended before the first epoch: no proposer call, and no held-out cell either,
                # since no arm exists for the held-out set to confirm.
                self._no_winner = ENDED_AFTER_BASELINE
                return None
        for epoch in range(1, epochs + 1):
            pool = await self._epoch(pool, epoch, spike, full, trials, noise_reading)

        self._enter("finalise")
        winner_id = None if pool.incumbent_id == BASE_ARM_ID else pool.incumbent_id
        if held_out:
            self._verify()
            finalists = (base,) if winner_id is None else (base, pool.arm(winner_id))
            final = await self._stage(
                finalists, held_out, trials, climb.budget.max_epochs, "finalise"
            )
            self._stop_if_cut(finalists, final)
            for arm in finalists:
                self._record(arm, final[arm.id])
            self._save(held_out={arm.id: final[arm.id].mean_reward for arm in finalists})
            if winner_id is not None:
                winner_id = self._confirmed(winner_id, final)
        if climb.failure_routing is not None:
            home = [c for c in self._ledger.case_results() if "@" not in c.arm_id]
            await self._route(home, epochs, "finalise")
        if winner_id is not None and climb.carry_over is not None:
            await self._carry(winner_id, noise_reading)
        return winner_id

    async def _carry(self, winner_id: str, noise_reading: float | None) -> None:
        """Run base and winner again on each carry-over model and record a verdict per model
        (`core.carry`). The cap running out here ends the stage, not the climb: the winner
        was kept before it, and the models not reached are reported as not measured."""
        carry = self._climb.carry_over
        assert carry is not None
        cases = self._cases(carry.split) or self._cases("full")
        trials = tuple(range(self._climb.budget.trials))
        epoch = self._climb.budget.max_epochs
        home = self._ledger.load_arm(winner_id)
        self._enter("carry_over", {"winner": winner_id, "models": ", ".join(carry.models)})
        results: list[CarryResult] = []
        cut = ""
        for label in carry.models:
            target = self._carry_targets[label]
            if cut:
                results.append(carry_verdict(self._climb, label, None, None, None, cut))
                continue
            base = Arm(
                id=f"{BASE_ARM_ID}@{label}",
                parent_id=BASE_ARM_ID,
                kind="base",
                fingerprint=self._base_fingerprint,
            )
            won = home.model_copy(update={"id": f"{winner_id}@{label}", "parent_id": winner_id})
            try:
                for arm, tree, files in (
                    (base, Path(self._climb.surface.root), ()),
                    # The winner's own tree, as built at home: nothing more to apply.
                    (won, Path(self._variants[winner_id].root), ()),
                ):
                    self._ledger.save_arm(arm)
                    variant = await target.build(
                        tree,
                        arm.model_copy(update={"files": files}),
                        self._ledger.variant_dir(arm.id),
                    )
                    self._variants[arm.id] = variant
                    self._carry_variants.append((target, variant))
            except Exception as exc:
                results.append(
                    carry_verdict(
                        self._climb,
                        label,
                        None,
                        None,
                        None,
                        f"could not be built: {type(exc).__name__}: {exc}",
                    )
                )
                continue
            try:
                staged = await self._stage(
                    (base, won), cases, trials, epoch, "carry_over", self._make_runner(target)
                )
                self._stop_if_cut((base, won), staged)
            except BudgetExhausted as exc:
                cut = str(exc)
                results.append(carry_verdict(self._climb, label, None, None, None, cut))
                continue
            for arm in (base, won):
                self._record(arm, staged[arm.id])
            unscored = ", ".join(
                f"{a.arm_id} {a.status}" for a in staged.values() if a.status != "scored"
            )
            results.append(
                carry_verdict(
                    self._climb,
                    label,
                    staged[base.id].mean_reward,
                    staged[won.id].mean_reward,
                    noise_reading,
                    f"not scored on every cell: {unscored}" if unscored else "",
                )
            )
        self._save(carry_over=tuple(results))
        verdict, why = overall_verdict(results)
        self._enter("carried", {"verdict": verdict, "why": why})

    async def _route(
        self, cells: Sequence[CaseResult], epoch: int, stage: Literal["propose", "finalise"]
    ) -> set[str]:
        """Route the failed cases among ``cells`` (`core.routing`), queue every one not routed
        to the harness, export the training candidates' cells, and return the cases routed
        away from the proposer."""
        routing = self._climb.failure_routing
        assert routing is not None
        classified: dict[str, FailureRoute] = {}
        if self._classifier is not None:
            for case_id in undecided(cells, routing):
                said = await self._classify(case_id, cells, epoch, stage)
                if said is not None:
                    classified[case_id] = said
        routed = route_failures(cells, routing, classified)
        if stage == "propose" and routing.slice_by:
            metadata = {
                case.id: case.metadata
                for split in ("spike", "full", "held_out")
                for case in self._benchmark.cases(split)
            }
            slices = slice_failures(routed, cells, metadata, routing.slice_by)
            self._notes = {"slices.md": render_slices(slices)} if slices else {}
            if slices and routing.slots_from == "slices" and self._slots:
                self._notes["slots.md"] = render_slot_aims(slices, self._slots)
        if stage == "propose" and routing.slots_from == "procedure_domain" and self._slots:
            self._notes["slots.md"] = render_procedure_domain(self._slots, epoch)
        for case in routed:
            if case.route != "harness":
                self._ledger.queue(QueueEntry(**case.model_dump(), epoch=epoch, stage=stage))
        train = {r.case_id: r.signal for r in routed if r.route == "train"}
        if train:
            prompts = {
                case.id: case.prompt
                for split in ("spike", "full", "held_out")
                for case in self._benchmark.cases(split)
            }
            outputs = {
                c.key: text
                for c in cells
                if c.case_id in train and (text := self._ledger.load_output(c.key)) is not None
            }
            self._ledger.export_rollouts(
                rollout_records(
                    cells, prompts=prompts, outputs=outputs, climb_id=self._climb.id, routed=train
                )
            )
        counts: dict[str, JsonValue] = {
            route: sum(1 for r in routed if r.route == route)
            for route in ("harness", "context", "case_defect", "train")
        }
        self._enter("routed", {"epoch": epoch, "stage": stage, **counts})
        return {r.case_id for r in routed if r.route != "harness"}

    async def _classify(
        self,
        case_id: str,
        cells: Sequence[CaseResult],
        epoch: int,
        stage: Literal["propose", "finalise"],
    ) -> FailureRoute | None:
        """One classifier call through the gate, or the answer already recorded for this
        case, epoch and stage: a recorded call is never made again."""
        assert self._classifier is not None
        state = self._ledger.load_state()
        for done in state.classifications:
            if (done.epoch, done.stage, done.case_id) == (epoch, stage, case_id):
                return done.route
        call = await self._runner.classify(
            self._classifier,
            classifier_key(epoch, stage, case_id),
            case_id,
            [c for c in cells if c.case_id == case_id and c.status == "scored"],
        )
        record = ClassificationRecord(
            epoch=epoch,
            stage=stage,
            case_id=case_id,
            route=call.route,
            cost_usd=call.cost_usd,
            error=call.error,
        )
        self._save(classifications=(*state.classifications, record))
        self._ledger.journal(
            "close", Reservation(key=classifier_key(epoch, stage, case_id), amount=call.cost_usd)
        )
        if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
            raise BudgetExhausted(
                f"the spend cap was passed by an epoch {epoch} classifier call: "
                f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
            )
        return call.route

    def _unbound(self, cells: Sequence[CaseResult]) -> str:
        """Why the climb's mechanism does not bind on the base arm; empty when it does or the
        climb declares none. A fact counts when the target reported it as true."""
        binds = self._climb.binds
        if binds is None:
            return ""
        scored = [r for r in cells if r.status == "scored"]
        held = sum(1 for r in scored if r.facts.get(binds.fact) is True)
        if scored and held >= binds.min_share * len(scored) - _EPSILON:
            return ""
        return (
            f"the mechanism does not bind: the base arm showed {binds.fact} on {held} of "
            f"{len(scored)} cells, below the declared share {binds.min_share:.2f}; "
            "no epoch was run"
        )

    def _confirmed(self, winner_id: str, final: Mapping[str, Attempt]) -> str | None:
        """The winner, when the held-out set repeats what kept it; else None, with the reason
        kept for the terminal. A lead on the development cases that the held-out set does not
        repeat is not a finding (`held_out_verdict`)."""
        reason = held_out_verdict(winner_id, final[BASE_ARM_ID], final[winner_id], self._climb)
        if not reason:
            return winner_id
        self._no_winner = reason
        self._enter("unconfirmed", {"arm": winner_id})
        return None

    async def _epoch(
        self,
        pool: Pool,
        epoch: int,
        spike: Sequence[Case],
        full: Sequence[Case],
        trials: Sequence[int],
        noise_reading: float | None,
    ) -> Pool:
        plan = self._strategy.plan(pool, epoch)
        parent = pool.arm(plan.parent_id)
        proposed = await self._propose(plan, parent, noise_reading)

        self._enter("check", {"epoch": epoch, "arms": len(proposed)})
        accepted: list[Arm] = []
        refusals = self._ledger.load_state().owner_refusals
        parent_text = self._parent_text(parent)
        for arm in proposed:
            reason = self._check(arm, parent_text)
            if reason is None and arm.id in refusals:
                reason = f"refused by the owner on reading the diff: {refusals[arm.id]}"
            if reason is None:
                accepted.append(arm)
            else:
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, epoch=epoch, stage="check", status="refused", reason=reason
                    ),
                )
        if not accepted:
            return pool
        entrants = list(accepted)
        if plan.control:
            control = control_arm(parent, self._climb.arm_head(epoch))
            self._ledger.save_arm(control)
            entrants.insert(0, control)

        self._enter("build", {"epoch": epoch, "arms": len(entrants)})
        runnable: list[Arm] = []
        for arm in entrants:
            try:
                await self._build(arm, epoch)
            except ArmRefused as exc:
                # The target's own check of the built arm: a refusal, like the engine's.
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, epoch=epoch, stage="check", status="refused", reason=str(exc)
                    ),
                )
            except Exception as exc:
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id,
                        epoch=epoch,
                        stage="build",
                        status="crashed",
                        reason=f"{type(exc).__name__}: {exc}",
                    ),
                )
            else:
                runnable.append(arm)
        if self._review and runnable:
            run = {result.arm_id for result in self._ledger.case_results()}
            if not any(arm.id in run for arm in runnable):
                raise ClimbPaused(
                    f"paused for review after epoch {epoch}'s check: "
                    f"{len(runnable)} arm(s) built and not yet run ("
                    + ", ".join(arm.id for arm in runnable)
                    + "); their diffs are under arms/"
                )

        survivors = runnable
        #: With `Climb.compose`: candidates the spike run stopped only for not beating the
        #: base, held back as parts the composed arm may carry to the full run.
        held_back: dict[str, Attempt] = {}
        if spike and runnable:
            self._verify()
            self._enter("spike", {"epoch": epoch, "arms": len(runnable)})
            sampled = await self._stage(runnable, spike, (0,), epoch, "spike")
            self._stop_if_cut(runnable, sampled)
            to_beat = self._base_spike_reward(pool, plan.parent_id, spike)
            verdicts = {
                arm.id: sampled[arm.id]
                if arm.kind == "control"
                else self._gated(sampled[arm.id], to_beat)
                for arm in runnable
            }
            carried = self._carried(verdicts)
            survivors = []
            for arm in runnable:
                attempt = verdicts[arm.id]
                if arm.id in carried:
                    self._enter("spike_carried", {"arm": arm.id, "with": carried[arm.id]})
                    attempt = sampled[arm.id]
                if attempt.status == "scored":
                    survivors.append(arm)
                elif self._climb.compose and _not_over_base(arm, attempt):
                    held_back[arm.id] = attempt
                else:
                    self._record(arm, attempt)
        if not survivors and not self._climb.compose:
            return pool

        scored: dict[str, Attempt] = {}
        if survivors:
            self._verify()
            self._enter("full", {"epoch": epoch, "arms": len(survivors)})
            scored = await self._stage(survivors, full, trials, epoch, "full")
            self._stop_if_cut(survivors, scored)
        if self._climb.compose:
            reached = {arm.id for arm in survivors} | set(held_back)
            parts = [arm for arm in runnable if arm.kind == "candidate" and arm.id in reached]
            try:
                extra, extra_scored = await self._compose(
                    plan, parent, parts, held_back, pool, spike, full, trials, noise_reading
                )
            except BudgetExhausted as exc:
                # The epoch's arms ran their full run and the cap ended it before select.
                for arm in survivors:
                    self._record(
                        arm,
                        scored[arm.id].model_copy(update={"status": "stopped", "reason": str(exc)}),
                    )
                raise
            survivors = [*survivors, *extra]
            scored = {**scored, **extra_scored}
            if not survivors:
                return pool

        self._enter("select", {"epoch": epoch})
        entered = Pool(
            incumbent_id=pool.incumbent_id, arms=(*pool.arms, *survivors), attempts=pool.attempts
        )
        attempts = tuple(scored[arm.id] for arm in survivors)
        selection = self._strategy.select(entered, attempts, noise_reading)

        self._enter("record", {"epoch": epoch, "winner": selection.winner_id})
        for arm in survivors:
            self._record(arm, scored[arm.id], selected=arm.id == selection.winner_id)
        state = self._ledger.load_state()
        incumbent_id = selection.incumbent_id or selection.winner_id or pool.incumbent_id
        if all(s.epoch != epoch for s in state.selections):
            self._save(selections=(*state.selections, selection), incumbent_id=incumbent_id)
            if incumbent_id != pool.incumbent_id:
                # Promote: the epoch's winner becomes the next harness (v1, v2, ...). It is
                # one step of record, which also writes every arm's row and the selection.
                self._enter(
                    "promote", {"epoch": epoch, "arm": incumbent_id, "from": pool.incumbent_id}
                )
        candidates = tuple(arm for arm in survivors if arm.kind == "candidate")
        if self._climb.reflect and candidates:
            await self._reflect(
                epoch, parent, candidates, scored, selection.winner_id, noise_reading
            )
        return Pool(
            incumbent_id=incumbent_id, arms=entered.arms, attempts=(*pool.attempts, *attempts)
        )

    async def _propose(
        self, plan: EpochPlan, parent: Arm, noise_reading: float | None
    ) -> tuple[Arm, ...]:
        state = self._ledger.load_state()
        record = next((p for p in state.proposals if p.epoch == plan.epoch), None)
        if record is None:
            self._enter("propose", {"epoch": plan.epoch, "parent": parent.id})
            slots = tuple(f"a{i}" for i in range(1, plan.arms + 1))
            held_out = {case.id for case in self._cases("held_out")}
            shown = [r for r in self._ledger.case_results() if r.case_id not in held_out]
            self._notes = {}
            self._slots = slots
            if self._climb.failure_routing is not None:
                away = await self._route(shown, plan.epoch, "propose")
                shown = [r for r in shown if r.case_id not in away]
            if self._climb.priors and self._priors is not None:
                count, text = self._priors(self._base_fingerprint)
                if count:
                    self._notes["priors.md"] = text
                self._enter("priors", {"epoch": plan.epoch, "climbs": count})
            shown = self._judged(shown)
            earlier = tuple(
                self._ledger.load_arm(arm_id)
                for proposal in state.proposals
                for arm_id in proposal.arm_ids
            )
            workcopy = self._sandbox.open(
                Path(self._variants[parent.id].root),
                self._climb.surface,
                slots,
                [row for row in self._ledger.rows() if row.stage != "finalise"],
                shown,
                earlier,
                self._notes,
                may_be_empty=self._creatable,
            )
            session: Path | None = None
            try:
                leak = find_leak(self._markers, _tree(Path(workcopy.root)))
                if leak:
                    raise SandboxError(f"grader text in the proposer's working copy: {leak}")
                brief = ProposerBrief(
                    climb_id=self._climb.id,
                    epoch=plan.epoch,
                    parent_id=parent.id,
                    slots=slots,
                    reward_id=self._climb.reward_id,
                    noise_reading=noise_reading,
                    max_files_changed=self._climb.surface.max_files_changed,
                    include=self._climb.surface.include,
                    route=self._climb.route,
                    scope=self._climb.scope,
                )
                if isinstance(self._proposer, Handover):
                    folder = self._ledger.handover_dir(plan.epoch)
                    said = self._proposer.hand_over(Path(workcopy.root), brief, plan.arms, folder)
                    if said:
                        raise ProposalWaiting(plan.epoch, folder, said)
                call = await self._runner.propose(
                    self._proposer, Path(workcopy.root), brief, plan.arms
                )
                arms: Sequence[Arm] = ()
                if call.result is not None:
                    head = self._climb.arm_head(plan.epoch)
                    ids = {slot: f"{head}-{slot}" for slot in slots}
                    arms = self._sandbox.collect(workcopy, parent, ids)
                    if isinstance(self._proposer, Handover):
                        # Only the slots handed over: an owner's arm a sandbox adds is not.
                        arms = tuple(
                            arm.model_copy(update={"origin": "operator"})
                            if arm.id in ids.values()
                            else arm
                            for arm in arms
                        )
                    if call.result.session_path is not None:
                        session = Path(call.result.session_path)
                for arm in arms:
                    self._ledger.save_arm(arm)
                self._ledger.save_session(plan.epoch, [arm.id for arm in arms], session)
            finally:
                self._sandbox.close(workcopy)
            record = ProposalRecord(
                epoch=plan.epoch,
                parent_id=parent.id,
                arm_ids=tuple(arm.id for arm in arms),
                cost_usd=call.cost_usd,
                error=call.error,
            )
            self._save(proposals=(*state.proposals, record))
            self._ledger.journal(
                "close",
                Reservation(key=proposer_key(plan.epoch), amount=record.cost_usd),
            )
            if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
                raise BudgetExhausted(
                    f"the spend cap was passed by the epoch {plan.epoch} proposer call: "
                    f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
                )
        self._ledger.record(
            LedgerRow(
                arm_id=f"{self._climb.arm_head(plan.epoch)}-{PROPOSER_KEY}",
                parent_id=record.parent_id,
                kind="proposer",
                epoch=plan.epoch,
                stage="propose",
                status="crashed" if record.error else "proposed",
                reason=record.error or "",
                changes=f"{len(record.arm_ids)} arm(s) proposed",
                fingerprint="",
                cost_usd=record.cost_usd,
                origin="operator" if isinstance(self._proposer, Handover) else None,
            )
        )
        return tuple(self._ledger.load_arm(arm_id) for arm_id in record.arm_ids)

    async def _composed(
        self,
        plan: EpochPlan,
        parent: Arm,
        parts: Sequence[Arm],
        held_back: Mapping[str, Attempt],
        noise_reading: float | None,
    ) -> Arm | None:
        """One compose call, or the one already recorded for the epoch: a recorded call is
        never made again. The composed arm, or None when the call wrote none."""
        assert isinstance(self._proposer, Composer)
        epoch = plan.epoch
        state = self._ledger.load_state()
        record = next((c for c in state.compositions if c.epoch == epoch), None)
        if record is None:
            ids = tuple(arm.id for arm in parts)
            self._enter("compose", {"epoch": epoch, "parts": ", ".join(ids)})
            results = self._ledger.case_results()
            attempts = {
                arm.id: held_back.get(arm.id)
                or self._staged(arm.id, epoch, [r for r in results if r.arm_id == arm.id])
                for arm in parts
            }
            workcopy = self._sandbox.open(
                Path(self._variants[parent.id].root),
                self._climb.surface,
                (COMPOSE_SLOT,),
                [row for row in self._ledger.rows() if row.stage != "finalise"],
                self._search_cells(),
                tuple(
                    self._ledger.load_arm(arm_id) for p in state.proposals for arm_id in p.arm_ids
                ),
                {
                    "compose.md": _arms_note(
                        [
                            f"# Epoch {epoch}: compose one arm in slot {COMPOSE_SLOT}",
                            "",
                            f"Proposed from {parent.id}. Write one arm that composes the changes "
                            "below: merge them, revise one, or keep the best. It is scored like "
                            "any arm and must beat the incumbent beyond the noise reading.",
                        ],
                        parts,
                        attempts,
                        None,
                    )
                },
                may_be_empty=self._creatable,
            )
            arm_ids: tuple[str, ...] = ()
            try:
                brief = ProposerBrief(
                    climb_id=self._climb.id,
                    epoch=epoch,
                    parent_id=parent.id,
                    slots=(COMPOSE_SLOT,),
                    reward_id=self._climb.reward_id,
                    noise_reading=noise_reading,
                    max_files_changed=self._climb.surface.max_files_changed,
                    include=self._climb.surface.include,
                    route=self._climb.route,
                    scope=self._climb.scope,
                )
                call = await self._runner.compose(self._proposer, Path(workcopy.root), brief)
                if call.result is not None:
                    arms = self._sandbox.collect(
                        workcopy,
                        parent,
                        {COMPOSE_SLOT: f"{self._climb.arm_head(epoch)}-{COMPOSE_SLOT}"},
                    )
                    for arm in arms:
                        self._ledger.save_arm(arm)
                    arm_ids = tuple(arm.id for arm in arms)
            finally:
                self._sandbox.close(workcopy)
            record = CompositionRecord(
                epoch=epoch,
                parent_id=parent.id,
                parts=ids,
                arm_ids=arm_ids,
                cost_usd=call.cost_usd,
                error=call.error,
            )
            self._save(compositions=(*state.compositions, record))
            self._ledger.journal(
                "close", Reservation(key=compose_key(epoch), amount=record.cost_usd)
            )
            if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
                raise BudgetExhausted(
                    f"the spend cap was passed by the epoch {epoch} compose call: "
                    f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
                )
        self._ledger.record(
            LedgerRow(
                arm_id=f"{self._climb.arm_head(epoch)}-composer",
                parent_id=record.parent_id,
                kind="proposer",
                epoch=epoch,
                stage="compose",
                status="crashed" if record.error else "proposed",
                reason=record.error or "",
                changes=f"{len(record.arm_ids)} arm(s) composed from {', '.join(record.parts)}",
                fingerprint="",
                cost_usd=record.cost_usd,
            )
        )
        return self._ledger.load_arm(record.arm_ids[0]) if record.arm_ids else None

    def _staged(self, arm_id: str, epoch: int, results: Sequence[CaseResult]) -> Attempt:
        """An arm's recorded full-stage cells as an attempt, for a note."""
        return Attempt(
            arm_id=arm_id,
            epoch=epoch,
            stage="full",
            status="scored",
            case_results=tuple(results),
            mean_reward=aggregate_reward(
                on_route(results, self._climb.route), self._climb.aggregate
            ),
        )

    async def _compose(
        self,
        plan: EpochPlan,
        parent: Arm,
        parts: Sequence[Arm],
        held_back: Mapping[str, Attempt],
        pool: Pool,
        spike: Sequence[Case],
        full: Sequence[Case],
        trials: Sequence[int],
        noise_reading: float | None,
    ) -> tuple[list[Arm], dict[str, Attempt]]:
        """The compose slot: one composed arm from the epoch's ``parts``, checked, built and
        staged like any arm. When it passes the spike run it carries the ``held_back``
        parts to the full run with it (a combined arm's `spike_carries`); the parts it does
        not carry are recorded as the spike run gated them. Returns the arms it adds to the
        full run and their attempts."""
        carried: list[Arm] = []
        try:
            staged = await self._compose_stage(
                plan, parent, parts, held_back, pool, spike, full, trials, noise_reading, carried
            )
        except ClimbPaused:
            raise
        except AutoHillclimbError:
            self._record_held_back(parts, held_back, carried)
            raise
        self._record_held_back(parts, held_back, carried)
        return staged

    def _record_held_back(
        self, parts: Sequence[Arm], held_back: Mapping[str, Attempt], carried: Sequence[Arm]
    ) -> None:
        """Record the held-back parts no composed arm carried, as the spike run gated them."""
        taken = {arm.id for arm in carried}
        for arm in parts:
            if arm.id in held_back and arm.id not in taken:
                self._record(arm, held_back[arm.id])

    def _parent_text(self, parent: Arm) -> Callable[[str], str | None]:
        """Reads a file of ``parent``'s built variant, for the check of a split config file."""
        parent_root = Path(self._variants[parent.id].root)

        def parent_text(path: str) -> str | None:
            file = parent_root / path
            return file.read_text("utf-8") if file.is_file() else None

        return parent_text

    def _check(self, arm: Arm, parent: ParentText, parts: Sequence[Arm] = ()) -> str | None:
        """`check_arm` under the climb's axis rule. A composed arm (its ``parts`` given) spans
        the axes its parts were on: it is exempt from `Climb.max_axes_per_arm`, and may change
        as many files as its parts did together. A climb declared before the option keeps the
        rule it began under (one axis per arm only with components opened)."""
        climb = self._climb
        if climb.max_axes_per_arm is None:
            return check_arm(climb.surface, arm, self._components, parent, self._markers)
        together = len({path for part in parts for path in part.changed_paths})
        return check_arm(
            climb.surface,
            arm,
            self._components,
            parent,
            self._markers,
            declared=self._declared,
            max_axes=None if parts else climb.max_axes_per_arm,
            max_files=max(climb.surface.max_files_changed, together) if parts else None,
        )

    def _composed_axes(self, composed: Arm, parent: ParentText) -> None:
        """The ``composed_axes`` event: the axes a composed arm spans, once, before it runs."""
        if composed.id in {r.arm_id for r in self._ledger.case_results()}:
            return
        if self._components:
            axes = arm_axes(self._components, composed, parent)
        else:
            surface = self._climb.surface
            axes = arm_axes(self._declared, composed, parent, default_component(surface))
        self._ledger.event("composed_axes", {"arm": composed.id, "axes": ", ".join(axes)})

    async def _compose_stage(
        self,
        plan: EpochPlan,
        parent: Arm,
        parts: Sequence[Arm],
        held_back: Mapping[str, Attempt],
        pool: Pool,
        spike: Sequence[Case],
        full: Sequence[Case],
        trials: Sequence[int],
        noise_reading: float | None,
        carried: list[Arm],
    ) -> tuple[list[Arm], dict[str, Attempt]]:
        """`_compose`'s work; ``carried`` gains each held-back part the composed arm carries.
        An epoch with fewer than two parts has nothing to compose and makes no call."""
        epoch = plan.epoch
        if len(parts) < 2:
            return [], {}
        composed = await self._composed(plan, parent, parts, held_back, noise_reading)
        if composed is None:
            return [], {}
        # The composed arm passes the same check as every proposed arm (the opened components,
        # the benchmark's grader text), save the axis limit: it spans its parts' axes.
        parent_text = self._parent_text(parent)
        reason = self._check(composed, parent_text, parts)
        refusals = self._ledger.load_state().owner_refusals
        if reason is None and composed.id in refusals:
            reason = f"refused by the owner on reading the diff: {refusals[composed.id]}"
        if reason is None and self._climb.max_axes_per_arm is not None:
            self._composed_axes(composed, parent_text)
        if reason is not None:
            self._record(
                composed,
                Attempt(
                    arm_id=composed.id,
                    epoch=epoch,
                    stage="check",
                    status="refused",
                    reason=reason,
                ),
            )
            return [], {}
        try:
            await self._build(composed, epoch)
        except ArmRefused as exc:
            self._record(
                composed,
                Attempt(
                    arm_id=composed.id,
                    epoch=epoch,
                    stage="check",
                    status="refused",
                    reason=str(exc),
                ),
            )
            return [], {}
        except Exception as exc:
            self._record(
                composed,
                Attempt(
                    arm_id=composed.id,
                    epoch=epoch,
                    stage="build",
                    status="crashed",
                    reason=f"{type(exc).__name__}: {exc}",
                ),
            )
            return [], {}
        if self._review and composed.id not in {r.arm_id for r in self._ledger.case_results()}:
            raise ClimbPaused(
                f"paused for review after epoch {epoch}'s compose: {composed.id} built and "
                "not yet run; its diff is under arms/"
            )
        if spike:
            self._verify()
            self._enter("spike", {"epoch": epoch, "arms": 1})
            sampled = await self._stage((composed,), spike, (0,), epoch, "spike")
            self._stop_if_cut((composed,), sampled)
            to_beat = self._base_spike_reward(pool, plan.parent_id, spike)
            verdict = self._gated(sampled[composed.id], to_beat)
            if verdict.status != "scored":
                self._record(composed, verdict)
                return [], {}
            for arm in parts:
                if arm.id in held_back:
                    self._enter("spike_carried", {"arm": arm.id, "with": composed.id})
                    carried.append(arm)
        entrants = [composed, *carried]
        self._verify()
        self._enter("full", {"epoch": epoch, "arms": len(entrants)})
        staged = await self._stage(entrants, full, trials, epoch, "full")
        self._stop_if_cut(entrants, staged)
        return entrants, staged

    def _judged(self, cells: Sequence[CaseResult]) -> list[CaseResult]:
        """``cells`` as a proposer may see them: without the judge's reasons when the climb
        says so (`Climb.judge_reasons`)."""
        if self._climb.judge_reasons:
            return list(cells)
        return [
            r.model_copy(
                update={"criteria": tuple(c.model_copy(update={"reason": ""}) for c in r.criteria)}
            )
            for r in cells
        ]

    def _search_cells(self) -> list[CaseResult]:
        """Every recorded cell a proposer may see: none of the held-out set."""
        held_out = {case.id for case in self._cases("held_out")}
        return self._judged([r for r in self._ledger.case_results() if r.case_id not in held_out])

    async def _reflect(
        self,
        epoch: int,
        parent: Arm,
        arms: Sequence[Arm],
        scored: Mapping[str, Attempt],
        winner_id: str | None,
        noise_reading: float | None,
    ) -> None:
        """One reflect call over the recorded epoch, or the record of the one already made:
        a recorded reflect is never made again. Its record and its ledger row are written
        once; selection never reads them."""
        assert isinstance(self._proposer, Reflector)
        arm_ids = tuple(arm.id for arm in arms)
        record = next((r for r in self._ledger.lessons() if r.epoch == epoch), None)
        if record is None:
            self._enter("reflect", {"epoch": epoch, "arms": len(arms)})
            workcopy = self._sandbox.open(
                Path(self._variants[parent.id].root),
                self._climb.surface,
                (),
                [row for row in self._ledger.rows() if row.stage != "finalise"],
                self._search_cells(),
                arms,
                {"epoch.md": _epoch_note(epoch, parent.id, arms, scored, winner_id)},
                may_be_empty=self._creatable,
            )
            try:
                brief = ReflectBrief(
                    climb_id=self._climb.id,
                    epoch=epoch,
                    parent_id=parent.id,
                    arm_ids=arm_ids,
                    winner_id=winner_id,
                    noise_reading=noise_reading,
                )
                call = await self._runner.reflect(self._proposer, Path(workcopy.root), brief)
            finally:
                self._sandbox.close(workcopy)
            record = self._lesson_record(epoch, arm_ids, winner_id, call)
            self._ledger.add_lesson(record)
            self._ledger.journal("close", Reservation(key=reflect_key(epoch), amount=call.cost_usd))
            if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
                raise BudgetExhausted(
                    f"the spend cap was passed by the epoch {epoch} reflect call: "
                    f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
                )
        lesson = (
            "no lesson"
            if record.lesson is None
            else f"lesson refused: {record.refused}"
            if record.refused
            else f"a lesson from {record.lesson.arm_id}"
        )
        self._ledger.record(
            LedgerRow(
                arm_id=f"{self._climb.arm_head(epoch)}-reflector",
                parent_id=parent.id,
                kind="proposer",
                epoch=epoch,
                stage="reflect",
                status="crashed" if record.error else "proposed",
                reason=record.error or "",
                changes=f"{len(record.readings)} part reading(s); {lesson}",
                fingerprint="",
                cost_usd=record.cost_usd,
            )
        )

    def _lesson_record(
        self, epoch: int, arm_ids: tuple[str, ...], winner_id: str | None, call: ReflectCall
    ) -> LessonRecord:
        """The reflect call as recorded: readings of the epoch's arms only, and its lesson
        refused unless its arm is one of them and every cell it cites is a recorded search
        cell."""
        record = LessonRecord(
            epoch=epoch,
            arm_ids=arm_ids,
            winner_id=winner_id,
            cost_usd=call.cost_usd,
            error=call.error,
        )
        reflection = call.reflection
        if reflection is None:
            return record
        lesson = reflection.lesson
        refused = ""
        if lesson is not None:
            recorded = {c.key: c for c in self._ledger.case_results()}
            held_out = {case.id for case in self._cases("held_out")}
            stray = [
                f"{ref.arm_id} {ref.case_id}#{ref.trial}"
                for ref in lesson.evidence
                if ref.key not in recorded
                or ref.case_id in held_out
                or recorded[ref.key].split == "held_out"
            ]
            if lesson.arm_id not in arm_ids:
                refused = f"its arm {lesson.arm_id} is not one of the epoch's arms"
            elif stray:
                refused = (
                    "its evidence names a cell that is not a recorded search cell: "
                    + ", ".join(stray)
                )
        return record.model_copy(
            update={
                "readings": tuple(r for r in reflection.readings if r.arm_id in arm_ids),
                "lesson": lesson,
                "refused": refused,
            }
        )

    async def _build(self, arm: Arm, epoch: int) -> None:
        base = (
            Path(self._climb.surface.root)
            if arm.kind == "base" or arm.parent_id is None
            else Path(self._variants[arm.parent_id].root)
        )
        self._variants[arm.id] = await self._target.build(
            base, arm, self._ledger.variant_dir(arm.id)
        )
        self._built[arm.id] = (arm, epoch)

    async def _stage(
        self,
        arms: Sequence[Arm],
        cases: Sequence[Case],
        trials: Sequence[int],
        epoch: int,
        stage: Stage,
        runner: Runner | None = None,
    ) -> dict[str, Attempt]:
        cells = [
            Cell(variant=self._variants[arm.id], case=case, trial=trial)
            for arm in arms
            for case in cases
            for trial in trials
        ]
        batch = await (runner or self._runner).run(cells)
        if batch.paused:
            raise ClimbPaused(
                f"paused during the {_named(stage)}: "
                + (
                    batch.pause_reason
                    or f"this run was limited to {self._max_new_cells} new cell(s)"
                )
            )
        over_cap = (
            f"the spend cap was passed during the {_named(stage)}: "
            f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
            if batch.over_cap
            else ""
        )
        attempts: dict[str, Attempt] = {}
        for arm in arms:
            keys = [cell.key for cell in cells if cell.key[0] == arm.id]
            results = tuple(batch.results[key] for key in keys if key in batch.results)
            status: AttemptStatus = "scored"
            reason = ""
            if over_cap:
                status, reason = "stopped", over_cap
            elif len(results) < len(keys):
                bound = "wall-time bound (max_wall_s)" if batch.wall_refused else "spend cap"
                status, reason = "stopped", f"the {bound} was reached during the {_named(stage)}"
            else:
                status, reason = cells_status(results, self._climb.max_inconclusive_share)
            attempts[arm.id] = Attempt(
                arm_id=arm.id,
                epoch=epoch,
                stage=stage,
                status=status,
                case_results=results,
                # Read on the climb's own route only: routes are never averaged together.
                mean_reward=aggregate_reward(
                    on_route(results, self._climb.route), self._climb.aggregate
                ),
                cost_usd=epoch_usd(sum(r.cost_usd for r in results)),
                reason=reason,
            )
        return attempts

    def _base_spike_reward(self, pool: Pool, parent_id: str, spike: Sequence[Case]) -> float | None:
        """What an arm has to beat on the spike run when the climb says it must beat the
        base there: its parent's mean reward on the same cases, over every trial it has (the
        parent is the incumbent unless the topology draws another)."""
        if not self._climb.spike_gate_over_incumbent:
            return None
        ids = {case.id for case in spike}
        base = pool.attempt(parent_id)
        return aggregate_reward(
            [r for r in on_route(base.case_results, self._climb.route) if r.case_id in ids],
            self._climb.aggregate,
        )

    def _gated(self, attempt: Attempt, to_beat: float | None = None) -> Attempt:
        """The spike run's verdict on an attempt whose cells all ran."""
        if attempt.status != "scored":
            return attempt
        failed = sorted(
            {
                f"{r.case_id}:{name}"
                for r in attempt.case_results
                for name, ok in r.gates.items()
                if not ok
            }
        )
        gate = self._climb.spike_gate
        if failed:
            reason = f"hard gate failed: {', '.join(failed)}"
        elif attempt.mean_reward is None or attempt.mean_reward < gate:
            reason = f"spike-run reward {attempt.mean_reward} is below the gate {gate:g}"
        elif to_beat is not None and attempt.mean_reward <= to_beat + _EPSILON:
            reason = (
                f"{_NOT_OVER_BASE}spike-run reward {attempt.mean_reward:.4f} against the "
                f"base's {to_beat:.4f} on the same cases"
            )
        else:
            return attempt
        return attempt.model_copy(update={"status": "gated", "reason": reason})

    def _carried(self, verdicts: Mapping[str, Attempt]) -> dict[str, str]:
        """Arm id to the arm that carries it: arms that did not beat the base on the spike
        stage and go to the full run all the same, because an arm that names their slot
        (`Climb.spike_carries`) passed. An arm a hard gate or the declared gate stopped, or
        one that was not scored, is never carried."""
        slots = {arm_id.partition("-")[2]: arm_id for arm_id in verdicts}
        carried: dict[str, str] = {}
        for slot, names in self._climb.spike_carries.items():
            carrier = slots.get(slot)
            if carrier is None or verdicts[carrier].status != "scored":
                continue
            for name in names:
                arm_id = slots.get(name)
                if arm_id is None or arm_id in carried:
                    continue
                attempt = verdicts[arm_id]
                if attempt.status == "gated" and attempt.reason.startswith(_NOT_OVER_BASE):
                    carried[arm_id] = carrier
        return carried

    def _stop_if_cut(self, arms: Sequence[Arm], attempts: Mapping[str, Attempt]) -> None:
        """When the cap cut a stage short, every arm in it is recorded as stopped."""
        cut = [attempts[arm.id] for arm in arms if attempts[arm.id].status == "stopped"]
        if not cut:
            return
        for arm in arms:
            attempt = attempts[arm.id]
            self._record(
                arm, attempt.model_copy(update={"status": "stopped", "reason": cut[0].reason})
            )
        raise BudgetExhausted(cut[0].reason)

    def _abandon(self, reason: str) -> None:
        """One row for every arm the climb ended on before it reached a stage: built and
        never run, or proposed and never checked."""
        recorded = {row.arm_id for row in self._ledger.rows() if row.stage != "finalise"}
        for arm, epoch in self._built.values():
            if arm.id not in recorded:
                recorded.add(arm.id)
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, epoch=epoch, stage="build", status="abandoned", reason=reason
                    ),
                )
        state = self._ledger.load_state()
        written = [(p.epoch, p.arm_ids) for p in state.proposals]
        written += [(c.epoch, c.arm_ids) for c in state.compositions]
        for epoch, arm_ids in written:
            for arm_id in arm_ids:
                if arm_id not in recorded:
                    self._record(
                        self._ledger.load_arm(arm_id),
                        Attempt(
                            arm_id=arm_id,
                            epoch=epoch,
                            stage="check",
                            status="abandoned",
                            reason=reason,
                        ),
                    )

    def _record(self, arm: Arm, attempt: Attempt, *, selected: bool = False) -> None:
        results = attempt.case_results
        verdicts = [c.verdict for r in results for c in r.criteria]
        self._ledger.record(
            LedgerRow(
                arm_id=arm.id,
                parent_id=arm.parent_id,
                kind=arm.kind,
                epoch=attempt.epoch,
                stage=attempt.stage,
                status=attempt.status,
                reason=attempt.reason,
                changes=arm.manifest.changes if arm.manifest else "",
                provenance=arm.manifest.provenance if arm.manifest else "",
                fingerprint=arm.fingerprint,
                changed_paths=arm.changed_paths,
                checks=self._variants[arm.id].handle.get("checks", "")
                if arm.id in self._variants
                else "",
                cells=len(results),
                mean_reward=attempt.mean_reward,
                criteria_passed=sum(1 for v in verdicts if v == "pass"),
                criteria_total=len(verdicts),
                cost_usd=attempt.cost_usd,
                wall_time_s=epoch_usd(sum(r.wall_time_s for r in results)),
                selected=selected,
                origin=arm.origin,
            )
        )

    def _save(self, **fields: object) -> None:
        self._ledger.save_state(self._ledger.load_state().model_copy(update=fields))


def _cases_of(climb: Climb, benchmark: BenchmarkAdapter, split: Split) -> tuple[Case, ...]:
    """The split's cases the climb runs: those it names (all, when it names none), less the
    quarantined."""
    wanted = set(climb.case_ids)
    return tuple(
        case
        for case in benchmark.cases(split)
        if (not wanted or case.id in wanted) and case.id not in climb.quarantine
    )


def epoch_usd(value: float) -> float:
    return round(value, 6)


def _not_over_base(arm: Arm, attempt: Attempt) -> bool:
    """A candidate the spike run stopped only for not beating the base there."""
    return (
        arm.kind == "candidate"
        and attempt.status == "gated"
        and attempt.reason.startswith(_NOT_OVER_BASE)
    )


def _arms_note(
    head: Sequence[str],
    arms: Sequence[Arm],
    attempts: Mapping[str, Attempt],
    winner_id: str | None,
) -> str:
    """A feedback note on some arms: each with its latest stage, its score there and the
    change its proposer described."""
    lines = [*head, ""]
    for arm in arms:
        attempt = attempts[arm.id]
        mean = "no score" if attempt.mean_reward is None else f"{attempt.mean_reward:.4f}"
        change = " ".join(arm.manifest.changes.split()) if arm.manifest else ""
        kept = ", kept" if arm.id == winner_id else ""
        lines.append(
            f"- {arm.id}: {attempt.status}, {attempt.stage}-stage score {mean}{kept}: {change}"
        )
    return "\n".join(lines) + "\n"


def _epoch_note(
    epoch: int,
    parent_id: str,
    arms: Sequence[Arm],
    scored: Mapping[str, Attempt],
    winner_id: str | None,
) -> str:
    """``feedback/epoch.md`` for a reflect call: the epoch's arms, each with its full-stage
    score and the change its proposer described."""
    return _arms_note(
        [
            f"# Epoch {epoch}",
            "",
            f"Proposed from {parent_id}; the epoch kept {winner_id or 'no arm'}.",
        ],
        arms,
        scored,
        winner_id,
    )
