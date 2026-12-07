"""A reward: one number per case result. Adapted from deepgym core/rewards/base.py.

A reward is a declared, frozen view over per-criterion results. It reads criteria only: hard
gates stay beside it in the case result and are never folded in.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict, Field

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import CaseResult

__all__ = ["REWARDS", "TASK_CRITERION", "CriterionPassRate", "Reward", "TaskPass", "get_reward"]


class Reward(BaseModel, ABC):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)

    @abstractmethod
    def compute(self, result: CaseResult) -> float:
        """The reward of one case result. Pure: the same result gives the same number."""

    @property
    def content_hash(self) -> str:
        body = json.dumps([type(self).__name__, self.model_dump(mode="json")], sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


class CriterionPassRate(Reward):
    """Passed criteria over all criteria. An ungraded criterion counts as not passed."""

    id: str = "criterion_pass_rate"

    def compute(self, result: CaseResult) -> float:
        if not result.criteria:
            return 0.0
        passed = sum(1 for criterion in result.criteria if criterion.verdict == "pass")
        return passed / len(result.criteria)


#: The criterion a benchmark with its own pass or fail reports that verdict under.
TASK_CRITERION = "task"


class TaskPass(Reward):
    """One when the benchmark's own verdict on the task is a pass, else zero: the criterion
    named ``task``. Other criteria (a task's separate tests) are kept beside it and do not
    move the reward."""

    id: str = "task_pass"

    def compute(self, result: CaseResult) -> float:
        return float(any(c.id == TASK_CRITERION and c.verdict == "pass" for c in result.criteria))


REWARDS: dict[str, Reward] = {reward.id: reward for reward in (CriterionPassRate(), TaskPass())}


def get_reward(reward_id: str) -> Reward:
    try:
        return REWARDS[reward_id]
    except KeyError:
        raise ClimbRefused(
            f"unknown reward {reward_id!r}; declared rewards: {sorted(REWARDS)}"
        ) from None
