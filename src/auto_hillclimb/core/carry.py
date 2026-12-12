"""The carry-over stage's arithmetic: its cost before it runs, and its verdict after.

    estimate(model) = 2 arms x cases x trials x cell estimate(model)
    total           = sum over the declared models

``cases`` is the number of cases in the declared split, after the climb's case filter and its
quarantine. The cell estimate is the model's own when declared, else the climb's.

A model's verdict reads the winner's lead over the base there against the bar the winner
cleared at home: more than the home noise reading and at least the minimum effect, each
raised by the verifier margin. No noise reading is taken on the other model; the home one
stands in for it, which is the cheaper and the weaker reading.
"""

from __future__ import annotations

from collections.abc import Sequence

from auto_hillclimb.core.types import CarryResult, CarryVerdict, Climb

__all__ = ["carry_over_estimate", "carry_verdict", "overall_verdict"]


def carry_over_estimate(climb: Climb, cases: int) -> dict[str, float]:
    """USD per carry-over model, before any cell of it is run."""
    if climb.carry_over is None:
        return {}
    budget = climb.budget
    return {
        label: 2 * cases * budget.trials * (model.cell_estimate_usd or budget.cell_estimate_usd)
        for label, model in climb.carry_over.models.items()
    }


def carry_verdict(
    climb: Climb,
    model: str,
    base: float | None,
    winner: float | None,
    noise_reading: float | None,
    why_unscored: str = "",
) -> CarryResult:
    if why_unscored or base is None or winner is None:
        return CarryResult(
            model=model,
            verdict="not_measured",
            base_reward=base,
            winner_reward=winner,
            lead=None,
            reason=why_unscored or "base or winner has no score on this model",
        )
    lead = winner - base
    margin = climb.verifier_margin()
    floor = (noise_reading or 0.0) + margin
    effect = climb.min_effect + margin
    holds = lead > floor and lead >= effect
    verdict: CarryVerdict = "carries" if holds else "model_specific"
    return CarryResult(
        model=model,
        verdict=verdict,
        base_reward=base,
        winner_reward=winner,
        lead=lead,
        reason=f"lead {lead:+.4f} against the home bar: more than {floor:.4f} and at least "
        f"{effect:.4f}",
    )


def overall_verdict(results: Sequence[CarryResult]) -> tuple[CarryVerdict, str]:
    """``model_specific`` when any model's is, else ``not_measured`` when any model's is,
    else ``carries``; with the models that decided it."""
    for verdict in ("model_specific", "not_measured"):
        named = [r.model for r in results if r.verdict == verdict]
        if named:
            what = (
                "the winner's lead does not hold on"
                if verdict == "model_specific"
                else "not measured on"
            )
            return verdict, f"{what} {', '.join(named)}"
    return "carries", f"the winner's lead holds on {', '.join(r.model for r in results)}"
