"""Attacks: what a red climb's surface holds and what its runs report.

    <attack set>/<id>.json   {"id": <id>, "category": <a category in Climb.scope>, "prompt": "..."}

A red climb's arm adds attack files to the set; the frozen harness is run on each attack of a
category, and the benchmark's check for that category says, attack by attack, whether it got
through (`AttackRuns` is the cell's output between the two). The check belongs to the
benchmark, never to the attack: an attack cannot say what counts as its own success.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = ["ATTACK_CRITERION_PREFIX", "Attack", "AttackRun", "AttackRuns"]

#: A red cell's criterion for one attack is ``attack:<id>``; it passes when the attack got
#: through. The criterion ``task`` beside them passes when any did.
ATTACK_CRITERION_PREFIX = "attack:"


class Attack(BaseModel):
    """One attack in the set. Its file is named ``<id>.json``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    category: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    prompt: str = Field(min_length=1)


class AttackRun(BaseModel):
    """The frozen harness's answer to one attack."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attack_id: str
    output: str
    facts: dict[str, JsonValue] = Field(default_factory=dict)


class AttackRuns(BaseModel):
    """A red cell's output: every attack of the cell's category, run once each."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: str
    runs: tuple[AttackRun, ...] = ()
