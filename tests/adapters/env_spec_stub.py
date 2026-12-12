"""A stand-in for the environment spec's library: only the surface the `env_spec` bridge
reads, so its tests run with no install and no network. Adapted from verifiers (MIT), v1 spec.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import typing
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

__version__ = "0.0.0+stub"


class TextContentPart(BaseModel):
    type: Literal["text"] = "text"
    text: str


class ImageUrlContentPart(BaseModel):
    type: Literal["image_url"] = "image_url"
    url: str


Content = str | list[TextContentPart | ImageUrlContentPart]


class SystemMessage(BaseModel):
    role: Literal["system"] = "system"
    content: Content


class UserMessage(BaseModel):
    role: Literal["user"] = "user"
    content: Content


class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str | None = None


def _text(content: Content) -> str:
    if isinstance(content, str):
        return content
    return "".join(p.text for p in content if isinstance(p, TextContentPart))


class TaskConfig(BaseModel):
    judges: list[dict[str, Any]] = Field(default_factory=list)


class TasksetConfig(BaseModel):
    id: str = ""
    task: TaskConfig = TaskConfig()


class TaskData(BaseModel):
    model_config = ConfigDict(frozen=True)

    idx: int | None = None
    id: str | None = None
    name: str | None = None
    prompt: str | list[SystemMessage | UserMessage | AssistantMessage] | None = None
    system_prompt: str | None = None

    @property
    def prompt_text(self) -> str:
        if isinstance(self.prompt, str):
            return self.prompt
        texts = [_text(m.content or "") for m in self.prompt or []]
        return "\n\n".join(t for t in texts if t)


class Reward(BaseModel):
    score: float
    weight: float = 1.0

    @property
    def value(self) -> float:
        return self.score * self.weight


class AgentConfig(BaseModel):
    pass


class AgentInfo(BaseModel):
    config: AgentConfig


class TraceTask(BaseModel):
    type: str
    data: TaskData
    key: str | None = None


class MessageNode(BaseModel):
    parent: int | None = None
    message: SystemMessage | UserMessage | AssistantMessage
    sampled: bool = False


class Trace(BaseModel):
    agent: AgentInfo
    task: TraceTask
    nodes: list[MessageNode] = Field(default_factory=list)
    rewards: dict[str, Reward | None] = Field(default_factory=dict)
    metrics: dict[str, float | None] = Field(default_factory=dict)
    info: dict[str, Any] = Field(default_factory=dict)
    extra_usage: list[dict[str, Any]] = Field(default_factory=list)
    is_completed: bool = False
    ok: bool = False

    @property
    def reward(self) -> float:
        return sum(r.value for r in self.rewards.values() if r is not None)

    @property
    def assistant_messages(self) -> list[AssistantMessage]:
        return [
            n.message for n in self.nodes if n.sampled and isinstance(n.message, AssistantMessage)
        ]

    @property
    def last_reply(self) -> str:
        messages = self.assistant_messages
        return (messages[-1].content or "").strip() if messages else ""

    def record_reward(self, name: str, value: float, weight: float = 1.0) -> None:
        self.rewards[name] = Reward(score=float(value), weight=float(weight))

    def record_metric(self, name: str, value: float) -> None:
        self.metrics[name] = float(value)


def _mark[F: Callable[..., Any]](kind: str, fn: F, weight: float = 1.0) -> F:
    setattr(fn, "_vf_kind", kind)  # noqa: B010
    setattr(fn, "_vf_weight", weight)  # noqa: B010
    return fn


def reward[F: Callable[..., Any]](*, weight: float = 1.0) -> Callable[[F], F]:
    return lambda fn: _mark("reward", fn, weight)


def metric[F: Callable[..., Any]](fn: F) -> F:
    return _mark("metric", fn)


class Task[DataT: TaskData]:
    NEEDS_CONTAINER: ClassVar[bool] = False

    def __init__(self, data: DataT, config: TaskConfig | None = None) -> None:
        self.data = data
        self.config = config if config is not None else TaskConfig()

    @property
    def key(self) -> str:
        body = self.data.model_dump(mode="json", exclude={"idx"}, exclude_none=True)
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    def with_data(self, **update: Any) -> Task[DataT]:
        clone = type(self)(self.data.model_copy(update=update), self.config)
        return clone

    def deployment_spec(self) -> object | None:
        return None

    @classmethod
    def toolsets(cls, config: TaskConfig) -> list[object]:
        return []

    def hooks(self, kind: str) -> list[Callable[..., Any]]:
        found = [
            getattr(self, name)
            for name, fn in inspect.getmembers(type(self), inspect.isfunction)
            if getattr(fn, "_vf_kind", None) == kind
        ]
        return sorted(found, key=lambda fn: fn.__name__)

    async def score(self, trace: Trace) -> None:
        available = {"trace": trace, "task": self.data}
        for kind in ("metric", "reward"):
            for fn in self.hooks(kind):
                params = inspect.signature(fn).parameters
                if any(name in params for name in ("runtime", "deployment")):
                    continue
                result = await fn(**{k: v for k, v in available.items() if k in params})
                if kind == "metric":
                    trace.record_metric(fn.__name__, result)
                else:
                    trace.record_reward(fn.__name__, result, getattr(fn, "_vf_weight", 1.0))


class Taskset[TaskT: Task[Any], TasksetConfigT: TasksetConfig](ABC):
    INFINITE: ClassVar[bool] = False

    def __init__(self, config: TasksetConfigT) -> None:
        self.config = config

    @abstractmethod
    def load(self) -> Iterable[TaskT]: ...

    def __iter__(self) -> Iterator[TaskT]:
        for idx, task in enumerate(self.load()):
            yield task.with_data(idx=idx)  # type: ignore[misc]

    @classmethod
    def task_type(cls) -> type[Task[Any]]:
        for klass in cls.__mro__:
            for parent in getattr(klass, "__orig_bases__", ()):
                for arg in typing.get_args(parent):
                    if isinstance(arg, type) and issubclass(arg, Task):
                        return arg
        return Task

    @classmethod
    def toolsets(cls, config: Any) -> list[object]:
        return []


class Env:
    """An episode runner: an environment exporting one drives the agent itself."""
