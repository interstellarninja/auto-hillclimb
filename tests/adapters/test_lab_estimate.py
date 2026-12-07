from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.benchmarks.lab.estimate import JudgeEstimate, estimate_judging
from auto_hillclimb.adapters.benchmarks.lab.task import load_task
from tests.lab_support import CONFIG, MEMO, METER, make_task, write_docx


class TestEstimateJudging:
    def test_given_a_deliverable_when_estimated_then_caching_is_cheaper_and_the_bound_is_higher(
        self, tmp_path: Path
    ) -> None:
        task = load_task(make_task(tmp_path))
        run = tmp_path / "run"
        write_docx(run / "output" / MEMO, ("The Borrower is Harbour Mills LLC. " * 400,))
        estimate = estimate_judging(task, run, CONFIG, METER)
        assert (estimate.criteria, estimate.calls) == (4, 4)
        assert estimate.deliverable_chars == 14_035
        assert estimate.prompt_tokens == 24_382
        assert estimate.expected_usd < estimate.uncached_usd < estimate.bound_usd
        assert estimate == JudgeEstimate(
            criteria=4,
            calls=4,
            deliverable_chars=14_035,
            prompt_tokens=24_382,
            expected_usd=0.013888,
            uncached_usd=0.028382,
            bound_usd=0.037256,
        )

    def test_given_no_deliverable_when_estimated_then_no_call_and_no_cost_is_expected(
        self, tmp_path: Path
    ) -> None:
        task = load_task(make_task(tmp_path))
        estimate = estimate_judging(task, tmp_path / "run", CONFIG, METER)
        assert estimate == JudgeEstimate(
            criteria=4,
            calls=0,
            deliverable_chars=0,
            prompt_tokens=0,
            expected_usd=0.0,
            uncached_usd=0.0,
            bound_usd=0.0,
        )
