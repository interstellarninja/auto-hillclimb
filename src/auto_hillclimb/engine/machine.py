"""The climb state machine.

    declare ─▶ baseline ─▶ ┌─ propose ─▶ check ─▶ build ─▶ cheap ─▶ full ─▶ select ─▶ record ─┐
                           └──────────────── next round, while rounds remain ◀────────────────┘
                                                                                  │
                                                       finalise (held-out set, once) ─▶ terminal

A run is a replay: the machine always walks from the start, and three things on disk make
finished work free. A recorded cell is never run again (the runner), a recorded proposal is
never asked for again (the state), and an attempt's row is written once (the ledger). So an
interrupted climb and an uninterrupted one write the same ledger.

Every exit from a gate is one ledger row: refused at check, crashed at build, gated at the
cheap stage, crashed or timed out at a stage, scored at record, stopped by the cap, and
abandoned when the climb ended before the arm reached a stage.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from auto_hillclimb.core.aggregate import aggregate_reward, case_disagreement, cells_status
from auto_hillclimb.core.carry import carry_verdict, overall_verdict
from auto_hillclimb.core.errors import (
    ArmRefused,
    AutoHillclimbError,
    BaselineFailed,
    BudgetExhausted,
    ClimbDrift,
    ClimbPaused,
    ClimbRefused,
    TargetError,
)
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    LedgerStore,
    Meter,
    Preflight,
    Proposer,
    Sandbox,
    SearchStrategy,
    SpendGate,
    TargetAdapter,
)
from auto_hillclimb.core.reward import Reward, get_reward
from auto_hillclimb.core.routing import (
    render_slices,
    render_slot_aims,
    rollout_records,
    route_failures,
    slice_failures,
    undecided,
)
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.thresholds import held_out_verdict
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    PROPOSER_KEY,
    Arm,
    Attempt,
    AttemptStatus,
    CarryResult,
    CaseResult,
    ClassificationRecord,
    Climb,
    ClimbState,
    FailureRoute,
    LedgerRow,
    Pool,
    ProposalRecord,
    ProposerBrief,
    QueueEntry,
    Reservation,
    RoundPlan,
    Split,
    Stage,
    Terminal,
    Variant,
    arm_fingerprint,
)
from auto_hillclimb.engine.checks import (
    check_arm,
    control_arm,
    scorer_identity,
    surface_hash,
    verify_frozen,
)
from auto_hillclimb.engine.runner import Cell, Runner, classifier_key

__all__ = ["ClimbMachine", "case_groups"]

_EPSILON = 1e-9
#: Opens the reason of an arm the cheap stage stopped only because it did not beat the base.
_NOT_OVER_BASE = "not over the base: "


def case_groups(
    benchmark: BenchmarkAdapter, key: str, skip: Collection[str] = ()
) -> dict[str, str]:
    """Case id to its group: the value of ``key`` in each case's metadata, over every split,
    leaving out the cases in ``skip`` (quarantined). A case without one is refused: a climb
    that groups by a key groups every case."""
    groups: dict[str, str] = {}
    splits: tuple[Split, ...] = ("cheap", "full", "held_out")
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
        last_round: int | None = None,
        classifier: FailureClassifier | None = None,
        carry_targets: Mapping[str, TargetAdapter] | None = None,
    ) -> None:
        """
        Args:
            review: Pause, with no terminal, once a round's arms are checked and built and
                before any of them is run, so the owner can read the diffs first.
            owner_refusals: Arm id to reason: arms the owner refuses after that reading. They
                are kept in the state, so a later run refuses them too.
            last_round: End the climb after this round though more were declared.
            classifier: The failure classifier the climb's routing declares, if it does.
            carry_targets: Carry-over model label to the target built for that model.
        """
        self._classifier = classifier
        self._carry_targets = dict(carry_targets or {})
        #: Carry-over variants, each closed by the target that built it.
        self._carry_variants: list[tuple[TargetAdapter, Variant]] = []
        self._max_new_cells = max_new_cells
        self._review = review
        self._owner_refusals = dict(owner_refusals or {})
        self._last_round = last_round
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
        #: Every arm this process built, with its round: what `_abandon` may have to record.
        self._built: dict[str, tuple[Arm, int]] = {}
        #: Feedback notes for the next proposer call (``slices.md``, ``slots.md``), set by
        #: `_route`.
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
                reason="a winner cleared the noise reading"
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
        starts and checked on every resume. A run directory that began before the hash was
        recorded keeps the old constant and is not checked."""
        measured = surface_hash(self._climb.surface)
        if state.base_hash is None:
            started = any(
                c.arm_id in (BASE_ARM_ID, BASE_REPEAT_ARM_ID) for c in self._ledger.case_results()
            )
            if started:
                return arm_fingerprint(None, ())
            self._save(base_hash=measured)
            return measured
        if measured != state.base_hash:
            raise ClimbDrift(
                "the base's surface changed since the climb began: its files hash to "
                f"{measured[:12]}, the climb began on {state.base_hash[:12]}; start a new climb "
                "on the new base"
            )
        return state.base_hash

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
        )

    def _declare(self, reward: Reward) -> Climb:
        given = self._given
        if self._target.surface() != given.surface:
            raise ClimbRefused("the declared surface is not the surface the target exposes")
        known = {case.id for split in ("full", "held_out") for case in self._benchmark.cases(split)}
        unknown = sorted(set(given.case_ids) - known)
        if unknown:
            raise ClimbRefused(f"the benchmark has no case named: {', '.join(unknown)}")
        every = known | {case.id for case in self._benchmark.cases("cheap")}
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
        declared = self._ledger.declare(
            given,
            benchmark_hash=self._benchmark.content_hash(),
            scorer_hash=scorer_identity(self._benchmark, reward),
        )
        self._ledger.event("declare", {"climb": declared.id})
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
        wanted = set(self._climb.case_ids)
        return tuple(
            case
            for case in self._benchmark.cases(split)
            if (not wanted or case.id in wanted) and case.id not in self._climb.quarantine
        )

    def _leader(self) -> str | None:
        base_id = self._ledger.load_state().base_id
        return None if base_id == BASE_ARM_ID else base_id

    def _enter(self, state: str, detail: Mapping[str, JsonValue] | None = None) -> None:
        self._ledger.event(state, detail)

    def _verify(self) -> None:
        verify_frozen(self._climb, self._benchmark, self._reward)

    async def _walk(self) -> str | None:
        climb = self._climb
        full, cheap, held_out = self._cases("full"), self._cases("cheap"), self._cases("held_out")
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
        noise_floor: float | None = None
        if climb.noise_reading == "repeat":
            noise_floor = case_disagreement(
                baseline[BASE_ARM_ID].case_results,
                baseline[BASE_REPEAT_ARM_ID].case_results,
                climb.aggregate,
            )
            assert noise_floor is not None
            self._save(noise_floor=noise_floor)
        self._enter("noise", {"noise_floor": noise_floor})
        unbound = self._unbound([r for a in baseline.values() for r in a.case_results])
        if unbound:
            self._no_winner = unbound
            self._enter("unbound", {"fact": climb.binds.fact if climb.binds else ""})
            return None

        pool = Pool(base_id=BASE_ARM_ID, arms=(base,), attempts=(baseline[BASE_ARM_ID],))
        rounds = climb.budget.max_rounds
        if self._last_round is not None and self._last_round < rounds:
            rounds = max(self._last_round, 0)
            self._enter("rounds_cut", {"last_round": rounds, "declared": climb.budget.max_rounds})
        for round in range(1, rounds + 1):
            pool = await self._round(pool, round, cheap, full, trials, noise_floor)

        self._enter("finalise")
        winner_id = None if pool.base_id == BASE_ARM_ID else pool.base_id
        if held_out:
            self._verify()
            finalists = (base,) if winner_id is None else (base, pool.arm(winner_id))
            final = await self._stage(
                finalists, held_out, trials, climb.budget.max_rounds, "finalise"
            )
            self._stop_if_cut(finalists, final)
            for arm in finalists:
                self._record(arm, final[arm.id])
            self._save(held_out={arm.id: final[arm.id].mean_reward for arm in finalists})
            if winner_id is not None:
                winner_id = self._confirmed(winner_id, final)
        if climb.failure_routing is not None:
            home = [c for c in self._ledger.case_results() if "@" not in c.arm_id]
            await self._route(home, rounds, "finalise")
        if winner_id is not None and climb.carry_over is not None:
            await self._carry(winner_id, noise_floor)
        return winner_id

    async def _carry(self, winner_id: str, noise_floor: float | None) -> None:
        """Run base and winner again on each carry-over model and record a verdict per model
        (`core.carry`). The cap running out here ends the stage, not the climb: the winner
        was kept before it, and the models not reached are reported as not measured."""
        carry = self._climb.carry_over
        assert carry is not None
        cases = self._cases(carry.split) or self._cases("full")
        trials = tuple(range(self._climb.budget.trials))
        round = self._climb.budget.max_rounds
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
                    (base, won), cases, trials, round, "carry_over", self._make_runner(target)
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
                    noise_floor,
                    f"not scored on every cell: {unscored}" if unscored else "",
                )
            )
        self._save(carry_over=tuple(results))
        verdict, why = overall_verdict(results)
        self._enter("carried", {"verdict": verdict, "why": why})

    async def _route(
        self, cells: Sequence[CaseResult], round: int, stage: Literal["propose", "finalise"]
    ) -> set[str]:
        """Route the failed cases among ``cells`` (`core.routing`), queue every one not routed
        to the harness, export the training candidates' cells, and return the cases routed
        away from the proposer."""
        routing = self._climb.failure_routing
        assert routing is not None
        classified: dict[str, FailureRoute] = {}
        if self._classifier is not None:
            for case_id in undecided(cells, routing):
                said = await self._classify(case_id, cells, round, stage)
                if said is not None:
                    classified[case_id] = said
        routed = route_failures(cells, routing, classified)
        if stage == "propose" and routing.slice_by:
            metadata = {
                case.id: case.metadata
                for split in ("cheap", "full", "held_out")
                for case in self._benchmark.cases(split)
            }
            slices = slice_failures(routed, cells, metadata, routing.slice_by)
            self._notes = {"slices.md": render_slices(slices)} if slices else {}
            if slices and routing.slots_from == "slices" and self._slots:
                self._notes["slots.md"] = render_slot_aims(slices, self._slots)
        for case in routed:
            if case.route != "harness":
                self._ledger.queue(QueueEntry(**case.model_dump(), round=round, stage=stage))
        train = {r.case_id: r.signal for r in routed if r.route == "train"}
        if train:
            prompts = {
                case.id: case.prompt
                for split in ("cheap", "full", "held_out")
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
        self._enter("routed", {"round": round, "stage": stage, **counts})
        return {r.case_id for r in routed if r.route != "harness"}

    async def _classify(
        self,
        case_id: str,
        cells: Sequence[CaseResult],
        round: int,
        stage: Literal["propose", "finalise"],
    ) -> FailureRoute | None:
        """One classifier call through the gate, or the answer already recorded for this
        case, round and stage: a recorded call is never made again."""
        assert self._classifier is not None
        state = self._ledger.load_state()
        for done in state.classifications:
            if (done.round, done.stage, done.case_id) == (round, stage, case_id):
                return done.route
        call = await self._runner.classify(
            self._classifier,
            classifier_key(round, stage, case_id),
            case_id,
            [c for c in cells if c.case_id == case_id and c.status == "scored"],
        )
        record = ClassificationRecord(
            round=round,
            stage=stage,
            case_id=case_id,
            route=call.route,
            cost_usd=call.cost_usd,
            error=call.error,
        )
        self._save(classifications=(*state.classifications, record))
        self._ledger.journal(
            "close", Reservation(key=classifier_key(round, stage, case_id), amount=call.cost_usd)
        )
        if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
            raise BudgetExhausted(
                f"the spend cap was passed by a round {round} classifier call: "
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
            "no round was run"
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

    async def _round(
        self,
        pool: Pool,
        round: int,
        cheap: Sequence[Case],
        full: Sequence[Case],
        trials: Sequence[int],
        noise_floor: float | None,
    ) -> Pool:
        surface = self._climb.surface
        plan = self._strategy.plan(pool, round)
        parent = pool.arm(plan.parent_id)
        proposed = await self._propose(plan, parent, noise_floor)

        self._enter("check", {"round": round, "arms": len(proposed)})
        accepted: list[Arm] = []
        refusals = self._ledger.load_state().owner_refusals
        for arm in proposed:
            reason = check_arm(surface, arm)
            if reason is None and arm.id in refusals:
                reason = f"refused by the owner on reading the diff: {refusals[arm.id]}"
            if reason is None:
                accepted.append(arm)
            else:
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, round=round, stage="check", status="refused", reason=reason
                    ),
                )
        if not accepted:
            return pool
        entrants = list(accepted)
        if plan.control:
            control = control_arm(parent, round)
            self._ledger.save_arm(control)
            entrants.insert(0, control)

        self._enter("build", {"round": round, "arms": len(entrants)})
        runnable: list[Arm] = []
        for arm in entrants:
            try:
                await self._build(arm, round)
            except ArmRefused as exc:
                # The target's own check of the built arm: a refusal, like the engine's.
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, round=round, stage="check", status="refused", reason=str(exc)
                    ),
                )
            except Exception as exc:
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id,
                        round=round,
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
                    f"paused for review after round {round}'s check: "
                    f"{len(runnable)} arm(s) built and not yet run ("
                    + ", ".join(arm.id for arm in runnable)
                    + "); their diffs are under arms/"
                )

        survivors = runnable
        if cheap and runnable:
            self._verify()
            self._enter("cheap", {"round": round, "arms": len(runnable)})
            sampled = await self._stage(runnable, cheap, (0,), round, "cheap")
            self._stop_if_cut(runnable, sampled)
            to_beat = self._base_cheap_reward(pool, cheap)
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
                    self._enter("cheap_carried", {"arm": arm.id, "with": carried[arm.id]})
                    attempt = sampled[arm.id]
                if attempt.status == "scored":
                    survivors.append(arm)
                else:
                    self._record(arm, attempt)
        if not survivors:
            return pool

        self._verify()
        self._enter("full", {"round": round, "arms": len(survivors)})
        scored = await self._stage(survivors, full, trials, round, "full")
        self._stop_if_cut(survivors, scored)

        self._enter("select", {"round": round})
        entered = Pool(base_id=pool.base_id, arms=(*pool.arms, *survivors), attempts=pool.attempts)
        attempts = tuple(scored[arm.id] for arm in survivors)
        selection = self._strategy.select(entered, attempts, noise_floor)

        self._enter("record", {"round": round, "winner": selection.winner_id})
        for arm in survivors:
            self._record(arm, scored[arm.id], selected=arm.id == selection.winner_id)
        state = self._ledger.load_state()
        base_id = selection.winner_id or pool.base_id
        if all(s.round != round for s in state.selections):
            self._save(selections=(*state.selections, selection), base_id=base_id)
        return Pool(base_id=base_id, arms=entered.arms, attempts=(*pool.attempts, *attempts))

    async def _propose(
        self, plan: RoundPlan, parent: Arm, noise_floor: float | None
    ) -> tuple[Arm, ...]:
        state = self._ledger.load_state()
        record = next((p for p in state.proposals if p.round == plan.round), None)
        if record is None:
            self._enter("propose", {"round": plan.round, "parent": parent.id})
            slots = tuple(f"a{i}" for i in range(1, plan.arms + 1))
            held_out = {case.id for case in self._cases("held_out")}
            shown = [r for r in self._ledger.case_results() if r.case_id not in held_out]
            self._notes = {}
            self._slots = slots
            if self._climb.failure_routing is not None:
                away = await self._route(shown, plan.round, "propose")
                shown = [r for r in shown if r.case_id not in away]
            if not self._climb.judge_reasons:
                shown = [
                    r.model_copy(
                        update={
                            "criteria": tuple(
                                c.model_copy(update={"reason": ""}) for c in r.criteria
                            )
                        }
                    )
                    for r in shown
                ]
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
            )
            session: Path | None = None
            try:
                brief = ProposerBrief(
                    climb_id=self._climb.id,
                    round=plan.round,
                    parent_id=parent.id,
                    slots=slots,
                    reward_id=self._climb.reward_id,
                    noise_floor=noise_floor,
                    max_files_changed=self._climb.surface.max_files_changed,
                    include=self._climb.surface.include,
                )
                call = await self._runner.propose(
                    self._proposer, Path(workcopy.root), brief, plan.arms
                )
                arms: Sequence[Arm] = ()
                if call.result is not None:
                    ids = {slot: f"r{plan.round}-{slot}" for slot in slots}
                    arms = self._sandbox.collect(workcopy, parent, ids)
                    if call.result.session_path is not None:
                        session = Path(call.result.session_path)
                for arm in arms:
                    self._ledger.save_arm(arm)
                self._ledger.save_session(plan.round, [arm.id for arm in arms], session)
            finally:
                self._sandbox.close(workcopy)
            record = ProposalRecord(
                round=plan.round,
                parent_id=parent.id,
                arm_ids=tuple(arm.id for arm in arms),
                cost_usd=call.cost_usd,
                error=call.error,
            )
            self._save(proposals=(*state.proposals, record))
            self._ledger.journal(
                "close",
                Reservation(key=(PROPOSER_KEY, f"round-{plan.round}", 0), amount=record.cost_usd),
            )
            if self._gate.spent_usd > self._gate.cap_usd + _EPSILON:
                raise BudgetExhausted(
                    f"the spend cap was passed by the round {plan.round} proposer call: "
                    f"spent {self._gate.spent_usd:.4f} of {self._gate.cap_usd:.4f} USD"
                )
        self._ledger.record(
            LedgerRow(
                arm_id=f"r{plan.round}-{PROPOSER_KEY}",
                parent_id=record.parent_id,
                kind="proposer",
                round=plan.round,
                stage="propose",
                status="crashed" if record.error else "proposed",
                reason=record.error or "",
                changes=f"{len(record.arm_ids)} arm(s) proposed",
                fingerprint="",
                cost_usd=record.cost_usd,
            )
        )
        return tuple(self._ledger.load_arm(arm_id) for arm_id in record.arm_ids)

    async def _build(self, arm: Arm, round: int) -> None:
        base = (
            Path(self._climb.surface.root)
            if arm.kind == "base" or arm.parent_id is None
            else Path(self._variants[arm.parent_id].root)
        )
        self._variants[arm.id] = await self._target.build(
            base, arm, self._ledger.variant_dir(arm.id)
        )
        self._built[arm.id] = (arm, round)

    async def _stage(
        self,
        arms: Sequence[Arm],
        cases: Sequence[Case],
        trials: Sequence[int],
        round: int,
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
                f"paused during the {stage} stage: this run was limited to "
                f"{self._max_new_cells} new cell(s)"
            )
        over_cap = (
            f"the spend cap was passed during the {stage} stage: "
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
                status, reason = "stopped", f"the spend cap was reached during the {stage} stage"
            else:
                status, reason = cells_status(results, self._climb.max_inconclusive_share)
            attempts[arm.id] = Attempt(
                arm_id=arm.id,
                round=round,
                stage=stage,
                status=status,
                case_results=results,
                mean_reward=aggregate_reward(results, self._climb.aggregate),
                cost_usd=round_usd(sum(r.cost_usd for r in results)),
                reason=reason,
            )
        return attempts

    def _base_cheap_reward(self, pool: Pool, cheap: Sequence[Case]) -> float | None:
        """What an arm has to beat on the cheap stage when the climb says it must beat the
        base there: the base's mean reward on the same cases, over every trial it has."""
        if not self._climb.cheap_gate_over_base:
            return None
        ids = {case.id for case in cheap}
        base = pool.attempt(pool.base_id)
        return aggregate_reward(
            [r for r in base.case_results if r.case_id in ids], self._climb.aggregate
        )

    def _gated(self, attempt: Attempt, to_beat: float | None = None) -> Attempt:
        """The cheap stage's verdict on an attempt whose cells all ran."""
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
        gate = self._climb.cheap_gate
        if failed:
            reason = f"hard gate failed: {', '.join(failed)}"
        elif attempt.mean_reward is None or attempt.mean_reward < gate:
            reason = f"cheap-stage reward {attempt.mean_reward} is below the gate {gate:g}"
        elif to_beat is not None and attempt.mean_reward <= to_beat + _EPSILON:
            reason = (
                f"{_NOT_OVER_BASE}cheap-stage reward {attempt.mean_reward:.4f} against the "
                f"base's {to_beat:.4f} on the same cases"
            )
        else:
            return attempt
        return attempt.model_copy(update={"status": "gated", "reason": reason})

    def _carried(self, verdicts: Mapping[str, Attempt]) -> dict[str, str]:
        """Arm id to the arm that carries it: arms that did not beat the base on the cheap
        stage and go to the full stage all the same, because an arm that names their slot
        (`Climb.cheap_carries`) passed. An arm a hard gate or the declared gate stopped, or
        one that was not scored, is never carried."""
        slots = {arm_id.partition("-")[2]: arm_id for arm_id in verdicts}
        carried: dict[str, str] = {}
        for slot, names in self._climb.cheap_carries.items():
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
        for arm, round in self._built.values():
            if arm.id not in recorded:
                recorded.add(arm.id)
                self._record(
                    arm,
                    Attempt(
                        arm_id=arm.id, round=round, stage="build", status="abandoned", reason=reason
                    ),
                )
        for proposal in self._ledger.load_state().proposals:
            for arm_id in proposal.arm_ids:
                if arm_id not in recorded:
                    self._record(
                        self._ledger.load_arm(arm_id),
                        Attempt(
                            arm_id=arm_id,
                            round=proposal.round,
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
                round=attempt.round,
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
                wall_time_s=round_usd(sum(r.wall_time_s for r in results)),
                selected=selected,
            )
        )

    def _save(self, **fields: object) -> None:
        self._ledger.save_state(self._ledger.load_state().model_copy(update=fields))


def round_usd(value: float) -> float:
    return round(value, 6)
