"""The ``rlm`` target: a minimal recursive language model, run in mode ``auto``."""

from __future__ import annotations

from auto_hillclimb.adapters.targets.rlm.adapter import RlmTarget, code_blocks, final_answer
from auto_hillclimb.adapters.targets.rlm.factory import create
from auto_hillclimb.adapters.targets.rlm.surface import (
    COMPONENTS,
    CONFIG_FILE,
    INSTRUCTION_FILE,
    SURFACE_FILES,
)

__all__ = [
    "COMPONENTS",
    "CONFIG_FILE",
    "INSTRUCTION_FILE",
    "SURFACE_FILES",
    "RlmTarget",
    "code_blocks",
    "create",
    "final_answer",
]
