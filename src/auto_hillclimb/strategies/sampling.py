"""What the sampling topologies share: the parents they may draw from, and a draw that a replay
or a resumed climb repeats exactly."""

from __future__ import annotations

import hashlib
import random

from auto_hillclimb.core.types import Attempt, Pool
from auto_hillclimb.strategies.keep import KeepRule

__all__ = ["epoch_rng", "parents"]


def epoch_rng(seed: str, epoch: int) -> random.Random:
    """A generator fixed by the climb's id and the epoch: the same draw on every run."""
    digest = hashlib.sha256(f"{seed}:{epoch}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def parents(pool: Pool, keep: KeepRule) -> list[Attempt]:
    """Every arm in the pool that may be a parent (`KeepRule.workable`), in pool order, once."""
    seen: set[str] = set()
    out: list[Attempt] = []
    for attempt in pool.attempts:
        if attempt.arm_id not in seen and keep.workable(pool, attempt):
            seen.add(attempt.arm_id)
            out.append(attempt)
    return out
