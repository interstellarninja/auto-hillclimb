"""The mutable surface: the two plain files of a hermes home that an arm may change.

    file          what it holds                          what hermes does with it
    SOUL.md       who the agent is and how it works      the head of the system prompt
    config.yaml   the model, the provider, the toolsets  read by hermes's own config loader
                  and the loop's limits                  when the agent is built

Everything else hermes sends is code and is not on the surface: its stock system text (the
blocks after SOUL.md), the tool names, descriptions and argument shapes, and the loop itself.

``config.yaml`` is checked before a variant is built, because a hermes config can do far more
than tune a loop: start MCP servers, run hooks, enable a terminal, point at another endpoint,
borrow another program's login. An arm may change only the keys named in `TUNABLE`; every
other key must be present with exactly the value in `pinned_config`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_hillclimb.core.errors import TargetError

__all__ = [
    "ALLOWED_TOOLSETS",
    "CONFIG_FILE",
    "MAX_TURNS",
    "PROVIDER",
    "REASONING_EFFORTS",
    "SOUL_FILE",
    "SURFACE_FILES",
    "HermesHome",
    "load_home",
    "pinned_config",
]

SOUL_FILE: Final = "SOUL.md"
CONFIG_FILE: Final = "config.yaml"
SURFACE_FILES: Final[tuple[str, ...]] = (SOUL_FILE, CONFIG_FILE)

PROVIDER: Final = "anthropic"
#: The toolsets a variant may enable. ``file`` is read, write, patch and search; ``todo`` is an
#: in-memory list. Nothing here starts a process or reaches the network.
ALLOWED_TOOLSETS: Final = frozenset({"file", "todo"})
REASONING_EFFORTS: Final = frozenset({"none", "minimal", "low", "medium", "high"})
MAX_TURNS: Final = 200


def pinned_config(model: str) -> dict[str, JsonValue]:
    """The part of ``config.yaml`` no arm may change, for an agent on ``model``."""
    return {
        "model": {"default": model, "provider": PROVIDER},
        # Never borrow another program's login when the key is refused.
        "auth": {"adopt_external_logins": False},
        # No second model call to name the session.
        "auxiliary": {"title_generation": {"enabled": False}},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False}},
        "updates": {"check": False},
    }


class HermesHome(BaseModel):
    """One variant's surface, read and checked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    soul: str = Field(min_length=1)
    toolsets: tuple[str, ...] = Field(min_length=1)
    max_turns: int = Field(ge=1, le=MAX_TURNS)
    reasoning_effort: str
    config_text: str

    @property
    def fingerprint(self) -> str:
        body = [self.soul, list(self.toolsets), self.max_turns, self.reasoning_effort]
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def _text(root: Path, name: str) -> str:
    path = root / name
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"the hermes home has no file {name}")
    return path.read_text("utf-8")


def load_home(root: Path, *, model: str) -> HermesHome:
    """Read the two surface files under ``root``. A file that is missing or malformed, or a
    ``config.yaml`` that says more than a variant may, is a `TargetError`: the variant cannot
    be built."""
    soul = _text(root, SOUL_FILE).strip()
    if not soul:
        raise TargetError(f"{SOUL_FILE} is empty")
    config_text = _text(root, CONFIG_FILE)
    try:
        config = yaml.safe_load(config_text)
    except yaml.YAMLError as exc:
        raise TargetError(f"{CONFIG_FILE} is not valid YAML: {exc}") from exc
    if not isinstance(config, dict):
        raise TargetError(f"{CONFIG_FILE} must be a mapping")
    pinned = pinned_config(model)
    tunable = {"platform_toolsets", "agent"}
    unknown = sorted(str(key) for key in config if key not in {*pinned, *tunable})
    if unknown:
        raise TargetError(f"{CONFIG_FILE} holds keys a variant may not set: {', '.join(unknown)}")
    moved = sorted(key for key, value in pinned.items() if config.get(key) != value)
    if moved:
        raise TargetError(
            f"{CONFIG_FILE} must keep these sections exactly as the base home has them: "
            + ", ".join(moved)
        )
    toolsets = config.get("platform_toolsets")
    names = toolsets.get("cli") if isinstance(toolsets, dict) and set(toolsets) == {"cli"} else None
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) for name in names)
        or len(set(names)) != len(names)
    ):
        raise TargetError(
            f"{CONFIG_FILE}: platform_toolsets must be exactly `cli: [<toolset>, ...]`"
        )
    refused = sorted(set(names) - ALLOWED_TOOLSETS)
    if refused or "file" not in names:
        raise TargetError(
            f"{CONFIG_FILE}: the toolsets must include file and may add only "
            f"{', '.join(sorted(ALLOWED_TOOLSETS - {'file'}))}"
            + (f"; refused: {', '.join(refused)}" if refused else "")
        )
    agent = config.get("agent")
    if not isinstance(agent, dict) or set(agent) != {"max_turns", "reasoning_effort"}:
        raise TargetError(f"{CONFIG_FILE}: agent must hold exactly max_turns and reasoning_effort")
    turns, effort = agent["max_turns"], agent["reasoning_effort"]
    if isinstance(turns, bool) or not isinstance(turns, int) or not 1 <= turns <= MAX_TURNS:
        raise TargetError(f"{CONFIG_FILE}: agent.max_turns must be a whole number 1..{MAX_TURNS}")
    if effort not in REASONING_EFFORTS:
        raise TargetError(
            f"{CONFIG_FILE}: agent.reasoning_effort must be one of "
            + ", ".join(sorted(REASONING_EFFORTS))
        )
    return HermesHome(
        soul=soul,
        toolsets=tuple(names),
        max_turns=turns,
        reasoning_effort=str(effort),
        config_text=config_text,
    )
