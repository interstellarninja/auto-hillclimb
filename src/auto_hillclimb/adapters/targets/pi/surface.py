"""The mutable surface: the plain files of a pi agent folder that an arm may change.

    file               what it holds                        what pi does with it
    APPEND_SYSTEM.md   how the agent works                  appended to pi's stock system
                                                            prompt, before the working folder;
                                                            empty in the base: nothing is
                                                            appended (pi's stock prompt)
    SYSTEM.md          (optional) a whole new head of the  replaces pi's stock prompt text;
                       system prompt                        the tool declarations stay
    settings.json      the thinking level and the tools     read by pi's settings manager from
                                                            the agent folder

Everything else pi sends is code and is not on the surface: the tool names, descriptions and
argument shapes, the loop, retries and the provider adapter.

``settings.json`` is checked before a variant is built, because a pi settings file can do far
more than tune a loop: install npm packages, load extensions and skills, point at a proxy or
another shell, keep a prompt cache warm with extra model calls, summarise the history with
extra model calls, or trust a project folder's own settings. An arm may change only
``defaultThinkingLevel`` and ``defaultTools``; every other key must be present with exactly
the value in `pinned_settings`, and no other key may be present.

``defaultProvider`` and ``defaultModel`` are the declaration's (`OWNED_KEYS`): each must be
present as text, launch writes ``target_options.provider`` and ``model`` there
(`declared_settings`), whatever the folder says, and an arm that changes either is refused.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from auto_hillclimb.adapters.common.memory import MEMORY_DIR, load_memory, memory_include
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER
from auto_hillclimb.adapters.common.skills import SKILLS_DIR, load_skills, skills_fingerprint
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Component, KeyOwner

__all__ = [
    "ALLOWED_TOOLS",
    "APPEND_FILE",
    "COMPONENTS",
    "FOLDERS",
    "OWNED_KEYS",
    "PROVIDER",
    "REQUIRED_TOOLS",
    "SETTINGS_FILE",
    "SURFACE_FILES",
    "SYSTEM_FILE",
    "THINKING_LEVELS",
    "PiHome",
    "declared_settings",
    "load_home",
    "pinned_settings",
]

APPEND_FILE: Final = "APPEND_SYSTEM.md"
SYSTEM_FILE: Final = "SYSTEM.md"
SETTINGS_FILE: Final = "settings.json"
#: Every file a variant may hold; ``SYSTEM.md`` may be absent.
SURFACE_FILES: Final[tuple[str, ...]] = (APPEND_FILE, SYSTEM_FILE, SETTINGS_FILE)
_REQUIRED_FILES: Final = (APPEND_FILE, SETTINGS_FILE)

#: The provider when a declaration names none; `PROVIDERS` is the allow-list.
PROVIDER: Final = DEFAULT_PROVIDER
#: The built-in tools a variant may enable on this machine. ``read``, ``write``, ``edit`` and
#: ``ls`` act on files only. ``grep`` and ``find`` are left out: without ripgrep and fd on the
#: child's ``PATH`` pi would download them from GitHub (it cannot here: it runs offline, so they
#: would only fail). ``bash`` runs commands and is never allowed on this machine.
ALLOWED_TOOLS: Final = frozenset({"read", "write", "edit", "ls"})
REQUIRED_TOOLS: Final = frozenset({"read", "write"})
THINKING_LEVELS: Final = frozenset({"off", "minimal", "low", "medium", "high", "xhigh", "max"})
_TUNABLE: Final = frozenset({"defaultThinkingLevel", "defaultTools"})
#: The keys of ``settings.json`` the declaration owns, and the target option that owns each.
OWNED_KEYS: Final = MappingProxyType({"defaultProvider": "provider", "defaultModel": "model"})


def pinned_settings() -> dict[str, JsonValue]:
    """The part of ``settings.json`` no arm may change and every folder must hold as it is.
    The provider and model are not here: they are the declaration's (`OWNED_KEYS`)."""
    return {
        # The default ``idle`` sends extra model calls to keep the prompt cache warm.
        "cacheWarming": "off",
        # Summarising the history is a second, unmetered kind of model call.
        "compaction": {"enabled": False},
        "enableAnalytics": False,
        # Never load a case folder's own ``.pi`` settings, extensions or prompts.
        "defaultProjectTrust": "never",
        # Nothing installed from npm or git, and no code or prompts loaded from elsewhere.
        "packages": [],
        "extensions": [],
        "skills": [],
        "prompts": [],
        "themes": [],
    }


def _settings_keys() -> dict[str, KeyOwner]:
    keys: dict[str, KeyOwner] = {"defaultThinkingLevel": "arm"}
    keys.update(dict.fromkeys(OWNED_KEYS, "declaration"))
    keys.update(dict.fromkeys(pinned_settings(), "pinned"))
    return keys


#: The pieces of a pi agent folder. ``settings.json`` holds two axes, so it is split by key:
#: ``defaultTools`` is the tools that are on, ``defaultThinkingLevel`` a setting.
COMPONENTS: Final[tuple[Component, ...]] = (
    Component(name="prompt", axis="instruction", include=(APPEND_FILE, SYSTEM_FILE)),
    Component(
        name="tools", axis="tool_set", include=(SETTINGS_FILE,), keys={"defaultTools": "arm"}
    ),
    Component(name="thinking", axis="config", include=(SETTINGS_FILE,), keys=_settings_keys()),
    Component(name="skills", axis="skill", include=(f"{SKILLS_DIR}/**",)),
    Component(
        name="memory", axis="memory_seed", include=(f"{MEMORY_DIR}/*.md",), state_class="per_cell"
    ),
)
#: The folders a variant may hold beside its files: each is a component's.
FOLDERS: Final[tuple[str, ...]] = (SKILLS_DIR, MEMORY_DIR)


class PiHome(BaseModel):
    """One variant's surface, read and checked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: What is appended to pi's prompt; "" is the explicit stock base (an empty file): pi's
    #: own prompt with no addendum. An arm may not empty it (`PiTarget._check_built`).
    append_system: str = ""
    #: The replacement head of the system prompt, or "" for pi's own.
    system: str = ""
    tools: tuple[str, ...] = Field(min_length=1)
    thinking: str
    settings_text: str
    #: The `OWNED_KEYS` as this folder says them; launch writes the declared values instead.
    owned: dict[str, str]
    #: The names of the skills under ``skills/``, and a hash over their files ("" for none).
    skills: tuple[str, ...] = ()
    skills_hash: str = ""
    #: The ``memory/`` notes as they are appended to the laid ``APPEND_SYSTEM.md`` ("" for none).
    memory: str = ""

    @property
    def fingerprint(self) -> str:
        body: list[JsonValue] = [self.append_system, self.system, list(self.tools), self.thinking]
        if self.skills_hash:
            body.append({"skills": self.skills_hash})
        if self.memory:
            body.append({"memory": self.memory})
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def _text(root: Path, name: str) -> str:
    path = root / name
    if not path.is_file() or path.is_symlink():
        raise TargetError(f"the pi agent folder has no file {name}")
    return path.read_text("utf-8")


def declared_settings(settings_text: str, model: str, provider: str) -> str:
    """``settings.json`` as pi is given it: the folder's text with ``defaultProvider`` and
    ``defaultModel`` set to the declared ``provider`` and ``model``. A folder that already says
    them is returned unchanged, byte for byte."""
    settings = json.loads(settings_text)
    declared = {"defaultProvider": provider, "defaultModel": model}
    if all(settings.get(key) == value for key, value in declared.items()):
        return settings_text
    settings.update(declared)
    return json.dumps(settings, indent=2) + "\n"


def load_home(root: Path) -> PiHome:
    """Read the surface files under ``root``. A file that is missing or malformed, a file
    that is not on the surface, or a ``settings.json`` that says more than a variant may, is
    a `TargetError`: the variant cannot be built."""
    strays = sorted(
        relative
        for path in root.rglob("*")
        if (relative := path.relative_to(root).as_posix()) not in SURFACE_FILES
        and not path.is_dir()
        and relative.split("/")[0] not in FOLDERS
    ) + sorted(path.name for path in root.iterdir() if path.is_dir() and path.name not in FOLDERS)
    if strays:
        raise TargetError(
            f"the pi agent folder may hold only {', '.join(SURFACE_FILES)} and the folders "
            f"{', '.join(FOLDERS)}; not: " + ", ".join(strays)
        )
    skills = load_skills(root)
    if not (root / APPEND_FILE).is_file():
        # Missing is a wrong or incomplete folder; stock is said with an empty file.
        raise TargetError(
            f"the pi agent folder has no file {APPEND_FILE}; for pi's own prompt with nothing "
            "appended, add it as an empty file"
        )
    append = _text(root, APPEND_FILE).strip()
    system = _text(root, SYSTEM_FILE).strip() if (root / SYSTEM_FILE).exists() else ""
    if (root / SYSTEM_FILE).exists() and not system:
        raise TargetError(f"{SYSTEM_FILE} is empty: delete it to use pi's own prompt")
    settings_text = _text(root, SETTINGS_FILE)
    try:
        settings = json.loads(settings_text)
    except json.JSONDecodeError as exc:
        raise TargetError(f"{SETTINGS_FILE} is not valid JSON: {exc}") from exc
    if not isinstance(settings, dict):
        raise TargetError(f"{SETTINGS_FILE} must be an object")
    pinned = pinned_settings()
    unknown = sorted(str(key) for key in settings if key not in {*pinned, *_TUNABLE, *OWNED_KEYS})
    if unknown:
        raise TargetError(f"{SETTINGS_FILE} holds keys a variant may not set: {', '.join(unknown)}")
    moved = sorted(key for key, value in pinned.items() if settings.get(key) != value)
    if moved:
        raise TargetError(
            f"{SETTINGS_FILE} must keep these keys exactly as the base agent folder has them: "
            + ", ".join(moved)
        )
    owned = {key: settings.get(key) for key in OWNED_KEYS}
    if not all(isinstance(value, str) and value for value in owned.values()):
        raise TargetError(
            f"{SETTINGS_FILE}: {' and '.join(OWNED_KEYS)} must each be a name; launch writes "
            "target_options.provider and target_options.model there"
        )
    tools = settings.get("defaultTools")
    if (
        not isinstance(tools, list)
        or not tools
        or not all(isinstance(tool, str) for tool in tools)
        or len(set(tools)) != len(tools)
    ):
        raise TargetError(f"{SETTINGS_FILE}: defaultTools must be a list of tool names")
    refused = sorted(set(tools) - ALLOWED_TOOLS)
    if refused or not set(tools) >= REQUIRED_TOOLS:
        raise TargetError(
            f"{SETTINGS_FILE}: defaultTools must include {', '.join(sorted(REQUIRED_TOOLS))} "
            f"and may add only {', '.join(sorted(ALLOWED_TOOLS - REQUIRED_TOOLS))}"
            + (f"; refused: {', '.join(refused)}" if refused else "")
        )
    thinking = settings.get("defaultThinkingLevel")
    if thinking not in THINKING_LEVELS:
        raise TargetError(
            f"{SETTINGS_FILE}: defaultThinkingLevel must be one of "
            + ", ".join(sorted(THINKING_LEVELS))
        )
    return PiHome(
        append_system=append,
        system=system,
        tools=tuple(tools),
        thinking=str(thinking),
        settings_text=settings_text,
        owned={key: str(value) for key, value in owned.items()},
        skills=tuple(s.name for s in skills),
        skills_hash=skills_fingerprint(skills),
        memory=memory_include(load_memory(root)),
    )
