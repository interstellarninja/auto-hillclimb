"""The mutable surface of a nib variant: plain files an arm may change.

    file             what it holds                         what nib gets
    instructions.md  how the agent works (a prompt         prepended to the task on stdin, so
                     fragment)                             it reaches the model whatever nib
                                                           does with its own config folder
    config.yaml      nib's settings                        laid as ``<home>/nib/config.yaml``

``config.yaml`` is checked before a variant is built: it may hold only the keys in `TUNABLE`;
every other key (an MCP server, a plugin, an endpoint list, ``allowed_tools``,
``read_only_commands``) could widen what the agent may run or reach, so it is refused.
``model`` and ``base_url`` are the declaration's alone (`OWNED_KEYS`): they are said once, in
``target_options``, and written into the config nib is given at launch. A folder that also
says either is refused, so there is one place to change them. The key itself is never in a
file: it goes to the child's environment as ``API_KEY``.

Not on the surface yet (full implementation): ``skills/*/SKILL.md``, plugin config, memory.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Component

__all__ = [
    "COMPONENTS",
    "CONFIG_FILE",
    "INSTRUCTIONS_FILE",
    "OWNED_KEYS",
    "SURFACE_FILES",
    "TUNABLE",
    "NibHome",
    "declared_config",
    "load_home",
]

INSTRUCTIONS_FILE: Final = "instructions.md"
CONFIG_FILE: Final = "config.yaml"
SURFACE_FILES: Final[tuple[str, ...]] = (INSTRUCTIONS_FILE, CONFIG_FILE)
#: Keys of nib's ``config.yaml`` an arm may set (names as nib reads them; see the target's
#: CLAUDE.md for what was checked against the binary).
TUNABLE: Final = frozenset({"temperature", "max_tokens", "reasoning_effort"})
#: The keys of nib's ``config.yaml`` the declaration owns, and the target option that owns
#: each. A variant's file may not hold them.
OWNED_KEYS: Final = MappingProxyType({"model": "model", "base_url": "base_url"})

COMPONENTS: Final[tuple[Component, ...]] = (
    Component(name="prompt", axis="instruction", include=(INSTRUCTIONS_FILE,)),
    Component(
        name="settings",
        axis="config",
        include=(CONFIG_FILE,),
        keys={
            **dict.fromkeys(TUNABLE, "arm"),
            **dict.fromkeys(OWNED_KEYS, "declaration"),
        },
    ),
)


class NibHome(BaseModel):
    """One variant's surface, read and checked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instructions: str = Field(min_length=1)
    config_text: str

    @property
    def fingerprint(self) -> str:
        body: list[JsonValue] = [self.instructions, self.config_text]
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def _text(root: Path, name: str) -> str:
    path = root / name
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"the nib variant has no file {name}")
    return path.read_text("utf-8")


def declared_config(config_text: str, model: str, base_url: str) -> str:
    """``config.yaml`` as nib is given it: the folder's keys with ``model`` and ``base_url``
    from the declaration."""
    config = yaml.safe_load(config_text) or {}
    config.update({"model": model, "base_url": base_url})
    return yaml.safe_dump(config, sort_keys=True)


def load_home(root: Path) -> NibHome:
    """Read the surface files under ``root``; a stray file, a missing or malformed file, or a
    ``config.yaml`` that says more than a variant may, is a `TargetError`."""
    strays = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if not path.is_dir() and path.relative_to(root).as_posix() not in SURFACE_FILES
    )
    if strays:
        raise TargetError(
            f"the nib variant may hold only {', '.join(SURFACE_FILES)}; not: {', '.join(strays)}"
        )
    instructions = _text(root, INSTRUCTIONS_FILE).strip()
    if not instructions:
        raise TargetError(f"{INSTRUCTIONS_FILE} is empty")
    config_text = _text(root, CONFIG_FILE)
    try:
        config = yaml.safe_load(config_text) or {}
    except yaml.YAMLError as exc:
        raise TargetError(f"{CONFIG_FILE} is not valid YAML: {exc}") from exc
    if not isinstance(config, dict):
        raise TargetError(f"{CONFIG_FILE} must be a mapping")
    owned = sorted(str(key) for key in config if key in OWNED_KEYS)
    if owned:
        raise TargetError(
            f"{CONFIG_FILE} says {', '.join(owned)}: the declaration owns it "
            f"(target_options.{owned[0]}), so a variant's file leaves it out"
        )
    unknown = sorted(str(key) for key in config if key not in TUNABLE)
    if unknown:
        raise TargetError(f"{CONFIG_FILE} holds keys a variant may not set: {', '.join(unknown)}")
    return NibHome(instructions=instructions, config_text=config_text)
