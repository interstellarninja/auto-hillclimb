"""The mutable surface: the plain files of an openclaw workspace that an arm may change.

    file           what it holds                       what openclaw does with it
    AGENTS.md      how the agent works                 injected into the system prompt
    SOUL.md        who the agent is (optional)         injected into the system prompt
    TOOLS.md       notes on using the tools (optional) appended to AGENTS.md as openclaw's
                                                       own migration does, then injected
    openclaw.json  the tool allow-list and thinking    laid over openclaw's defaults for the
                   level, beside the pinned sections   one run (``--config-override``)

``AGENTS.md`` and ``SOUL.md`` are two of openclaw's workspace bootstrap files: it reads them
from the workspace folder and puts them in the system prompt. ``TOOLS.md`` was one until
openclaw stopped reading it (2026.12.1 injects ``AGENTS.md``, ``SOUL.md``, ``IDENTITY.md``,
``USER.md``, ``BOOTSTRAP.md`` and ``MEMORY.md``; its ``doctor`` merges a ``TOOLS.md`` into
``AGENTS.md`` under `TOOLS_HEADING`), so the adapter does that merge for each run.
Everything else openclaw sends is code and is not on the surface: its stock system text, every
tool's name, description and argument shape, and the loop itself.

``openclaw.json`` is checked before a variant is built, because an openclaw config can do far
more than pick tools: start MCP servers and plugins, run hooks, open channels and a gateway,
enable a shell, point at another endpoint, import a login shell's environment. An arm may
change only ``tools.allow`` (a subset of the file tools) and
``agents.defaults.thinkingDefault``; every other key must be present with exactly the value in
`pinned_config`, and no other key may appear.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_hillclimb.adapters.common.memory import MEMORY_DIR, load_memory, memory_include
from auto_hillclimb.adapters.common.providers import PROVIDERS
from auto_hillclimb.adapters.common.skills import SKILLS_DIR, load_skills, skills_fingerprint
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Component, KeyOwner

__all__ = [
    "AGENTS_FILE",
    "ALLOWED_TOOLS",
    "COMPONENTS",
    "CONFIG_FILE",
    "DENIED_TOOLS",
    "FOLDERS",
    "INSTRUCTION_FILES",
    "LAID_FILES",
    "OPTIONAL_FILES",
    "SOUL_FILE",
    "SURFACE_FILES",
    "THINKING_LEVELS",
    "TOOLS_FILE",
    "TOOLS_HEADING",
    "WORKSPACE_FILES",
    "OpenclawHome",
    "load_home",
    "pinned_config",
]

AGENTS_FILE: Final = "AGENTS.md"
SOUL_FILE: Final = "SOUL.md"
TOOLS_FILE: Final = "TOOLS.md"
CONFIG_FILE: Final = "openclaw.json"
INSTRUCTION_FILES: Final[tuple[str, ...]] = (AGENTS_FILE, SOUL_FILE, TOOLS_FILE)
#: The instruction files laid into the case folder as files; ``TOOLS.md`` goes into the laid
#: ``AGENTS.md`` under `TOOLS_HEADING`.
LAID_FILES: Final[tuple[str, ...]] = (AGENTS_FILE, SOUL_FILE)
#: Where ``TOOLS.md`` is put in the laid ``AGENTS.md``: the heading openclaw's own ``doctor``
#: merges a ``TOOLS.md`` under.
TOOLS_HEADING: Final = "\n\n## Tools\n\n### Local notes (migrated from TOOLS.md)\n\n"
#: The files openclaw 2026.12.1 reads from a workspace into the system prompt. A case folder
#: holding any of them is refused: openclaw would read it as the agent's instructions.
WORKSPACE_FILES: Final[tuple[str, ...]] = (
    AGENTS_FILE,
    SOUL_FILE,
    "IDENTITY.md",
    "USER.md",
    "BOOTSTRAP.md",
    "MEMORY.md",
)
OPTIONAL_FILES: Final = frozenset({SOUL_FILE, TOOLS_FILE})
SURFACE_FILES: Final[tuple[str, ...]] = (*INSTRUCTION_FILES, CONFIG_FILE)

#: The tools a variant may allow: openclaw's file tools, confined to the workspace. None of
#: them starts a process or reaches the network. (``write`` also lets a model that supports it
#: call ``apply_patch``; openclaw treats them as one grant.)
ALLOWED_TOOLS: Final = frozenset({"ls", "read", "write", "edit", "apply_patch"})
#: Denied outright, beside the allow-list: a deny wins over any allow in openclaw's policy.
DENIED_TOOLS: Final[tuple[str, ...]] = (
    "exec",
    "process",
    "code_execution",
    "secrets",
    "web_search",
    "web_fetch",
    "browser",
    "gateway",
    "cron",
    "bundle-mcp",
)
THINKING_LEVELS: Final = frozenset({"off", "minimal", "low", "medium", "high"})


def pinned_config() -> dict[str, Any]:
    """The part of ``openclaw.json`` no arm may change."""
    return {
        # No update check and no feature statistics on start (both live on the gateway's
        # path; pinned so a later openclaw cannot turn them on for this path).
        "update": {"checkOnStart": False},
        "telemetry": {"enabled": False},
        # Never import a login shell's environment (it can hold credentials).
        "env": {"shellEnv": {"enabled": False}},
        # Only the providers' plugins load. openclaw enables most of its bundled plugins by
        # default, even under ``--isolated`` (the browser, canvas, github, device pairing and
        # more), and each may add skills, tools or work of its own. No memory plugin: its
        # embeddings are model calls of their own.
        "plugins": {"allow": list(PROVIDERS), "slots": {"memory": "none"}},
        # No bundled skills in the prompt, and no watcher on skill folders.
        "skills": {"allowBundled": [], "load": {"watch": False}},
        "tools": {
            "profile": "coding",
            "deny": list(DENIED_TOOLS),
            "fs": {"workspaceOnly": True},
            # Every allowed tool's schema is sent to the model as is: no tool_search,
            # tool_describe and dispatch_action standing between the model and the tools.
            "toolSearch": False,
        },
        "agents": {"defaults": {"sandbox": {"mode": "off"}}},
    }


def _pinned_keys() -> dict[str, KeyOwner]:
    pinned = pinned_config()
    keys: dict[str, KeyOwner] = {
        name: "pinned" for name in pinned if name not in ("tools", "agents")
    }
    keys.update(dict.fromkeys((f"tools.{key}" for key in pinned["tools"]), "pinned"))
    keys["agents.defaults.sandbox"] = "pinned"
    return keys


#: The pieces of an openclaw home. ``TOOLS.md`` is notes on using the tools in the system
#: prompt (it does not change a tool's description or which tools are on), so it is on the
#: ``instruction`` axis. ``openclaw.json`` holds two axes, so it is split by key.
COMPONENTS: Final[tuple[Component, ...]] = (
    Component(name="agents", axis="instruction", include=(AGENTS_FILE,)),
    Component(name="soul", axis="instruction", include=(SOUL_FILE,)),
    Component(name="tool_notes", axis="instruction", include=(TOOLS_FILE,)),
    Component(name="tools", axis="tool_set", include=(CONFIG_FILE,), keys={"tools.allow": "arm"}),
    Component(
        name="thinking",
        axis="config",
        include=(CONFIG_FILE,),
        keys={"agents.defaults.thinkingDefault": "arm", **_pinned_keys()},
    ),
    Component(name="skills", axis="skill", include=(f"{SKILLS_DIR}/**",)),
    Component(
        name="memory", axis="memory_seed", include=(f"{MEMORY_DIR}/*.md",), state_class="per_cell"
    ),
)
#: The folders a home may hold beside its files: each is a component's.
FOLDERS: Final[tuple[str, ...]] = (SKILLS_DIR, MEMORY_DIR)


class OpenclawHome(BaseModel):
    """One variant's surface, read and checked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The instruction files present, by name, in `INSTRUCTION_FILES` order.
    instructions: dict[str, str]
    tools: tuple[str, ...] = Field(min_length=1)
    thinking: str | None = None
    #: The whole overlay handed to openclaw for the run, as compact JSON.
    overlay: str
    #: The names of the skills under ``skills/``, and a hash over their files ("" for none).
    skills: tuple[str, ...] = ()
    skills_hash: str = ""
    #: The ``memory/`` notes as they are appended to the laid ``AGENTS.md`` ("" for none).
    memory: str = ""

    def overlay_for(self, skills: Path) -> str:
        """The overlay as openclaw is given it: with skills, ``skills.load.extraDirs`` names
        the run's copy of them, the one folder openclaw scans besides the case folder."""
        if not self.skills:
            return self.overlay
        config = json.loads(self.overlay)
        config["skills"]["load"]["extraDirs"] = [str(skills)]
        return json.dumps(config, sort_keys=True, separators=(",", ":"))

    @property
    def fingerprint(self) -> str:
        tools: list[JsonValue] = list(sorted(self.tools))
        body: list[JsonValue] = [dict(self.instructions), tools, self.thinking]
        if self.skills_hash:
            body.append({"skills": self.skills_hash})
        if self.memory:
            body.append({"memory": self.memory})
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def _text(root: Path, name: str) -> str | None:
    path = root / name
    if not path.exists():
        return None
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"{name} in the openclaw home must be a plain file")
    return path.read_text("utf-8")


def _exactly(config: dict[str, Any], key: str, keys: set[str], what: str) -> dict[str, Any]:
    value = config.get(key)
    if not isinstance(value, dict) or not set(value) <= keys:
        stray = sorted(set(value) - keys) if isinstance(value, dict) else []
        raise TargetError(
            f"{CONFIG_FILE}: {what} may hold only {', '.join(sorted(keys))}"
            + (f"; refused: {', '.join(stray)}" if stray else "")
        )
    return value


def load_home(root: Path) -> OpenclawHome:
    """Read the surface files under ``root``. A missing or malformed file, a file that is not
    on the surface, or an ``openclaw.json`` that says more than a variant may, is a
    `TargetError`: the variant cannot be built."""
    if not root.is_dir():
        raise TargetError(f"the openclaw home {root} is not a folder")
    extra = sorted(p.name for p in root.iterdir() if p.name not in (*SURFACE_FILES, *FOLDERS))
    if extra:
        raise TargetError(
            f"the openclaw home holds files that are not on the surface: {', '.join(extra)}; "
            f"it may hold only {', '.join(SURFACE_FILES)} and the folders {', '.join(FOLDERS)}"
        )
    skills = load_skills(root)
    instructions: dict[str, str] = {}
    for name in INSTRUCTION_FILES:
        text = _text(root, name)
        if text is None:
            if name in OPTIONAL_FILES:
                continue
            raise TargetError(f"the openclaw home has no file {name}")
        if not text.strip():
            raise TargetError(f"{name} is empty")
        instructions[name] = text
    config_text = _text(root, CONFIG_FILE)
    if config_text is None:
        raise TargetError(f"the openclaw home has no file {CONFIG_FILE}")
    try:
        config = json.loads(config_text)
    except ValueError as exc:
        raise TargetError(f"{CONFIG_FILE} is not valid JSON: {exc}") from exc
    if not isinstance(config, dict):
        raise TargetError(f"{CONFIG_FILE} must be a JSON object")
    pinned = pinned_config()
    unknown = sorted(str(key) for key in config if key not in pinned)
    if unknown:
        raise TargetError(f"{CONFIG_FILE} holds keys a variant may not set: {', '.join(unknown)}")
    moved = sorted(
        key for key in pinned if key not in ("tools", "agents") and config.get(key) != pinned[key]
    )
    tools = _exactly(config, "tools", {*pinned["tools"], "allow"}, "tools")
    moved += [f"tools.{key}" for key in pinned["tools"] if tools.get(key) != pinned["tools"][key]]
    agents = _exactly(config, "agents", {"defaults"}, "agents")
    defaults = _exactly(agents, "defaults", {"sandbox", "thinkingDefault"}, "agents.defaults")
    if defaults.get("sandbox") != pinned["agents"]["defaults"]["sandbox"]:
        moved.append("agents.defaults.sandbox")
    if moved:
        raise TargetError(
            f"{CONFIG_FILE} must keep these exactly as the base home has them: "
            + ", ".join(sorted(moved))
        )
    allow = tools.get("allow")
    if (
        not isinstance(allow, list)
        or not allow
        or not all(isinstance(name, str) for name in allow)
        or len(set(allow)) != len(allow)
    ):
        raise TargetError(f"{CONFIG_FILE}: tools.allow must be a list of distinct tool names")
    refused = sorted(set(allow) - ALLOWED_TOOLS)
    if refused or "read" not in allow:
        raise TargetError(
            f"{CONFIG_FILE}: tools.allow must include read and may add only "
            f"{', '.join(sorted(ALLOWED_TOOLS - {'read'}))}"
            + (f"; refused: {', '.join(refused)}" if refused else "")
        )
    thinking = defaults.get("thinkingDefault")
    if thinking is not None and thinking not in THINKING_LEVELS:
        raise TargetError(
            f"{CONFIG_FILE}: agents.defaults.thinkingDefault must be one of "
            + ", ".join(sorted(THINKING_LEVELS))
        )
    return OpenclawHome(
        instructions=instructions,
        tools=tuple(allow),
        thinking=thinking,
        overlay=json.dumps(config, sort_keys=True, separators=(",", ":")),
        skills=tuple(s.name for s in skills),
        skills_hash=skills_fingerprint(skills),
        memory=memory_include(load_memory(root)),
    )
