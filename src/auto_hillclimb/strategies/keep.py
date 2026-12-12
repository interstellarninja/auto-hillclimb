"""The keep rule every topology applies: which of an epoch's arms, if any, replaces the incumbent.

    incumbent ── an epoch's arms ──▶ standing of each against the incumbent
                                        │
       kept = best eligible arm whose lead over the incumbent exceeds the noise reading and is
              at least the declared minimum effect, each bar raised by the verifier's margin
              (and, by the climb's win rule, reaches its thresholds); else none

A candidate is eligible when every one of its cells was scored, no hard gate failed, no hard
threshold was missed and, when the climb groups its cases, no group scores below the
incumbent's on that group. Ties go to the cheaper arm, then to the lower id. A climb that did
not measure its noise keeps nothing: a lead cannot be told from noise. An arm in a comparison
slot is scored and listed like any other and is never kept.

The rule reads only the attempts it is given, so a caller may hand it the cells of one route
or one group of cases and get that subset's lead.

With a ``route`` (the climb's own), cells on every other route are a floor: an arm whose score
on another route falls below the incumbent's there is not eligible (`core.routes`). The lead is
the attempt's own score, which the engine reads on the climb's route only.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from auto_hillclimb.core.aggregate import Aggregate, case_disagreement, group_scores
from auto_hillclimb.core.routes import floor_fell
from auto_hillclimb.core.thresholds import all_met, check_thresholds, hard_misses
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    ArmStanding,
    Attempt,
    CaseResult,
    Pool,
    Route,
    Selection,
    Threshold,
    WinRule,
)
from auto_hillclimb.strategies.stats import bootstrap_interval, mcnemar_exact, wilson_interval

__all__ = ["KeepRule"]


def _verdicts(results: Sequence[CaseResult]) -> dict[tuple[str, int, str], bool]:
    return {
        (result.case_id, result.trial, criterion.id): criterion.verdict == "pass"
        for result in results
        for criterion in result.criteria
    }


class KeepRule:
    def __init__(
        self,
        *,
        min_effect: float = 0.0,
        comparison_slots: Sequence[str] = (),
        resamples: int = 2000,
        confidence: float = 0.95,
        seed: int = 0,
        aggregate: Aggregate = "mean",
        groups: Mapping[str, str] | None = None,
        margin: float = 0.0,
        thresholds: Sequence[Threshold] = (),
        win_rule: WinRule = "beat_incumbent",
        route: Route | None = None,
    ) -> None:
        """``groups``: case id to group; an arm that scores below the incumbent on a group the
        two share is not eligible. ``margin``: what the verifier's class adds to the noise
        reading and to the minimum effect (`Climb.verifier_margin`). ``route``: the climb's
        own; cells on any other route are a floor. None: no floor is read."""
        self._route: Route | None = route
        self._margin = margin
        self._thresholds = tuple(thresholds)
        self._win_rule: WinRule = win_rule
        self._aggregate: Aggregate = aggregate
        self._groups = dict(groups or {})
        self._comparison = frozenset(comparison_slots)
        self._min_effect = min_effect
        self._resamples = resamples
        self._confidence = confidence
        self._seed = seed

    def comparison_only(self, arm_id: str) -> bool:
        """An arm is ``r<epoch>-<slot>``: whether its slot was declared comparison only."""
        return arm_id.partition("-")[2] in self._comparison

    def workable(self, pool: Pool, attempt: Attempt) -> bool:
        """Whether an arm may be a parent: scored with a score, not a control, not in a
        comparison slot, no hard gate failed and no hard threshold missed. Unlike eligibility it
        compares with no other arm, so it holds whichever arm is the incumbent."""
        arm = pool.arm(attempt.arm_id)
        if attempt.status != "scored" or attempt.mean_reward is None or arm.kind == "control":
            return False
        if self.comparison_only(attempt.arm_id):
            return False
        scored = [r for r in attempt.case_results if r.status == "scored"]
        if any(not ok for r in scored for ok in r.gates.values()):
            return False
        return not hard_misses(check_thresholds(self._thresholds, scored))

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        """The arm kept against ``pool.incumbent_id`` (the incumbent), or none. The noise reading
        was measured on the base; when the incumbent is another arm the selection says so, and
        gives the epoch's control against the incumbent beside it
        (`Selection.incumbent_noise`), without reading it."""
        selection = self._select(pool, attempts, noise_reading)
        if pool.incumbent_id == BASE_ARM_ID or noise_reading is None:
            return selection
        control = next(
            (a for a in attempts if pool.arm(a.arm_id).kind == "control" and a.status == "scored"),
            None,
        )
        reading = (
            None
            if control is None
            else case_disagreement(
                pool.attempt(pool.incumbent_id).case_results, control.case_results, self._aggregate
            )
        )
        beside = (
            f" ({control.arm_id} against {pool.incumbent_id}: {reading:.4f})"
            if (control is not None and reading is not None)
            else ""
        )
        return selection.model_copy(
            update={
                "incumbent_noise": reading,
                "reason": f"{selection.reason}; the noise reading was measured on "
                f"{BASE_ARM_ID}, not on {pool.incumbent_id}{beside}",
            }
        )

    def _select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        base = pool.attempt(pool.incumbent_id)
        base_mean = base.mean_reward
        base_verdicts = _verdicts(base.case_results)
        base_groups = group_scores(base.case_results, self._groups, self._aggregate)
        standings = tuple(
            self.standing(pool, attempt, base_mean, base_verdicts, base_groups, base.case_results)
            for attempt in attempts
        )
        cost = {attempt.arm_id: attempt.cost_usd for attempt in attempts}
        contenders = [
            s
            for s in standings
            if s.kind == "candidate"
            and s.eligible
            and not self.comparison_only(s.arm_id)
            and s.lead is not None
            and noise_reading is not None
        ]
        leaders = sorted(
            (
                s
                for s in contenders
                if noise_reading is not None
                and s.lead is not None
                and s.lead > noise_reading + self._margin
                and s.lead >= self._min_effect + self._margin
                and (self._win_rule == "beat_incumbent" or all_met(s.thresholds))
            ),
            key=lambda s: (-(s.lead or 0.0), cost[s.arm_id], s.arm_id),
        )
        epoch_number = attempts[0].epoch if attempts else 0
        raised = (
            f", each raised by the verifier margin {self._margin:.4f}" if self._margin > 0 else ""
        )
        if noise_reading is None:
            return Selection(
                epoch=epoch_number,
                prior_incumbent_id=pool.incumbent_id,
                winner_id=None,
                noise_reading=None,
                min_effect=self._min_effect,
                verifier_margin=self._margin,
                standings=standings,
                reason=(
                    "the noise reading was not measured (the base arm was scored once), so no "
                    f"lead over {pool.incumbent_id} can be told from noise and no arm is selected"
                ),
            )
        if self._win_rule == "reach_thresholds":
            return self._reach(pool, base, contenders, cost, noise_reading, epoch_number, standings)
        if not leaders:
            return Selection(
                epoch=epoch_number,
                prior_incumbent_id=pool.incumbent_id,
                winner_id=None,
                noise_reading=noise_reading,
                min_effect=self._min_effect,
                verifier_margin=self._margin,
                standings=standings,
                reason=(
                    f"no arm leads {pool.incumbent_id} by more than the noise reading "
                    f"{noise_reading:.4f} and by at least the minimum effect {self._min_effect:.4f}"
                    f"{raised}"
                    + (" and reaches every threshold" if self._win_rule == "both" else "")
                ),
            )
        winner = leaders[0]
        return Selection(
            epoch=epoch_number,
            prior_incumbent_id=pool.incumbent_id,
            winner_id=winner.arm_id,
            noise_reading=noise_reading,
            min_effect=self._min_effect,
            verifier_margin=self._margin,
            standings=standings,
            reason=(
                f"{winner.arm_id} leads {pool.incumbent_id} by {winner.lead:+.4f}, more than the "
                f"noise reading {noise_reading:.4f} and at least the minimum effect "
                f"{self._min_effect:.4f}{raised}"
                + (", and reaches every threshold" if self._win_rule == "both" else "")
            ),
        )

    def _reach(
        self,
        pool: Pool,
        base: Attempt,
        contenders: Sequence[ArmStanding],
        cost: Mapping[str, float],
        noise_reading: float,
        epoch_number: int,
        standings: tuple[ArmStanding, ...],
    ) -> Selection:
        """Win rule ``reach_thresholds``: the best arm that reaches every threshold the incumbent
        misses one of, and whose mean is not below the incumbent's by more than the noise
        reading."""
        selection = Selection(
            epoch=epoch_number,
            prior_incumbent_id=pool.incumbent_id,
            winner_id=None,
            noise_reading=noise_reading,
            min_effect=self._min_effect,
            verifier_margin=self._margin,
            standings=standings,
        )
        if all_met(check_thresholds(self._thresholds, base.case_results)):
            return selection.model_copy(
                update={
                    "reason": f"{pool.incumbent_id} already reaches every threshold, so no arm is "
                    "selected for reaching them"
                }
            )
        reached = sorted(
            (
                s
                for s in contenders
                if all_met(s.thresholds)
                and s.lead is not None
                and s.lead >= -(noise_reading + self._margin) - 1e-9
            ),
            key=lambda s: (-(s.mean_reward or 0.0), cost[s.arm_id], s.arm_id),
        )
        if not reached:
            return selection.model_copy(
                update={
                    "reason": f"no arm reaches every threshold without falling below "
                    f"{pool.incumbent_id} by more than the noise reading {noise_reading:.4f}"
                }
            )
        winner = reached[0]
        return selection.model_copy(
            update={
                "winner_id": winner.arm_id,
                "reason": f"{winner.arm_id} reaches every threshold {pool.incumbent_id} misses, "
                f"and its mean is not below {pool.incumbent_id}'s by more than the noise reading "
                f"{noise_reading:.4f}",
            }
        )

    def standing(
        self,
        pool: Pool,
        attempt: Attempt,
        base_mean: float | None,
        base_verdicts: dict[tuple[str, int, str], bool],
        base_groups: Mapping[str, float],
        base_cells: Sequence[CaseResult] = (),
    ) -> ArmStanding:
        """One arm against the incumbent, whose mean, criterion verdicts, group scores and
        cells (for the floor of the other routes) are given."""
        kind = pool.arm(attempt.arm_id).kind
        scored = [r for r in attempt.case_results if r.status == "scored"]
        failed_gates = sorted(
            {f"{r.case_id}:{name}" for r in scored for name, ok in r.gates.items() if not ok}
        )
        note = ""
        if attempt.status != "scored":
            note = f"not comparable: {attempt.status}"
        elif failed_gates:
            note = f"hard gate failed: {', '.join(failed_gates)}"
        else:
            groups = group_scores(scored, self._groups, self._aggregate)
            fell = [
                f"{name} {groups[name]:.3f} < {base_groups[name]:.3f}"
                for name in sorted(groups.keys() & base_groups.keys())
                if groups[name] < base_groups[name] - 1e-9
            ]
            if fell:
                note = f"a group regressed: {', '.join(fell)}"
            elif self._route is not None and (
                below := floor_fell(scored, base_cells, self._route, self._aggregate)
            ):
                note = f"a floor fell below the incumbent's: {', '.join(below)}"
        reached = check_thresholds(self._thresholds, scored)
        if not note and (missed := hard_misses(reached)):
            note = f"hard threshold missed: {missed}"
        verdicts = _verdicts(scored)
        passed = sum(verdicts.values())
        low, high = wilson_interval(passed, len(verdicts))
        clusters: dict[str, list[float]] = defaultdict(list)
        for result in scored:
            if result.reward is not None:
                clusters[result.case_id].append(result.reward)
        reward_low, reward_high = bootstrap_interval(
            clusters, resamples=self._resamples, confidence=self._confidence, seed=self._seed
        )
        shared = verdicts.keys() & base_verdicts.keys()
        lost = sum(1 for key in shared if base_verdicts[key] and not verdicts[key])
        gained = sum(1 for key in shared if verdicts[key] and not base_verdicts[key])
        mean = attempt.mean_reward
        eligible = not note
        if self.comparison_only(attempt.arm_id):
            note = "; ".join(filter(None, [note, "comparison only: never selected"]))
        return ArmStanding(
            arm_id=attempt.arm_id,
            kind=kind,
            eligible=eligible,
            mean_reward=mean,
            lead=None if mean is None or base_mean is None else mean - base_mean,
            reward_low=reward_low if clusters else None,
            reward_high=reward_high if clusters else None,
            criteria_passed=passed,
            criteria_total=len(verdicts),
            pass_rate_low=low,
            pass_rate_high=high,
            mcnemar_p=mcnemar_exact(lost, gained) if shared else None,
            note=note,
            thresholds=reached,
        )
