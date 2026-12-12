"""Terminal-Bench 2 as a `BenchmarkAdapter`: each task in its own container, marked by its own
tests.

    cases(split)   one case per declared task; ``search`` tasks are the engine's full run,
                   ``held_out`` tasks its held-out set, and there is no spike run unless the
                   benchmark is set up with one: then the search tasks are the spike run
                   too, so an arm's first trial of each is run before its other trials
    stage          the task's image built if it is not there, a container started from it
                   with the task's limits, and the task's instruction as the prompt. The
                   staged case carries the container as its `Environment`
    score          the task's tests run in that container the way the benchmark runs them,
                   and the reward they wrote read: the criterion ``task`` is the benchmark's
                   verdict, and each test of the task's report is a criterion beside it
    release        the container removed

No solution file is ever copied into a container an agent runs in; `check` copies it into a
container of its own to prove the scorer. Nothing here holds or passes a credential.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from auto_hillclimb.adapters.benchmarks.terminal_bench import runner
from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import load_record
from auto_hillclimb.adapters.benchmarks.terminal_bench.task import (
    INSTRUCTION_FILE,
    SOLVE_SCRIPT,
    TASK_FILE,
    TEST_SCRIPT,
    TerminalBenchTask,
    load_task,
)
from auto_hillclimb.adapters.common.docker import (
    Docker,
    Done,
    Volume,
    remove_command,
    run_command,
    tar_bytes,
)
from auto_hillclimb.adapters.common.trace import REDACTED, environment_secrets
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.leaks import MIN_MARKER_CHARS, LeakMarkers
from auto_hillclimb.core.reward import TASK_CRITERION
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    CriterionResult,
    Environment,
    Limits,
    RunOutcome,
    Split,
    Verdict,
)

__all__ = [
    "CONTAINER_PREFIX",
    "SCORE_FILE",
    "SCORING_VERSION",
    "VERIFIER_DIR",
    "TerminalBenchBenchmark",
    "TerminalBenchSplit",
]

TerminalBenchSplit = Literal["search", "held_out"]

#: Names the scoring rules in the scorer hash. Change it when a rule here or in runner.py
#: changes.
SCORING_VERSION: Final = "terminal-bench-scoring-1"
CONTAINER_PREFIX: Final = "ahc-tb2-"
SCORE_FILE: Final = "score.json"
#: In the cell's folder: what the task's tests wrote (their output, their report, the reward).
VERIFIER_DIR: Final = "verifier"

#: Kept of the container's life after the agent's and the verifier's own time.
_LIFETIME_MARGIN_S: Final = 600.0
_SHORT_S: Final = 60.0
_READY_TRIES: Final = 20
_STDOUT_TAIL: Final = 1_500
_STATUS: Final[dict[str, Verdict]] = {"passed": "pass", "failed": "fail"}


@dataclass(frozen=True)
class _Live:
    task: TerminalBenchTask
    container: str


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TerminalBenchBenchmark:
    def __init__(
        self,
        root: Path,
        tasks: Sequence[str],
        *,
        held_out: Sequence[str] = (),
        volumes: Sequence[Volume] = (),
        docker: Docker | None = None,
        max_memory_mb: int = 4096,
        owner: int | None = None,
        spike_stage: bool = False,
    ) -> None:
        """
        Args:
            root: A checkout made by ``auto-hillclimb bench fetch terminal-bench``.
            tasks: Every task this benchmark holds, by folder name.
            held_out: The tasks among them kept out of the search.
            volumes: Named volumes mounted read-only in every task container: what a
                target's agent needs to be there (its runtime).
            max_memory_mb: A task that asks for more memory than this is refused.
            owner: The process containers are labelled as belonging to; None is this one.
            spike_stage: The search tasks are the engine's spike run as well as its full
                stage: one trial of each comes first, and the engine's gate reads it.
        """
        if not tasks:
            raise BenchmarkError("a Terminal-Bench benchmark needs at least one task")
        unknown = sorted(set(held_out) - set(tasks))
        if unknown:
            raise BenchmarkError(f"held-out tasks not among the tasks: {', '.join(unknown)}")
        self._root = root
        self._tasks = tuple(dict.fromkeys(tasks))
        self._held_out = frozenset(held_out)
        self._volumes = tuple(volumes)
        self._docker = docker or Docker()
        self._max_memory_mb = max_memory_mb
        self._owner = os.getpid() if owner is None else owner
        self._spike_stage = spike_stage
        self._live: dict[str, _Live] = {}
        self._swept = False

    def leak_markers(self) -> LeakMarkers:
        """A task's tests and its reference solution: their paths, and each reference
        solution's whole text. Neither may reach a proposer."""
        solutions: list[str] = []
        for task_id in self._tasks:
            script = self.task(task_id).solution_dir / SOLVE_SCRIPT
            if script.is_file():
                text = script.read_text("utf-8", errors="replace").strip()
                if len(text) >= MIN_MARKER_CHARS:
                    solutions.append(text)
        return LeakMarkers(
            strings=tuple(dict.fromkeys(solutions)),
            globs=(f"solution/{SOLVE_SCRIPT}", f"tests/{TEST_SCRIPT}"),
        )

    def split_of(self, task_id: str) -> TerminalBenchSplit:
        return "held_out" if task_id in self._held_out else "search"

    def task(self, task_id: str) -> TerminalBenchTask:
        if task_id not in self._tasks:
            raise BenchmarkError(f"{task_id} is not a task of this benchmark")
        return load_task(self._root, task_id)

    def cases(self, split: Split) -> tuple[Case, ...]:
        if split == "spike" and not self._spike_stage:
            return ()
        wanted: TerminalBenchSplit = "held_out" if split == "held_out" else "search"
        cases: list[Case] = []
        for task_id in self._tasks:
            if self.split_of(task_id) != wanted:
                continue
            task = self.task(task_id)
            cases.append(
                Case(
                    id=task_id,
                    prompt=task.instruction,
                    split=split,
                    metadata={
                        "terminal_bench_split": wanted,
                        "difficulty": task.difficulty,
                        "category": task.category,
                        "agent_timeout_s": task.agent_timeout_s,
                        "verifier_timeout_s": task.verifier_timeout_s,
                    },
                )
            )
        return tuple(cases)

    def _must(self, done: Done, what: str) -> Done:
        if not done.ok:
            why = "timed out" if done.timed_out else f"failed: {done.tail}"
            raise BenchmarkError(f"{what} {why}")
        return done

    def _ensure_image(self, task: TerminalBenchTask) -> str:
        tag = runner.image_tag(task)
        if self._docker.run(runner.image_present_command(tag), timeout_s=_SHORT_S).ok:
            return tag
        self._must(
            self._docker.run(runner.build_command(task, tag), timeout_s=task.build_timeout_s),
            f"building the image of {task.id}",
        )
        return tag

    def _start(self, task: TerminalBenchTask) -> str:
        if task.memory_mb > self._max_memory_mb:
            raise BenchmarkError(
                f"{task.id} asks for {task.memory_mb} MB of memory; this benchmark was set up "
                f"to give a task at most {self._max_memory_mb} MB"
            )
        if not self._swept:
            self._docker.sweep()
            self._swept = True
        tag = self._ensure_image(task)
        name = f"{CONTAINER_PREFIX}{self._owner}-{task.id}-{secrets.token_hex(4)}"
        command = run_command(
            tag,
            name,
            memory_mb=task.memory_mb,
            cpus=task.cpus,
            lifetime_s=task.agent_timeout_s + task.verifier_timeout_s + _LIFETIME_MARGIN_S,
            owner=self._owner,
            volumes=self._volumes,
            labels={"auto-hillclimb.task": task.id},
        )
        try:
            self._must(self._docker.run(command, timeout_s=_SHORT_S), f"starting {task.id}")
            for attempt in range(_READY_TRIES):
                if self._docker.run([*self._exec(name), "true"], timeout_s=_SHORT_S).ok:
                    break
                if attempt + 1 == _READY_TRIES:
                    raise BenchmarkError(f"the container of {task.id} never took a command")
                time.sleep(0.5)
            self._must(
                self._docker.run(runner.logs_command(name), timeout_s=_SHORT_S),
                f"preparing the container of {task.id}",
            )
        except BaseException:
            self._docker.run(remove_command(name), timeout_s=_SHORT_S)
            raise
        return name

    @staticmethod
    def _exec(container: str) -> list[str]:
        return ["docker", "exec", container]

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        """Start the task's container. The prompt is the task's instruction, unchanged."""
        task = self.task(case.id)
        workdir.mkdir(parents=True, exist_ok=True)
        container = self._start(task)
        self._live[str(workdir)] = _Live(task, container)
        try:
            where = self._must(
                self._docker.run([*self._exec(container), "pwd"], timeout_s=_SHORT_S),
                f"reading the working directory of {task.id}",
            ).stdout.strip()
        except BaseException:
            self._remove(str(workdir))
            raise
        return CaseInput(
            case_id=case.id,
            prompt=task.instruction,
            workdir=str(workdir),
            container=Environment(
                container=container,
                workdir=where or "/",
                agent_timeout_s=task.agent_timeout_s,
            ),
        )

    def _remove(self, workdir: str) -> None:
        live = self._live.pop(workdir, None)
        if live is not None:
            self._docker.run(remove_command(live.container), timeout_s=_SHORT_S)

    def release(self, staged: CaseInput) -> None:
        self._remove(staged.workdir)

    def _upload(self, container: str, folder: Path, target: str, what: str) -> None:
        self._must(
            self._docker.run(
                runner.unpack_command(container, target),
                timeout_s=_SHORT_S,
                stdin=tar_bytes(folder),
            ),
            f"copying {what} into the container",
        )

    def _verify(self, live: _Live, workdir: Path) -> CaseScore:
        task, container = live.task, live.container
        self._must(
            self._docker.run(runner.clear_rewards_command(container), timeout_s=_SHORT_S),
            "clearing old rewards",
        )
        self._upload(container, task.tests_dir, runner.TESTS_DIR, "the task's tests")
        ran = self._docker.run(
            runner.verify_command(container, task), timeout_s=task.verifier_timeout_s
        )
        out = workdir / VERIFIER_DIR
        out.mkdir(parents=True, exist_ok=True)
        self._must(
            self._docker.run(runner.copy_out_command(container, out), timeout_s=_SHORT_S),
            "copying out what the task's tests wrote",
        )
        self._scrub(out)
        if ran.timed_out:
            raise BenchmarkError(
                f"the tests of {task.id} did not end within {task.verifier_timeout_s:g}s"
            )
        reward = runner.read_reward(out)
        tests = runner.read_tests(out)
        passed = reward >= 1.0
        stdout = out / runner.TEST_STDOUT
        tail = stdout.read_text("utf-8", "replace")[-_STDOUT_TAIL:] if stdout.is_file() else ""
        (workdir / SCORE_FILE).write_text(
            json.dumps(
                {
                    "task": task.id,
                    "reward": reward,
                    "passed": passed,
                    "tests": [{"name": name, "status": status} for name, status in tests],
                },
                indent=1,
            )
            + "\n",
            "utf-8",
        )
        return CaseScore(
            criteria=(
                CriterionResult(
                    id=TASK_CRITERION,
                    verdict="pass" if passed else "fail",
                    reason=f"the task's tests wrote a reward of {reward:g}"
                    + ("" if passed else f"; the end of their output:\n{tail}"),
                ),
                *(
                    CriterionResult(
                        id=f"test:{name}",
                        verdict=_STATUS.get(status, "ungraded"),
                        reason=f"reported as {status}",
                    )
                    for name, status in tests
                ),
            ),
            cost_usd=0.0,
        )

    @staticmethod
    def _scrub(folder: Path) -> list[str]:
        """Replace any credential's value in what was copied out of the container: a task's
        tests print what they find, and an agent ran there with a key in its process."""
        found = [secret.encode("utf-8") for secret in environment_secrets()]
        changed: list[str] = []
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
            body = path.read_bytes()
            clean = body
            for secret in found:
                clean = clean.replace(secret, REDACTED.encode("utf-8"))
            if clean != body:
                path.write_bytes(clean)
                changed.append(path.relative_to(folder).as_posix())
        return changed

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        live = self._live.get(outcome.workdir or "")
        if live is None or outcome.workdir is None:
            raise BenchmarkError(f"{case.id} has no running container to run its tests in")
        return await asyncio.to_thread(self._verify, live, Path(outcome.workdir))

    def check(self, task_id: str, workdir: Path, *, reference: bool) -> CaseScore:
        """Mark a container no agent has touched: with ``reference`` after running the task's
        own solution in it (a pass is expected), without it as it was built (a fail is)."""
        task = self.task(task_id)
        staged = self.stage(Case(id=task_id, prompt=task.instruction), workdir)
        try:
            live = self._live[staged.workdir]
            if reference:
                self._upload(live.container, task.solution_dir, runner.SOLUTION_DIR, "the solution")
                solved = self._docker.run(
                    runner.oracle_command(live.container, task), timeout_s=task.agent_timeout_s
                )
                if solved.timed_out:
                    raise BenchmarkError(f"the solution of {task_id} did not end in time")
            return self._verify(live, workdir)
        finally:
            self.release(staged)

    def content_hash(self) -> str:
        """The pinned commit and, for each task, its manifest, its instruction and every file
        its image is built from."""
        record = load_record(self._root)
        body: list[object] = [record.url, record.commit]
        for task_id in self._tasks:
            task = self.task(task_id)
            body.append(
                [
                    task_id,
                    self.split_of(task_id),
                    _sha256(task.task_dir / TASK_FILE),
                    _sha256(task.task_dir / INSTRUCTION_FILE),
                    runner.environment_hash(task),
                ]
            )
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()

    def scorer_hash(self) -> str:
        """The scoring rules and, for each task, every file of its tests, the environment
        they are run with and the time they are given."""
        body: list[object] = [SCORING_VERSION]
        for task_id in self._tasks:
            task = self.task(task_id)
            tests = [
                [path.relative_to(task.tests_dir).as_posix(), _sha256(path)]
                for path in sorted(task.tests_dir.rglob("*"))
                if path.is_file()
            ]
            body.append(
                [task_id, tests, sorted(task.verifier_env.items()), task.verifier_timeout_s]
            )
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()
