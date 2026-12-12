"""The mutable surface: the plain files of a hermes home that an arm may change. (A climb
may also put hermes source files on the surface; those are `source.py`'s.)

    file            what it holds                          what hermes does with it
    SOUL.md         who the agent is and how it works      the head of the system prompt
    config.yaml     the model, the provider, the toolsets  read by hermes's own config loader
                    and the loop's limits                  when the agent is built
    tool_text.yaml  the text of tools: each one's          laid over hermes's tool registry by
                    description and its arguments' help    the driver before the agent is built

Everything else hermes sends is code and is not on the surface: its stock system text (the
blocks after SOUL.md), the tool names and argument shapes, and the loop itself.

``tool_text.yaml`` (optional) maps a tool's name to ``description`` (its whole description)
and ``parameters`` (a top-level argument's name to that argument's whole description). Only
text: an arm may change the values and nothing else, so its tools and arguments are always the
parent's (`refuse_tool_text_change`); whether each name is a tool hermes has, and each argument
one of its arguments, is checked by the driver before the agent is built.

``config.yaml`` is checked before a variant is built, because a hermes config can do far more
than tune a loop: start MCP servers, run hooks, enable a terminal, point at another endpoint,
borrow another program's login. An arm may change only ``platform_toolsets.cli`` and the
``agent`` section; every other key must be present with exactly the value in `pinned_config`,
except ``model``.

The ``model`` section (``default`` and ``provider``, nothing else) is the declaration's
(`OWNED_KEYS`): launch writes ``target_options.model`` and ``provider`` there
(`declared_config`), whatever the home says, and an arm that changes either key is refused.

The ``agent`` section holds ``max_turns`` and ``reasoning_effort`` and may hold further keys
named ``budget_*`` with plain values: the iteration-budget settings, hermes's own
(``budget_warning_ratio``) and whatever a source arm adds under that name.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from auto_hillclimb.adapters.common.memory import MEMORY_DIR, load_memory, memory_include
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER
from auto_hillclimb.adapters.common.skills import SKILLS_DIR, load_skills, skills_fingerprint
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Component, KeyOwner

__all__ = [
    "ALLOWED_TOOLSETS",
    "COMPONENTS",
    "CONFIG_FILE",
    "CONTAINER_TOOLSETS",
    "INTERACTIVE_TOOLSETS",
    "MAX_TURNS",
    "OWNED_KEYS",
    "PROVIDER",
    "REASONING_EFFORTS",
    "SKILLS_TOOLSET",
    "SOUL_FILE",
    "SURFACE_FILES",
    "TOOL_TEXT_FILE",
    "HermesHome",
    "ToolText",
    "declared_config",
    "load_home",
    "load_tool_text",
    "pinned_config",
    "refuse_tool_text_change",
    "with_skills_toolset",
]

SOUL_FILE: Final = "SOUL.md"
CONFIG_FILE: Final = "config.yaml"
TOOL_TEXT_FILE: Final = "tool_text.yaml"
SURFACE_FILES: Final[tuple[str, ...]] = (SOUL_FILE, CONFIG_FILE, TOOL_TEXT_FILE)

#: The provider when a declaration names none; `PROVIDERS` is the allow-list.
PROVIDER: Final = DEFAULT_PROVIDER
#: The toolsets a variant may enable. ``file`` is read, write, patch and search; ``todo`` is an
#: in-memory list. Nothing here starts a process or reaches the network.
ALLOWED_TOOLSETS: Final = frozenset({"file", "todo"})
#: Allowed as well when the agent runs inside a container a benchmark started: ``terminal``
#: runs commands, which on this machine no variant may do.
CONTAINER_TOOLSETS: Final = frozenset({"terminal"})
#: Allowed as well in a climb whose mode is ``interactive``: ``clarify`` asks the person a
#: question, and only there is someone (a simulated user) to answer it.
INTERACTIVE_TOOLSETS: Final = frozenset({"clarify"})
#: Switched on by the adapter, never by a variant's config: only when the variant holds a
#: ``skills/`` folder, whose copy in the throwaway home is the only place hermes reads skills.
SKILLS_TOOLSET: Final = "skills"
REASONING_EFFORTS: Final = frozenset({"none", "minimal", "low", "medium", "high"})
MAX_TURNS: Final = 200
_REQUIRED_AGENT_KEYS: Final = frozenset({"max_turns", "reasoning_effort"})
#: The keys of ``config.yaml`` the declaration owns, and the target option that owns each.
OWNED_KEYS: Final = MappingProxyType({"model.default": "model", "model.provider": "provider"})
_MODEL_KEYS: Final = frozenset({"default", "provider"})
_BUDGET_KEY: Final = re.compile(r"^budget_[a-z0-9_]+$")
_TOOL_NAME: Final = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def pinned_config() -> dict[str, JsonValue]:
    """The part of ``config.yaml`` no arm may change and every home must hold as it is. The
    ``model`` section is not here: it is the declaration's (`OWNED_KEYS`)."""
    return {
        # Never borrow another program's login when the key is refused.
        "auth": {"adopt_external_logins": False},
        # No second model call to name the session.
        "auxiliary": {"title_generation": {"enabled": False}},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False}},
        "updates": {"check": False},
    }


def _config_keys() -> dict[str, KeyOwner]:
    keys: dict[str, KeyOwner] = {"agent": "arm"}
    keys.update(dict.fromkeys(OWNED_KEYS, "declaration"))
    keys.update(dict.fromkeys(pinned_config(), "pinned"))
    return keys


#: The pieces of a hermes home. ``config.yaml`` holds two axes, so it is split by key: the
#: ``agent`` section is the loop's settings, ``platform_toolsets.cli`` the tools that are on.
#: (Source files are `source.py`'s: the ``source`` component, added by the adapter.)
COMPONENTS: Final[tuple[Component, ...]] = (
    Component(name="soul", axis="instruction", include=(SOUL_FILE,)),
    Component(name="agent", axis="config", include=(CONFIG_FILE,), keys=_config_keys()),
    Component(
        name="toolsets",
        axis="tool_set",
        include=(CONFIG_FILE,),
        keys={"platform_toolsets.cli": "arm"},
    ),
    Component(name="skills", axis="skill", include=(f"{SKILLS_DIR}/**",)),
    Component(
        name="memory", axis="memory_seed", include=(f"{MEMORY_DIR}/*.md",), state_class="per_cell"
    ),
    Component(name="tool_text", axis="tool_text", include=(TOOL_TEXT_FILE,)),
)


class ToolText(BaseModel):
    """One tool's text as ``tool_text.yaml`` gives it: its description, and the description
    of each top-level argument named. What is not named keeps hermes's own text."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    description: str | None = Field(default=None, min_length=1)
    parameters: dict[str, Annotated[str, Field(min_length=1)]] = Field(default_factory=dict)


class HermesHome(BaseModel):
    """One variant's surface, read and checked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    soul: str = Field(min_length=1)
    toolsets: tuple[str, ...] = Field(min_length=1)
    max_turns: int = Field(ge=1, le=MAX_TURNS)
    reasoning_effort: str
    #: The ``agent.budget_*`` settings, by key.
    budget_settings: dict[str, bool | int | float | str | None] = Field(default_factory=dict)
    config_text: str
    #: The `OWNED_KEYS` as this home says them; launch writes the declared values instead.
    owned: dict[str, str]
    #: The names of the skills under ``skills/``, and a hash over their files ("" for none).
    skills: tuple[str, ...] = ()
    skills_hash: str = ""
    #: The ``memory/`` notes as they are appended to the laid ``SOUL.md`` ("" for none).
    memory: str = ""
    #: ``tool_text.yaml``, by tool name (empty for none: hermes's own text throughout).
    tool_text: dict[str, ToolText] = Field(default_factory=dict)

    @property
    def tool_text_json(self) -> str:
        """``tool_text.yaml`` as the driver is given it ("" for none)."""
        if not self.tool_text:
            return ""
        return json.dumps(
            {name: text.model_dump(exclude_none=True) for name, text in self.tool_text.items()},
            ensure_ascii=False,
            sort_keys=True,
        )

    @property
    def soul_text(self) -> str:
        """``SOUL.md`` as hermes is given it: the persona, then the memory seed's notes."""
        return self.soul + self.memory

    @property
    def fingerprint(self) -> str:
        body: list[JsonValue] = [
            self.soul,
            list(self.toolsets),
            self.max_turns,
            self.reasoning_effort,
        ]
        if self.budget_settings:
            body.append(dict(sorted(self.budget_settings.items())))
        if self.skills_hash:
            body.append({"skills": self.skills_hash})
        if self.memory:
            body.append({"memory": self.memory})
        if self.tool_text:
            body.append({"tool_text": json.loads(self.tool_text_json)})
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def _text(root: Path, name: str) -> str:
    path = root / name
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"the hermes home has no file {name}")
    return path.read_text("utf-8")


def load_tool_text(root: Path) -> dict[str, ToolText]:
    """``tool_text.yaml`` under ``root``, read and checked; empty when there is none. A file
    that says anything but text (a type, an enum, a required list, a new argument's shape) is a
    `TargetError` naming what it holds."""
    path = root / TOOL_TEXT_FILE
    if not path.exists():
        return {}
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"{TOOL_TEXT_FILE} must be a plain file")
    try:
        raw = yaml.safe_load(path.read_text("utf-8"))
    except yaml.YAMLError as exc:
        raise TargetError(f"{TOOL_TEXT_FILE} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict) or not raw:
        raise TargetError(f"{TOOL_TEXT_FILE} must map each tool's name to its text")
    texts: dict[str, ToolText] = {}
    for name, body in raw.items():
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            raise TargetError(f"{TOOL_TEXT_FILE}: {name!r} is not a tool's name")
        if not isinstance(body, dict) or not body:
            raise TargetError(f"{TOOL_TEXT_FILE}: {name} must hold description, parameters or both")
        refused = sorted(str(key) for key in body if key not in ("description", "parameters"))
        if refused:
            raise TargetError(
                f"{TOOL_TEXT_FILE}: {name} may hold only description and parameters (each "
                f"argument's name to its text); refused: {', '.join(refused)}"
            )
        try:
            texts[name] = ToolText.model_validate(body)
        except ValidationError as exc:
            raise TargetError(
                f"{TOOL_TEXT_FILE}: {name}: the description and each argument's text must be "
                f"non-empty text: {exc.errors()[0]['msg']}"
            ) from exc
    return texts


def refuse_tool_text_change(parent: dict[str, ToolText], built: dict[str, ToolText]) -> None:
    """A `TargetError` when an arm changed more than the text of ``tool_text.yaml``: the
    tools it names, whether each sets a description, and the arguments each names stay the
    parent's. So every name the arm's file holds is one the parent's file held."""
    changes: list[str] = []
    for name in sorted(set(parent) ^ set(built)):
        changes.append(f"{'adds' if name in built else 'drops'} the tool {name}")
    for name in sorted(set(parent) & set(built)):
        before, after = parent[name], built[name]
        if (before.description is None) != (after.description is None):
            changes.append(
                f"{'adds' if before.description is None else 'drops'} {name}'s description"
            )
        for arg in sorted(set(before.parameters) ^ set(after.parameters)):
            changes.append(
                f"{'adds' if arg in after.parameters else 'drops'} the argument {name}.{arg}"
            )
    if changes:
        raise TargetError(
            f"{TOOL_TEXT_FILE}: an arm may change the text only, never which tools and "
            f"arguments it names: {'; '.join(changes)}"
        )


def declared_config(config_text: str, model: str, provider: str) -> str:
    """``config.yaml`` as hermes is given it: the home's text with the ``model`` section set
    to the declared ``model`` and ``provider``. A home that already says them is returned
    unchanged, byte for byte."""
    config = yaml.safe_load(config_text)
    section = {"default": model, "provider": provider}
    if config.get("model") == section:
        return config_text
    config["model"] = section
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True)


def with_skills_toolset(config_text: str) -> str:
    """``config.yaml`` as hermes is given it for a home with skills: the ``skills`` toolset
    (list, view and manage skills, under the throwaway home only) added to the variant's."""
    config = yaml.safe_load(config_text)
    config["platform_toolsets"]["cli"] = [*config["platform_toolsets"]["cli"], SKILLS_TOOLSET]
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True)


def load_home(root: Path, *, container: bool = False, interactive: bool = False) -> HermesHome:
    """Read the two surface files under ``root``. A file that is missing or malformed, or a
    ``config.yaml`` that says more than a variant may, is a `TargetError`: the variant cannot
    be built. ``container``: the agent runs inside a benchmark's container, where the
    ``terminal`` toolset is allowed too. ``interactive``: the climb's mode is interactive,
    where the ``clarify`` toolset is allowed too."""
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
    pinned = pinned_config()
    tunable = {"platform_toolsets", "agent"}
    unknown = sorted(str(key) for key in config if key not in {*pinned, *tunable, "model"})
    if unknown:
        raise TargetError(f"{CONFIG_FILE} holds keys a variant may not set: {', '.join(unknown)}")
    moved = sorted(key for key, value in pinned.items() if config.get(key) != value)
    if moved:
        raise TargetError(
            f"{CONFIG_FILE} must keep these sections exactly as the base home has them: "
            + ", ".join(moved)
        )
    section = config.get("model")
    if (
        not isinstance(section, dict)
        or set(section) != _MODEL_KEYS
        or not all(isinstance(value, str) and value for value in section.values())
    ):
        raise TargetError(
            f"{CONFIG_FILE}: model must be exactly `default: <model>` and "
            "`provider: <provider>`; launch writes target_options.model and "
            "target_options.provider there"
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
    allowed = (
        ALLOWED_TOOLSETS
        | (CONTAINER_TOOLSETS if container else frozenset())
        | (INTERACTIVE_TOOLSETS if interactive else frozenset())
    )
    refused = sorted(set(names) - allowed)
    if refused or "file" not in names:
        raise TargetError(
            f"{CONFIG_FILE}: the toolsets must include file and may add only "
            f"{', '.join(sorted(allowed - {'file'}))}"
            + (f"; refused: {', '.join(refused)}" if refused else "")
        )
    agent = config.get("agent")
    if not isinstance(agent, dict) or not set(agent) >= _REQUIRED_AGENT_KEYS:
        raise TargetError(f"{CONFIG_FILE}: agent must hold max_turns and reasoning_effort")
    budget_settings = {str(k): v for k, v in agent.items() if k not in _REQUIRED_AGENT_KEYS}
    refused_keys = sorted(
        key
        for key, value in budget_settings.items()
        if not _BUDGET_KEY.fullmatch(key)
        or not (value is None or isinstance(value, bool | int | float | str))
    )
    if refused_keys:
        raise TargetError(
            f"{CONFIG_FILE}: besides max_turns and reasoning_effort, agent may hold only "
            f"budget_* keys with plain values; refused: {', '.join(refused_keys)}"
        )
    turns, effort = agent["max_turns"], agent["reasoning_effort"]
    if isinstance(turns, bool) or not isinstance(turns, int) or not 1 <= turns <= MAX_TURNS:
        raise TargetError(f"{CONFIG_FILE}: agent.max_turns must be a whole number 1..{MAX_TURNS}")
    if effort not in REASONING_EFFORTS:
        raise TargetError(
            f"{CONFIG_FILE}: agent.reasoning_effort must be one of "
            + ", ".join(sorted(REASONING_EFFORTS))
        )
    skills = load_skills(root)
    if skills and container:
        raise TargetError(
            f"{SKILLS_DIR}: skills are laid into a throwaway home on this machine only; a run "
            "inside a benchmark's container does not lay them yet"
        )
    tool_text = load_tool_text(root)
    return HermesHome(
        soul=soul,
        toolsets=tuple(names),
        max_turns=turns,
        reasoning_effort=str(effort),
        budget_settings=budget_settings,
        config_text=config_text,
        owned={"model.default": section["default"], "model.provider": section["provider"]},
        skills=tuple(s.name for s in skills),
        skills_hash=skills_fingerprint(skills),
        memory=memory_include(load_memory(root)),
        tool_text=tool_text,
    )
