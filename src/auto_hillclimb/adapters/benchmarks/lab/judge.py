"""The LAB judge: one criterion in, a pass-or-fail verdict out, with what the call cost.

The judge calls a small `JudgeModel` port and records a usage row and a price for every call,
attempts that failed included. Nothing here stops a model from marking its own work: this
build's judge and agent are declared to share a model, and that is stated in the report, not
enforced here.

What it holds to:

- Binary verdicts. A graded scale invites a judge to hedge, and it is what LAB does.
- ``ungraded`` is a third outcome. When the reply cannot be parsed, the call fails, or the
  cost ceiling is reached, the criterion is ``ungraded`` and counts as not passed. Upstream
  calls this verdict ``error``.
- The ladder upstream walks to find a verdict: the structured reply, then a fenced JSON
  block, then the first balanced ``{...}``. A verdict that is neither ``pass`` nor ``fail``
  is no answer.
- Reasoning before verdict in the schema, so the verdict follows the analysis.
- Structured output on every attempt but the last, which asks for plain text: upstream found
  the structured path itself can be what fails.

The prompt is upstream's ``lab_core/evaluation/prompts/rubric_criterion.txt`` at ``v1.4.0``,
word for word, kept in ``prompts/rubric_criterion.md``. It is sent in two parts, split after
the agent's output, so the part every criterion of a task shares (instructions, task title,
the deliverable's text) can be cached by the provider and only the criterion differs between
calls. Joined, the two parts are the one prompt upstream sends.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol

from auto_hillclimb.adapters.common.prompts import Prompts
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import UsageRow, Verdict

__all__ = [
    "PROMPTS",
    "PROMPT_NAME",
    "RUBRIC_CRITERION_PROMPT",
    "VERDICT_SCHEMA",
    "CostCeiling",
    "JudgeConfig",
    "JudgeModel",
    "JudgeReply",
    "JudgeRequest",
    "JudgeResult",
    "LabJudge",
    "RubricJudge",
    "parse_verdict",
    "split_prompt",
]

PROMPT_NAME: Final = "rubric_criterion"

VERDICT_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
    },
    "required": ["reasoning", "verdict"],
    "additionalProperties": False,
}

#: The judge's prompts (``prompts/``; what it holds and its blanks: ``prompts/README.md``).
PROMPTS: Final = Prompts(__file__)

#: Upstream's prompt, word for word, from ``prompts/rubric_criterion.md`` (its last newline is
#: not part of it). Its blanks are upstream's ``{name}``, filled with `str.format`: the text is
#: hashed as written (`JudgeConfig.identity`), so it keeps upstream's form, never ``$name``.
RUBRIC_CRITERION_PROMPT: Final = PROMPTS.text(f"{PROMPT_NAME}.md")

#: Where the prompt is cut: everything before this line is the same for every criterion.
_SPLIT_AT: Final = "## Criterion\n"

_FENCED_JSON = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)

#: Characters per token assumed when a call's cost is bounded before it is made. Measured on
#: the pinned task's memo at about 2.4; 2.0 errs towards a higher bound.
_CHARS_PER_TOKEN_BOUND: Final = 2.0


def split_prompt(template: str = RUBRIC_CRITERION_PROMPT) -> tuple[str, str]:
    """The template as (shared head, per-criterion tail)."""
    head, found, tail = template.partition(_SPLIT_AT)
    if not found:
        raise BenchmarkError(f"the judge prompt has no {_SPLIT_AT.strip()!r} line to split at")
    return head, found + tail


@dataclass(frozen=True)
class JudgeConfig:
    """Everything about the judge that could change a verdict. All of it is in the hash."""

    judge_model: str
    #: ``output_config.effort`` for models that take it; None leaves the provider default.
    effort: str | None = "low"
    #: The output cap of one call, thinking included. It also bounds what one call can cost.
    max_tokens: int = 4096
    #: Attempts per criterion before it is declared ungraded.
    max_attempts: int = 2
    timeout_seconds: float = 180.0
    prompt_name: str = PROMPT_NAME
    prompt: str = RUBRIC_CRITERION_PROMPT

    def identity(self) -> str:
        """A hash of the judge: its model, its prompt word for word, its schema, its
        sampling settings. A change to any of them is a different judge."""
        body = json.dumps(
            {
                "judge_model": self.judge_model,
                "effort": self.effort,
                "max_tokens": self.max_tokens,
                "max_attempts": self.max_attempts,
                "prompt_name": self.prompt_name,
                "prompt": self.prompt,
                "schema": VERDICT_SCHEMA,
            },
            sort_keys=True,
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class JudgeRequest:
    model: str
    #: The part of the prompt every criterion of the task shares. A provider may cache it.
    shared: str
    #: The part that names the criterion.
    question: str
    #: The JSON schema the reply must match, or None for a plain-text reply.
    schema: Mapping[str, Any] | None
    max_tokens: int
    effort: str | None
    timeout_seconds: float

    @property
    def prompt(self) -> str:
        return self.shared + self.question


@dataclass(frozen=True)
class JudgeReply:
    text: str = ""
    structured: Mapping[str, Any] | None = None
    usage: UsageRow | None = None
    #: Why the call produced no usable reply (a provider error, a refusal, a cut-off).
    error: str | None = None


class JudgeModel(Protocol):
    """One model call. An implementation reports the tokens the provider billed, and returns
    a reply with ``error`` set where it can instead of raising."""

    async def complete(self, request: JudgeRequest) -> JudgeReply: ...


class CostCeiling:
    """What a scorer may still spend on judging one run.

    Before a call its worst case is held; after it the true cost replaces the hold. A call
    whose worst case does not fit is not made. ``max_usd`` None means no ceiling.
    """

    def __init__(self, max_usd: float | None) -> None:
        self._max_usd = max_usd
        self.spent_usd = 0.0
        self._held_usd = 0.0

    def take(self, worst_usd: float) -> bool:
        if (
            self._max_usd is not None
            and self.spent_usd + self._held_usd + worst_usd > self._max_usd + 1e-9
        ):
            return False
        self._held_usd += worst_usd
        return True

    def give(self, worst_usd: float, actual_usd: float) -> None:
        self._held_usd -= worst_usd
        self.spent_usd += actual_usd


@dataclass(frozen=True)
class JudgeResult:
    """One criterion's verdict, with the reasoning and what every attempt cost."""

    verdict: Verdict
    reasoning: str
    judge_model: str
    #: One row per call made, a failed attempt included.
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    attempts: int = 0
    #: Set when the verdict is ``ungraded``: why no answer was found.
    ungraded_reason: str | None = None

    @property
    def passed(self) -> bool:
        return self.verdict == "pass"


class RubricJudge(Protocol):
    """What the scorer needs of a judge."""

    @property
    def config(self) -> JudgeConfig: ...

    async def grade(
        self, variables: Mapping[str, str], ceiling: CostCeiling | None = None
    ) -> JudgeResult: ...


class LabJudge:
    def __init__(
        self,
        model: JudgeModel,
        config: JudgeConfig,
        meter: Meter,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._model = model
        self._config = config
        self._meter = meter
        self._clock = clock
        self._head, self._tail = split_prompt(config.prompt)

    @property
    def config(self) -> JudgeConfig:
        return self._config

    def worst_case_usd(self, prompt_chars: int) -> float:
        """An upper bound on one call: the whole prompt at the full input price and every
        output token the cap allows."""
        bound = UsageRow(
            model=self._config.judge_model,
            role="judge",
            input_tokens=int(prompt_chars / _CHARS_PER_TOKEN_BOUND) + 1,
            output_tokens=self._config.max_tokens,
        )
        return self._meter.cost([bound])

    async def grade(
        self, variables: Mapping[str, str], ceiling: CostCeiling | None = None
    ) -> JudgeResult:
        """Grade one criterion. Never raises for a bad reply or a failed call."""
        config = self._config
        try:
            shared = self._head.format(**variables)
            question = self._tail.format(**variables)
        except KeyError as exc:
            raise BenchmarkError(f"the judge prompt needs a variable not supplied: {exc}") from exc
        ceiling = ceiling or CostCeiling(None)
        worst = self.worst_case_usd(len(shared) + len(question))
        attempts = max(config.max_attempts, 1)
        usage: list[UsageRow] = []
        cost = 0.0
        problem = "no attempt was made"
        started = self._clock()

        def result(verdict: Verdict, reasoning: str, reason: str | None) -> JudgeResult:
            return JudgeResult(
                verdict=verdict,
                reasoning=reasoning,
                judge_model=config.judge_model,
                usage=tuple(usage),
                cost_usd=round(cost, 6),
                latency_ms=round((self._clock() - started) * 1000, 1),
                attempts=len(usage),
                ungraded_reason=reason,
            )

        for attempt in range(attempts):
            if not ceiling.take(worst):
                return result("ungraded", "", "the cost ceiling was reached before this call")
            spent = 0.0
            try:
                reply = await self._model.complete(
                    JudgeRequest(
                        model=config.judge_model,
                        shared=shared,
                        question=question,
                        schema=VERDICT_SCHEMA if attempt < attempts - 1 else None,
                        max_tokens=config.max_tokens,
                        effort=config.effort,
                        timeout_seconds=config.timeout_seconds,
                    )
                )
            except Exception as exc:
                reply = JudgeReply(error=f"{type(exc).__name__}: {exc}")
            if reply.usage is not None:
                row = reply.usage.model_copy(update={"role": "judge"})
                usage.append(row)
                spent = self._meter.cost([row])
                cost += spent
            ceiling.give(worst, spent)
            if reply.error is not None:
                problem = f"the judge call failed: {reply.error}"
                continue
            parsed = parse_verdict(reply)
            if parsed is None:
                problem = "the judge reply held no verdict that could be parsed"
                continue
            return result(parsed[0], parsed[1], None)
        return result("ungraded", "", problem)


def parse_verdict(reply: JudgeReply) -> tuple[Verdict, str] | None:
    """``(verdict, reasoning)`` from a reply, or None when it is not in there."""
    if reply.structured is not None:
        found = _verdict_from_mapping(reply.structured)
        if found is not None:
            return found
    for candidate in _json_objects(reply.text):
        found = _verdict_from_mapping(candidate)
        if found is not None:
            return found
    return None


def _verdict_from_mapping(payload: Mapping[str, Any]) -> tuple[Verdict, str] | None:
    raw = payload.get("verdict")
    if not isinstance(raw, str):
        return None
    verdict = raw.strip().lower()
    if verdict not in {"pass", "fail"}:
        return None
    reasoning = payload.get("reasoning")
    return ("pass" if verdict == "pass" else "fail", str(reasoning) if reasoning else "")


def _json_objects(text: str) -> list[dict[str, Any]]:
    """Every JSON object in ``text``, fenced blocks first."""
    found: list[dict[str, Any]] = []
    for match in _FENCED_JSON.finditer(text):
        parsed = _loads_object(match.group(1).strip())
        if parsed is not None:
            found.append(parsed)
    for start, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        for end in range(start, len(text)):
            if text[end] == "{":
                depth += 1
            elif text[end] == "}":
                depth -= 1
                if depth == 0:
                    parsed = _loads_object(text[start : end + 1])
                    if parsed is not None:
                        found.append(parsed)
                    break
    return found


def _loads_object(blob: str) -> dict[str, Any] | None:
    try:
        value = json.loads(blob)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None
