"""Environments written to a public environment spec, as one `BenchmarkAdapter`.

    load          the environment's taskset built from the declared config and read once:
                  every task (or the first ``limit``) is checked, and an environment this
                  bridge cannot run faithfully is refused with the reason
    cases(split)  one case per task; a seeded hash of each task's key puts it in the
                  held-out set or the search set, so a task keeps its split when others are
                  added or removed. There is no spike run
    stage         the task's prompt as the case's prompt, its system prompt as the context
    score         the reply laid into a trace as the task's one model turn, then the task's
                  own scoring run on it: the criterion ``task`` passes when the total reward
                  reaches ``solved_at``, and each named reward is a criterion ``reward:<name>``

What is handed to a target is one prompt; what comes back is one reply. Environments that
need more are refused, not approximated: a custom episode runner (a scripted user, a game,
several agents), tools (shared or per task), a container or services, a prompt the user
opens or one carrying images, a scoring hook that needs the library's own box, and any
judge model (its calls would not pass the loop's spend gate).
"""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final

from auto_hillclimb.adapters.benchmarks.env_spec import library
from auto_hillclimb.core.errors import BenchmarkError, ClimbRefused
from auto_hillclimb.core.reward import TASK_CRITERION
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    CriterionResult,
    Limits,
    RunOutcome,
    Split,
)

__all__ = ["REWARD_PREFIX", "SCORING_VERSION", "EnvSpecBenchmark"]

#: Names the bridge's scoring rules in the scorer hash. Change it when a rule here changes.
SCORING_VERSION: Final = "environments-scoring-1"
REWARD_PREFIX: Final = "reward:"
_TEXT_ROLES: Final = frozenset({"system", "user"})


@dataclass(frozen=True)
class _Loaded:
    cases: tuple[Case, ...]
    tasks: Mapping[str, Any]
    hooks: tuple[Any, ...]


def _show(value: float) -> str:
    return f"{value:.4g}"


def _text_only(prompt: object) -> bool:
    """A string, or messages from the system or the user whose content is text."""
    if isinstance(prompt, str):
        return True
    if not isinstance(prompt, list):
        return False
    for message in prompt:
        if getattr(message, "role", None) not in _TEXT_ROLES:
            return False
        content = getattr(message, "content", None)
        if isinstance(content, str):
            continue
        if not isinstance(content, list) or any(
            getattr(part, "type", None) != "text" for part in content
        ):
            return False
    return True


class EnvSpecBenchmark:
    def __init__(
        self,
        environment: str,
        *,
        config: Mapping[str, Any] | None = None,
        limit: int | None = None,
        held_out_share: float = 0.25,
        seed: int = 0,
        solved_at: float = 1.0,
        spec: ModuleType | None = None,
    ) -> None:
        """
        Args:
            environment: The installed environment's name (its package; ``-`` is read as
                ``_``), or a taskset bundled with the library.
            config: The taskset's config, as its own config class reads it.
            limit: Only the first ``limit`` tasks. Required for a taskset without end.
            held_out_share: The share of tasks held out, by a seeded hash of each task.
            seed: The seed of that hash.
            solved_at: The total reward at or above which the task counts as solved.
            spec: The spec's module; None imports the installed library.
        """
        if limit is not None and limit < 1:
            raise ClimbRefused("limit must be at least 1")
        if not 0 <= held_out_share < 1:
            raise ClimbRefused("held_out_share is at least 0 and below 1")
        self._spec = spec if spec is not None else library.import_spec()
        self._env = library.import_environment(self._spec, environment)
        config_class = library.concrete_config(self._env.taskset, self._spec.TasksetConfig)
        try:
            self._config = config_class.model_validate(dict(config or {}))
        except ValueError as exc:
            raise ClimbRefused(
                f"environment {environment!r}: its config is refused: {exc}"
            ) from exc
        if getattr(self._env.taskset, "INFINITE", False) and limit is None:
            raise ClimbRefused(
                f"environment {environment!r} has no end: declare benchmark_options.limit"
            )
        self._name = environment
        self._limit = limit
        self._share = held_out_share
        self._seed = seed
        self._solved_at = solved_at
        self._loaded: _Loaded | None = None

    # -- loading ---------------------------------------------------------------------------

    def _refuse(self, why: str) -> ClimbRefused:
        return ClimbRefused(f"environment {self._name!r} cannot be run by this bridge: {why}")

    def _check_classes(self) -> None:
        taskset = self._env.taskset
        if taskset.toolsets(self._config):
            raise self._refuse("its taskset gives the agent tools")
        task_class = taskset.task_type()
        if getattr(task_class, "NEEDS_CONTAINER", False):
            raise self._refuse("its tasks run in a container")
        if task_class.toolsets(self._config.task):
            raise self._refuse("its tasks give the agent tools")

    def _check_scoring(self, task: Any) -> tuple[Any, ...]:
        if task.config.judges:
            raise self._refuse("its scoring calls a judge model")
        if task.deployment_spec() is not None:
            raise self._refuse("its tasks need services of their own")
        hooks = (*task.hooks("metric"), *task.hooks("reward"))
        for fn in hooks:
            if library.needs_a_runtime(fn):
                raise self._refuse(f"its scoring hook {fn.__name__} needs the library's own box")
            if library.calls_a_judge(library.hook_source(fn)):
                raise self._refuse(f"its scoring hook {fn.__name__} calls a judge model")
        if not task.hooks("reward"):
            raise self._refuse("it declares no reward")
        return tuple(hooks)

    def _split(self, key: str) -> Split:
        if self._share == 0:
            return "full"
        digest = hashlib.sha256(f"{self._seed}:{key}".encode()).digest()
        draw = int.from_bytes(digest[:8], "big") / 2**64
        return "held_out" if draw < self._share else "full"

    def _load(self) -> _Loaded:
        if self._loaded is not None:
            return self._loaded
        self._check_classes()
        taskset = self._env.taskset(self._config)
        stream = iter(taskset)
        if self._limit is not None:
            stream = itertools.islice(stream, self._limit)
        cases: list[Case] = []
        tasks: dict[str, Any] = {}
        hooks: tuple[Any, ...] = ()
        for task in stream:
            data = task.data
            if not hooks:
                hooks = self._check_scoring(task)
            if data.prompt is None:
                raise self._refuse("the user opens the conversation (a task has no prompt)")
            if not _text_only(data.prompt):
                raise self._refuse("a prompt carries something other than text")
            case_id = str(data.id or data.name or data.idx)
            if case_id in tasks:
                raise self._refuse(f"two tasks share the id {case_id!r}")
            tasks[case_id] = task
            cases.append(
                Case(
                    id=case_id,
                    prompt=data.prompt_text,
                    context=data.system_prompt,
                    split=self._split(task.key),
                    metadata={"environment": self._name, "index": data.idx},
                )
            )
        if not cases:
            raise self._refuse("its taskset yielded no task")
        self._loaded = _Loaded(tuple(cases), tasks, hooks)
        return self._loaded

    # -- the port ----------------------------------------------------------------------------

    def cases(self, split: Split) -> tuple[Case, ...]:
        if split == "spike":
            return ()
        return tuple(
            c for c in self._load().cases if (c.split == "held_out") == (split == "held_out")
        )

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        workdir.mkdir(parents=True, exist_ok=True)
        return CaseInput(
            case_id=case.id, prompt=case.prompt, context=case.context, workdir=str(workdir)
        )

    def release(self, staged: CaseInput) -> None:
        return None

    def _task(self, case_id: str) -> Any:
        task = self._load().tasks.get(case_id)
        if task is None:
            raise BenchmarkError(f"{case_id} is not a task of environment {self._name!r}")
        return task

    def _trace(self, task: Any, reply: str) -> Any:
        spec, data = self._spec, task.data
        messages: list[Any] = []
        if data.system_prompt:
            messages.append(spec.SystemMessage(content=data.system_prompt))
        if isinstance(data.prompt, str):
            messages.append(spec.UserMessage(content=data.prompt))
        else:
            messages.extend(data.prompt)
        nodes = [
            spec.MessageNode(parent=i - 1 if i else None, message=m, sampled=False)
            for i, m in enumerate(messages)
        ]
        nodes.append(
            spec.MessageNode(
                parent=len(messages) - 1,
                message=spec.AssistantMessage(content=reply),
                sampled=True,
            )
        )
        return spec.Trace(
            agent=spec.AgentInfo(config=spec.AgentConfig()),
            task=spec.TraceTask(type=type(task).__name__, data=data, key=task.key),
            nodes=nodes,
            is_completed=True,
            ok=True,
        )

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        task = self._task(case.id)
        trace = self._trace(task, outcome.output)
        await task.score(trace)
        if trace.extra_usage or "judge_calls" in trace.info:
            raise BenchmarkError(f"scoring {case.id} called a model, which this bridge refuses")
        total = float(trace.reward)
        named: list[CriterionResult] = []
        parts: list[str] = []
        for name, reward in sorted(trace.rewards.items()):
            if reward is None:
                named.append(
                    CriterionResult(
                        id=f"{REWARD_PREFIX}{name}", verdict="ungraded", reason="not scored"
                    )
                )
                continue
            score, weight = float(reward.score), float(reward.weight)
            parts.append(f"{name} {_show(score)} x {_show(weight)}")
            named.append(
                CriterionResult(
                    id=f"{REWARD_PREFIX}{name}",
                    verdict="pass" if score >= self._solved_at else "fail",
                    reason=f"scored {_show(score)}, weight {_show(weight)}",
                )
            )
        metrics = [
            f"{name} {_show(value)}"
            for name, value in sorted(trace.metrics.items())
            if value is not None
        ]
        reason = f"reward {_show(total)} (solved at {_show(self._solved_at)})"
        if parts:
            reason += ": " + ", ".join(parts)
        if metrics:
            reason += "; metrics: " + ", ".join(metrics)
        return CaseScore(
            criteria=(
                CriterionResult(
                    id=TASK_CRITERION,
                    verdict="pass" if total >= self._solved_at else "fail",
                    reason=reason,
                ),
                *named,
            ),
            cost_usd=0.0,
        )

    def reference(self, case_id: str, template: str) -> str:
        """A known answer for ``case_id``: ``template`` filled from the task's own fields
        (``{answer}``), for the scorer's proof. Never shown to a target."""
        fields = self._task(case_id).data.model_dump(mode="json")
        try:
            return template.format_map(fields)
        except (KeyError, IndexError, AttributeError, ValueError) as exc:
            raise ClimbRefused(
                f"the answer template does not fit the task's fields "
                f"({', '.join(sorted(fields))}): {exc!r}"
            ) from exc

    async def check(self, case_id: str, answer: str) -> CaseScore:
        """Score ``answer`` as if a target had replied it, with no target and no model."""
        case = next((c for c in self._load().cases if c.id == case_id), None)
        if case is None:
            raise BenchmarkError(f"{case_id} is not a task of environment {self._name!r}")
        return await self.score(case, RunOutcome(output=answer), Limits(timeout_s=60.0))

    # -- identity ----------------------------------------------------------------------------

    def content_hash(self) -> str:
        """The environment's name, its config, the selection and split settings, and every
        task's id, split and full data as loaded."""
        loaded = self._load()
        body: list[object] = [
            self._name,
            self._config.model_dump(mode="json"),
            self._limit,
            self._share,
            self._seed,
        ]
        for case in loaded.cases:
            data = loaded.tasks[case.id].data.model_dump(mode="json")
            body.append([case.id, case.split, data])
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()

    def scorer_hash(self) -> str:
        """The bridge's rules and threshold, the library's version, the tasks' config, the
        source of every scoring hook and of the environment's package, read now."""
        loaded = self._load()
        body: list[object] = [
            SCORING_VERSION,
            self._solved_at,
            library.spec_version(),
            self._config.task.model_dump(mode="json"),
            [library.hook_source(fn) for fn in loaded.hooks],
            library.source_hash(self._env.module),
        ]
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
