"""One Terminal-Bench 2 task, read from its folder.

    <task>/task.toml            the timeouts, the resources, the verifier's environment
    <task>/instruction.md       what the agent is asked, word for word
    <task>/environment/         the Dockerfile the task's container is built from
    <task>/tests/test.sh        run in the container after the agent; it writes the reward
    <task>/solution/solve.sh    the reference solution: never shown to an agent

A task this runner cannot run the way the benchmark means it (several containers, a
graphics processor, another operating system, no network) is refused when it is read.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from auto_hillclimb.core.errors import BenchmarkError

__all__ = [
    "DOCKERFILE",
    "INSTRUCTION_FILE",
    "SOLVE_SCRIPT",
    "TASK_FILE",
    "TEST_SCRIPT",
    "TerminalBenchTask",
    "load_task",
]

TASK_FILE: Final = "task.toml"
INSTRUCTION_FILE: Final = "instruction.md"
DOCKERFILE: Final = "Dockerfile"
TEST_SCRIPT: Final = "test.sh"
SOLVE_SCRIPT: Final = "solve.sh"
_TASK_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_ENV_NAME: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class TerminalBenchTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    task_dir: Path
    #: The whole of ``instruction.md``: the agent's prompt.
    instruction: str = Field(min_length=1)
    difficulty: str = ""
    category: str = ""
    agent_timeout_s: float = Field(gt=0.0)
    verifier_timeout_s: float = Field(gt=0.0)
    build_timeout_s: float = Field(gt=0.0)
    cpus: float = Field(gt=0.0)
    memory_mb: int = Field(ge=1)
    #: The image the benchmark's authors published for the task, if any.
    docker_image: str | None = None
    verifier_env: dict[str, str] = Field(default_factory=dict)
    solution_env: dict[str, str] = Field(default_factory=dict)

    @property
    def environment_dir(self) -> Path:
        return self.task_dir / "environment"

    @property
    def tests_dir(self) -> Path:
        return self.task_dir / "tests"

    @property
    def solution_dir(self) -> Path:
        return self.task_dir / "solution"


def _table(config: dict[str, Any], name: str) -> dict[str, Any]:
    value = config.get(name)
    return value if isinstance(value, dict) else {}


def _env(table: dict[str, Any], what: str, task_id: str) -> dict[str, str]:
    env = _table(table, "env")
    bad = sorted(k for k, v in env.items() if not _ENV_NAME.fullmatch(k) or not isinstance(v, str))
    if bad:
        raise BenchmarkError(f"{task_id}: {what}.env has entries that are not text: {bad}")
    if any("${" in value for value in env.values()):
        raise BenchmarkError(
            f"{task_id}: {what}.env takes a value from this machine's environment, which "
            "this runner does not hand to a task"
        )
    return {str(k): str(v) for k, v in env.items()}


def _megabytes(environment: dict[str, Any]) -> int:
    if isinstance(environment.get("memory_mb"), int):
        return int(environment["memory_mb"])
    text = str(environment.get("memory", "2G")).strip().upper()
    match = re.fullmatch(r"(\d+)\s*([GM])B?", text)
    if not match:
        raise BenchmarkError(f"cannot read the task's memory limit: {text!r}")
    return int(match.group(1)) * (1024 if match.group(2) == "G" else 1)


def load_task(root: Path, task_id: str) -> TerminalBenchTask:
    """Read ``<root>/<task_id>``.

    Raises:
        BenchmarkError: The name is malformed, a file the format requires is missing, or the
            task needs something this runner does not provide.
    """
    if not _TASK_ID.fullmatch(task_id):
        raise BenchmarkError(f"not a Terminal-Bench task name: {task_id!r}")
    task_dir = root / task_id
    try:
        config = tomllib.loads((task_dir / TASK_FILE).read_text("utf-8"))
        instruction = (task_dir / INSTRUCTION_FILE).read_text("utf-8")
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BenchmarkError(f"{task_id} cannot be read under {root.name}: {exc}") from exc
    environment = _table(config, "environment")
    agent, verifier = _table(config, "agent"), _table(config, "verifier")
    metadata = _table(config, "metadata")
    unsupported = [
        reason
        for wrong, reason in (
            (not (task_dir / "environment" / DOCKERFILE).is_file(), "it has no Dockerfile"),
            (
                (task_dir / "environment" / "docker-compose.yaml").exists(),
                "it needs more than one container",
            ),
            (not (task_dir / "tests" / TEST_SCRIPT).is_file(), f"it has no tests/{TEST_SCRIPT}"),
            (str(environment.get("os", "linux")).lower() != "linux", "it is not a Linux task"),
            (bool(environment.get("gpus")), "it needs a graphics processor"),
            (environment.get("allow_internet") is False, "it must run without a network"),
            (bool(environment.get("mcp_servers")), "it needs MCP servers"),
            (bool(config.get("steps")), "it has more than one step"),
            (bool(agent.get("user")) or bool(verifier.get("user")), "it names its own users"),
            (bool(environment.get("workdir")), "it overrides the image's working directory"),
        )
        if wrong
    ]
    if unsupported:
        raise BenchmarkError(f"{task_id} is not supported by this runner: {'; '.join(unsupported)}")
    try:
        return TerminalBenchTask(
            id=task_id,
            task_dir=task_dir,
            instruction=instruction,
            difficulty=str(metadata.get("difficulty", "")),
            category=str(metadata.get("category", "")),
            agent_timeout_s=float(agent.get("timeout_sec", 0.0)),
            verifier_timeout_s=float(verifier.get("timeout_sec", 0.0)),
            build_timeout_s=float(environment.get("build_timeout_sec", 600.0)),
            cpus=float(environment.get("cpus", 1)),
            memory_mb=_megabytes(environment),
            docker_image=str(environment["docker_image"])
            if environment.get("docker_image")
            else None,
            verifier_env=_env(verifier, "verifier", task_id),
            solution_env=_env(_table(config, "solution"), "solution", task_id),
        )
    except ValueError as exc:
        raise BenchmarkError(
            f"{task_id}: {TASK_FILE} is not a task this runner reads: {exc}"
        ) from exc
