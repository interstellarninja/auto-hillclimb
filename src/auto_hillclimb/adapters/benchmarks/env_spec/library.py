"""The one module that reaches the environment spec's library, and what is read from it.

The library is an optional extra: nothing here imports it at module level, so the package
installs, imports and tests without it. `import_spec` loads it on first use and refuses the
climb with the install line when it is missing.

What the bridge reads of the spec (the stub in the tests copies exactly this):

    Taskset, Task, Env, TasksetConfig        the classes an environment's package exports
    Taskset.task_type(), .toolsets(config)   the task class; tools shared across tasks
    Task.NEEDS_CONTAINER, .toolsets(config)  a container; tools per task
    task.data (prompt, system_prompt, id, name, idx), task.key, task.config.judges
    task.hooks("metric" | "reward"), task.deployment_spec(), await task.score(trace)
    Trace, TraceTask, AgentInfo, AgentConfig, MessageNode, SystemMessage, UserMessage,
    AssistantMessage                         to build the trace a reply is scored on
    trace.rewards (name -> {score, weight} or None), trace.reward, trace.metrics,
    trace.extra_usage, trace.info            what scoring recorded
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
import re
import typing
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from types import ModuleType
from typing import Any, Final

from auto_hillclimb.core.errors import ClimbRefused

__all__ = [
    "BUILT_AGAINST",
    "DISTRIBUTION",
    "EXTRA",
    "SPEC_MODULE",
    "Environment",
    "calls_a_judge",
    "concrete_config",
    "hook_source",
    "import_environment",
    "import_spec",
    "needs_a_runtime",
    "source_hash",
    "spec_version",
]

#: The module the spec lives in.
SPEC_MODULE: Final = "verifiers.v1"
#: The distribution that ships it, and the extra of this package that installs it.
DISTRIBUTION: Final = "verifiers"
EXTRA: Final = "verifiers"
#: The commit of the spec this bridge was built and checked against.
BUILT_AGAINST: Final = "107c09f3c7902e6e0d01810e0afecb63d93ee1cd"

#: Parameters a scoring hook may ask for that exist only when the library runs the case in
#: its own box.
_RUNTIME_PARAMETERS: Final = ("runtime", "deployment")


def import_spec(name: str = SPEC_MODULE) -> ModuleType:
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise ClimbRefused(
            f"the env_spec benchmark needs the `{EXTRA}` extra (uv sync --extra {EXTRA}): {exc}"
        ) from exc


def spec_version() -> str | None:
    """The installed library's version, or None when it is not installed (a stub)."""
    try:
        return metadata.version(DISTRIBUTION)
    except metadata.PackageNotFoundError:
        return None


class Environment:
    """One environment's package, resolved: its taskset class and its module."""

    def __init__(self, name: str, module: ModuleType, taskset: type[Any]) -> None:
        self.name = name
        self.module = module
        self.taskset = taskset


def _exports(module: ModuleType) -> list[Any]:
    names = getattr(module, "__all__", None)
    if names is None:
        raise ClimbRefused(f"environment {module.__name__} exports nothing through __all__")
    return [getattr(module, name, None) for name in names]


def import_environment(spec: ModuleType, name: str) -> Environment:
    """The installed package named ``name`` (``-`` read as ``_``), or the library's own
    bundled taskset of that name. Refused when it exports no taskset, several, or its own
    episode runner: an environment with a runner drives the agent itself."""
    module_name = name.replace("-", "_").lower()
    bundled = f"{spec.__name__}.tasksets.{module_name}"
    try:
        target = bundled if importlib.util.find_spec(bundled) else module_name
    except ModuleNotFoundError:
        target = module_name
    try:
        module = importlib.import_module(target)
    except ImportError as exc:
        raise ClimbRefused(
            f"environment {name!r} is not installed (tried to import {target!r}): {exc}"
        ) from exc
    exported = [obj for obj in _exports(module) if isinstance(obj, type)]
    runners = [obj.__name__ for obj in exported if issubclass(obj, spec.Env)]
    if runners:
        raise ClimbRefused(
            f"environment {name!r} exports its own episode runner ({', '.join(runners)}): it "
            "drives the agent itself (a scripted user, several agents or a game), and this "
            "bridge hands a target one prompt and scores one reply"
        )
    tasksets = [
        obj for obj in exported if issubclass(obj, spec.Taskset) and obj is not spec.Taskset
    ]
    if len(tasksets) != 1:
        raise ClimbRefused(
            f"environment {name!r} exports {len(tasksets)} tasksets through __all__; "
            "it must export exactly one"
        )
    return Environment(name, module, tasksets[0])


def concrete_config(cls: type[Any], base: type[Any]) -> type[Any]:
    """The config class a generic taskset is parameterised with (``Taskset[Task, Config]``),
    found by walking its bases; ``base`` when none names one."""
    for klass in cls.__mro__:
        for parent in getattr(klass, "__orig_bases__", ()):
            for arg in typing.get_args(parent):
                if isinstance(arg, type) and issubclass(arg, base):
                    return arg
    return base


def needs_a_runtime(fn: Callable[..., Any]) -> bool:
    """A hook asking for the library's own box, which a reply scored here does not have."""
    parameters = inspect.signature(fn).parameters
    return any(
        (param := parameters.get(name)) is not None and param.default is inspect.Parameter.empty
        for name in _RUNTIME_PARAMETERS
    )


def hook_source(fn: Callable[..., Any]) -> str:
    """The source of a scoring hook, or its qualified name when it has none to read."""
    target = inspect.unwrap(getattr(fn, "__func__", fn))
    try:
        return inspect.getsource(target)
    except (OSError, TypeError):
        return f"{getattr(target, '__module__', '?')}.{getattr(target, '__qualname__', target)}"


_JUDGE = re.compile(r"\bJudge\b|\bplugged_judges\b|\.evaluate\(")


def calls_a_judge(source: str) -> bool:
    return _JUDGE.search(source) is not None


def source_hash(module: ModuleType) -> str:
    """A hash of every Python file of the environment's package (its module file when it is
    not a package), read now: an edit after the declaration shows."""
    digest = hashlib.sha256()
    folders = list(getattr(module, "__path__", []))
    if folders:
        for folder in folders:
            root = Path(folder)
            for path in sorted(root.rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                digest.update(path.relative_to(root).as_posix().encode("utf-8"))
                digest.update(path.read_bytes())
        return digest.hexdigest()
    file = getattr(module, "__file__", None)
    if file:
        digest.update(Path(file).read_bytes())
        return digest.hexdigest()
    # A module with no file (built in memory): its exported classes' source.
    for obj in _exports(module):
        if isinstance(obj, type):
            try:
                digest.update(inspect.getsource(obj).encode("utf-8"))
            except (OSError, TypeError):
                digest.update(f"{obj.__module__}.{obj.__qualname__}".encode())
    return digest.hexdigest()
