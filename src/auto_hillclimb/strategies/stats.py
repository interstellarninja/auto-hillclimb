"""The statistics a race reads: Wilson intervals for pass rates, a clustered bootstrap
interval for a mean, and the exact McNemar test for paired passes.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence

__all__ = ["Z_95", "bootstrap_interval", "mcnemar_exact", "percentile", "wilson_interval"]

#: z for a 95% two-sided interval.
Z_95 = 1.959963984540054


def wilson_interval(successes: int, trials: int, *, z: float = Z_95) -> tuple[float, float]:
    """The Wilson score interval for ``successes`` / ``trials``, inside [0, 1]."""
    if trials <= 0:
        return (0.0, 0.0)
    phat = successes / trials
    denom = 1.0 + z * z / trials
    center = (phat + z * z / (2 * trials)) / denom
    margin = z / denom * math.sqrt(phat * (1.0 - phat) / trials + z * z / (4 * trials * trials))
    return (max(0.0, center - margin), min(1.0, center + margin))


def percentile(values: Sequence[float], q: float) -> float:
    """The linearly interpolated ``q``-quantile (q in [0, 1]); 0.0 for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return ordered[int(k)]
    return ordered[lo] * (hi - k) + ordered[hi] * (k - lo)


def mcnemar_exact(b: int, c: int) -> float:
    """The exact two-sided McNemar p-value from the discordant counts (sign-test form)."""
    if b < 0 or c < 0:
        raise ValueError("discordant counts must be non-negative")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / (2.0**n)
    return min(1.0, 2.0 * tail)


def bootstrap_interval(
    clusters: Mapping[str, Sequence[float]],
    *,
    resamples: int,
    confidence: float,
    seed: int,
) -> tuple[float, float]:
    """A percentile bootstrap interval for the mean score, resampling whole clusters.

    Each resample draws as many clusters as there are, with replacement, and takes the mean
    of every score they hold; the interval is the central ``confidence`` share of those
    means. A case's trials are one cluster: repeats of one case are not independent
    evidence. No clusters → (0.0, 0.0).
    """
    names = sorted(clusters)
    if not names:
        return (0.0, 0.0)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(resamples):
        total = count = 0.0
        for _draw in names:
            scores = clusters[rng.choice(names)]
            total += sum(scores)
            count += len(scores)
        means.append(total / count if count else 0.0)
    tail = (1.0 - confidence) / 2
    return (percentile(means, tail), percentile(means, 1.0 - tail))
