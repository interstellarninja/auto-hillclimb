"""The RLM's surface: the two plain files of its harness that an arm may change.

    file            what it holds                              component (axis)
    instruction.md  the root model's system prompt: the REPL,  ``instruction`` (instruction)
                    ``context``, ``llm_query``, the code fence
                    and the final-answer convention
    config.yaml     the loop's settings                        ``loop`` (config)

``config.yaml`` holds exactly these keys, each owned by an arm:

    max_iterations      root turns before the loop gives up (1 to `MAX_ITERATIONS`)
    output_chars        the most REPL output the root model is shown per turn
    max_output_tokens   the most one model call may write (1 to `MAX_OUTPUT_TOKENS`)
    exec_timeout_s      the most one code block may run (1 to `MAX_EXEC_TIMEOUT_S`)

The model, the sub-model the code's ``llm_query`` calls, and the provider are the
declaration's (``target_options``), never a file's.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Component

__all__ = [
    "COMPONENTS",
    "CONFIG_FILE",
    "INSTRUCTION_FILE",
    "MAX_EXEC_TIMEOUT_S",
    "MAX_ITERATIONS",
    "MAX_OUTPUT_TOKENS",
    "SURFACE_FILES",
    "RlmConfig",
    "RlmHome",
    "load_home",
]

INSTRUCTION_FILE: Final = "instruction.md"
CONFIG_FILE: Final = "config.yaml"
SURFACE_FILES: Final[tuple[str, ...]] = (INSTRUCTION_FILE, CONFIG_FILE)
MAX_ITERATIONS: Final = 50
MAX_OUTPUT_TOKENS: Final = 32_000
MAX_EXEC_TIMEOUT_S: Final = 300

COMPONENTS: Final[tuple[Component, ...]] = (
    Component(name="instruction", axis="instruction", include=(INSTRUCTION_FILE,)),
    Component(
        name="loop",
        axis="config",
        include=(CONFIG_FILE,),
        keys={
            "max_iterations": "arm",
            "output_chars": "arm",
            "max_output_tokens": "arm",
            "exec_timeout_s": "arm",
        },
        cost_class="adds_calls",
    ),
)


class RlmConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_iterations: int = Field(ge=1, le=MAX_ITERATIONS)
    output_chars: int = Field(ge=100, le=200_000)
    max_output_tokens: int = Field(ge=1, le=MAX_OUTPUT_TOKENS)
    exec_timeout_s: int = Field(ge=1, le=MAX_EXEC_TIMEOUT_S)


class RlmHome(BaseModel):
    """A variant's files, read and checked."""

    model_config = ConfigDict(frozen=True)

    instruction: str
    config: RlmConfig

    @property
    def fingerprint(self) -> str:
        body = json.dumps([self.instruction, self.config.model_dump()], sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


def load_home(root: Path) -> RlmHome:
    """The variant at ``root``: `TargetError` when a file is missing, the instruction is empty,
    or ``config.yaml`` holds a key it may not or a value out of range."""
    missing = [name for name in SURFACE_FILES if not (root / name).is_file()]
    if missing:
        raise TargetError(f"the rlm harness has no {', '.join(missing)}", usage=())
    instruction = (root / INSTRUCTION_FILE).read_text("utf-8")
    if not instruction.strip():
        raise TargetError(f"{INSTRUCTION_FILE} is empty", usage=())
    try:
        raw = yaml.safe_load((root / CONFIG_FILE).read_text("utf-8"))
        config = RlmConfig.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        raise TargetError(f"{CONFIG_FILE}: {exc}", usage=()) from exc
    return RlmHome(instruction=instruction, config=config)
