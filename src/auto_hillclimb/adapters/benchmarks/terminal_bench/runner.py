"""How one Terminal-Bench 2 task is built, verified and read, following the benchmark's own
runner (the ``harbor`` framework) step for step. Pure functions: commands and parsers.

    build     ``docker build`` of the task's ``environment/`` folder, for this machine's own
              architecture (harbor's ``--force-build``; the images the authors published are
              for amd64 only)
    start     the image started doing nothing, with the task's processor and memory limits
    verify    reward files removed; ``tests/`` copied to ``/tests``; ``/tests/test.sh`` run by
              ``bash -c`` in the image's working directory with its output kept in
              ``/logs/verifier/test-stdout.txt``; ``/logs/verifier`` copied out
    reward    ``reward.json`` if the script wrote one, else ``reward.txt``: one number. The
              task passes when it is 1
    oracle    ``solution/`` copied to ``/solution`` and ``/solution/solve.sh`` run the same
              way. Used only to check the scorer, never in a container an agent runs in
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.benchmarks.terminal_bench.task import (
    SOLVE_SCRIPT,
    TEST_SCRIPT,
    TerminalBenchTask,
)
from auto_hillclimb.adapters.common.docker import DOCKER, LABEL, exec_command
from auto_hillclimb.core.errors import BenchmarkError

__all__ = [
    "AGENT_LOGS",
    "CTRF_FILE",
    "ORACLE_ENV",
    "REWARD_JSON",
    "REWARD_TEXT",
    "SOLUTION_DIR",
    "TESTS_DIR",
    "TEST_STDOUT",
    "VERIFIER_LOGS",
    "TestResult",
    "build_command",
    "clear_rewards_command",
    "copy_out_command",
    "environment_hash",
    "image_present_command",
    "image_tag",
    "logs_command",
    "oracle_command",
    "read_reward",
    "read_tests",
    "unpack_command",
    "verify_command",
]

AGENT_LOGS: Final = "/logs/agent"
VERIFIER_LOGS: Final = "/logs/verifier"
ARTIFACT_LOGS: Final = "/logs/artifacts"
TESTS_DIR: Final = "/tests"
SOLUTION_DIR: Final = "/solution"
REWARD_TEXT: Final = "reward.txt"
REWARD_JSON: Final = "reward.json"
TEST_STDOUT: Final = "test-stdout.txt"
CTRF_FILE: Final = "ctrf.json"
ORACLE_ENV: Final = {"DEBIAN_FRONTEND": "noninteractive"}

TestResult = tuple[str, str]


def _files(folder: Path) -> list[list[str]]:
    return [
        [path.relative_to(folder).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()]
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    ]


def environment_hash(task: TerminalBenchTask) -> str:
    """The identity of what the task's image is built from."""
    body = json.dumps(_files(task.environment_dir))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def image_tag(task: TerminalBenchTask) -> str:
    return f"auto-hillclimb/tb2-{task.id}:{environment_hash(task)[:12]}"


def image_present_command(tag: str) -> list[str]:
    return [DOCKER, "image", "inspect", "--format", "{{.Id}}", tag]


def build_command(task: TerminalBenchTask, tag: str) -> list[str]:
    """Build the task's image from its own Dockerfile. No build argument and no secret is
    ever passed: the build sees the task's ``environment/`` folder and nothing else."""
    return [
        DOCKER,
        "build",
        "--label",
        LABEL,
        "--label",
        f"auto-hillclimb.task={task.id}",
        "--tag",
        tag,
        str(task.environment_dir),
    ]


def logs_command(container: str) -> list[str]:
    return exec_command(
        container, ["mkdir", "-p", AGENT_LOGS, VERIFIER_LOGS, ARTIFACT_LOGS], user="root"
    )


def clear_rewards_command(container: str) -> list[str]:
    return exec_command(
        container,
        ["rm", "-f", "--", f"{VERIFIER_LOGS}/{REWARD_TEXT}", f"{VERIFIER_LOGS}/{REWARD_JSON}"],
        user="root",
    )


def unpack_command(container: str, target: str) -> list[str]:
    """Unpack a tar stream on standard input into ``target``, then make its scripts
    runnable."""
    script = f"mkdir -p {target} && tar -xf - -C {target} && chmod -R +x {target}/*.sh"
    return exec_command(container, ["sh", "-c", script], user="root", stdin=True)


def _scripted(container: str, script: str, log: str, env: dict[str, str]) -> list[str]:
    try:
        return exec_command(container, ["bash", "-c", f"({script}) > {log} 2>&1"], env=env)
    except ValueError as exc:
        raise BenchmarkError(f"the task's script cannot be run by this runner: {exc}") from exc


def verify_command(container: str, task: TerminalBenchTask) -> list[str]:
    return _scripted(
        container,
        f"{TESTS_DIR}/{TEST_SCRIPT}",
        f"{VERIFIER_LOGS}/{TEST_STDOUT}",
        dict(task.verifier_env),
    )


def oracle_command(container: str, task: TerminalBenchTask) -> list[str]:
    return _scripted(
        container,
        f"{SOLUTION_DIR}/{SOLVE_SCRIPT}",
        f"{AGENT_LOGS}/oracle.txt",
        {**ORACLE_ENV, **task.solution_env},
    )


def copy_out_command(container: str, dest: Path) -> list[str]:
    """Copy what the verifier wrote to a folder of this machine."""
    return [DOCKER, "cp", f"{container}:{VERIFIER_LOGS}/.", str(dest)]


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise BenchmarkError(f"{where} does not hold a finite number: {value!r}")
    return float(value)


def read_reward(verifier_dir: Path) -> float:
    """The reward the task's tests wrote: ``reward.json`` first, then ``reward.txt``.

    Raises:
        BenchmarkError: Neither file is there, or what is there is not one finite number. A
            run with no readable reward was not marked, which is not the same as a fail.
    """
    as_json, as_text = verifier_dir / REWARD_JSON, verifier_dir / REWARD_TEXT
    if as_json.is_file():
        try:
            loaded = json.loads(as_json.read_text("utf-8"))
        except ValueError as exc:
            raise BenchmarkError(f"{REWARD_JSON} is not JSON: {exc}") from exc
        if isinstance(loaded, dict):
            if "reward" not in loaded and len(loaded) != 1:
                raise BenchmarkError(f"{REWARD_JSON} holds several rewards and none is `reward`")
            loaded = loaded["reward"] if "reward" in loaded else next(iter(loaded.values()))
        return _number(loaded, REWARD_JSON)
    if as_text.is_file():
        text = as_text.read_text("utf-8").strip()
        try:
            return _number(float(text), REWARD_TEXT)
        except ValueError as exc:
            raise BenchmarkError(f"{REWARD_TEXT} does not hold a number: {text[:80]!r}") from exc
    raise BenchmarkError("the task's tests wrote no reward file")


def read_tests(verifier_dir: Path) -> tuple[TestResult, ...]:
    """Each test's name and status from the report the task's tests wrote (``ctrf.json``),
    in the report's order. Empty when the task writes none or it cannot be read."""
    try:
        loaded = json.loads((verifier_dir / CTRF_FILE).read_text("utf-8"))
        tests = loaded["results"]["tests"]
    except (OSError, ValueError, KeyError, TypeError):
        return ()
    if not isinstance(tests, list):
        return ()
    return tuple(
        (str(test.get("name", "")), str(test.get("status", "")))
        for test in tests
        if isinstance(test, dict) and test.get("name")
    )
