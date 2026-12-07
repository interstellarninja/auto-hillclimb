from __future__ import annotations

import pytest

from auto_hillclimb.strategies.stats import (
    bootstrap_interval,
    mcnemar_exact,
    percentile,
    wilson_interval,
)


class TestWilsonInterval:
    def test_given_half_passed_when_computed_then_the_interval_is_symmetric(self) -> None:
        low, high = wilson_interval(5, 10)
        assert [low, high] == pytest.approx([0.2366, 0.7634], abs=1e-4)

    def test_given_all_passed_when_computed_then_the_top_is_one(self) -> None:
        low, high = wilson_interval(10, 10)
        assert [low, high] == pytest.approx([0.7225, 1.0], abs=1e-4)

    def test_given_no_trials_when_computed_then_it_is_zero_zero(self) -> None:
        assert wilson_interval(0, 0) == (0.0, 0.0)


class TestPercentile:
    def test_given_values_when_the_median_is_asked_then_it_is_interpolated(self) -> None:
        assert percentile([4.0, 1.0, 3.0, 2.0], 0.5) == 2.5

    def test_given_no_values_when_asked_then_it_is_zero(self) -> None:
        assert percentile([], 0.5) == 0.0


class TestMcNemarExact:
    def test_given_no_discordant_pairs_when_tested_then_p_is_one(self) -> None:
        assert mcnemar_exact(0, 0) == 1.0

    def test_given_six_one_sided_pairs_when_tested_then_p_is_one_in_thirty_two(self) -> None:
        assert mcnemar_exact(0, 6) == 0.03125

    def test_given_balanced_pairs_when_tested_then_p_is_one(self) -> None:
        assert mcnemar_exact(3, 3) == 1.0

    def test_given_a_negative_count_when_tested_then_it_is_an_error(self) -> None:
        with pytest.raises(ValueError):
            mcnemar_exact(-1, 2)


class TestBootstrapInterval:
    def test_given_identical_clusters_when_resampled_then_the_interval_is_a_point(self) -> None:
        clusters = {"c1": [0.5, 0.5], "c2": [0.5]}
        assert bootstrap_interval(clusters, resamples=200, confidence=0.95, seed=0) == (0.5, 0.5)

    def test_given_the_same_seed_when_resampled_twice_then_the_interval_is_the_same(self) -> None:
        clusters = {"c1": [0.0], "c2": [1.0], "c3": [0.5]}
        first = bootstrap_interval(clusters, resamples=500, confidence=0.95, seed=7)
        again = bootstrap_interval(clusters, resamples=500, confidence=0.95, seed=7)
        assert first == again
        assert 0.0 <= first[0] < 0.5 < first[1] <= 1.0

    def test_given_no_clusters_when_resampled_then_it_is_zero_zero(self) -> None:
        assert bootstrap_interval({}, resamples=10, confidence=0.95, seed=0) == (0.0, 0.0)
