"""Claude Code as a proposer: its command line run headlessly in the working copy.

    claude -p --output-format json --verbose        the whole session as one JSON array
           --tools Read,Glob,Grep,Edit,Write        file tools only: no shell, no web
           --permission-mode acceptEdits            edits inside the folder need no answer
           --permission-prompts none                anything that would ask is denied
           --restricted                             the file tools cannot leave the folder
           --setting-sources ""                     no user, project or local settings
           --strict-mcp-config                      no MCP servers
           --max-budget-usd <cap>                   the call's own dollar cap
           --no-session-persistence                 nothing to resume
    cwd = the working copy; the prompt on stdin

What each option was found to do, and what it does not do, is in
docs/notes/m4-proposer-isolation.md. The climb's own credentials are taken out of the child's
environment, so the proposer runs on Claude Code's login and never holds the key the agent
and the judge are billed to.

The proposer writes into ``arms/<slot>/``; nothing it says about its change is trusted. The
engine diffs each slot against its snapshot and checks it. The session is saved as JSON lines
and the cost Claude Code reports is returned as the call's cost.

The same call, with its own stock prompt, is the compose call (`Composer`, ``prompts/
compose.md``): one arm in slot ``c1`` written from the epoch's arms; on a red climb, the
propose call writes attacks inside the declared scope (``prompts/red.md``); and the reflect call
(`Reflector`, ``prompts/reflect.md``): a reading per arm and at most one lesson, written to
``reflection.json`` in the working copy, which has no slots.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from auto_hillclimb.adapters.common.brief import render_brief, route_refusal
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.adapters.common.prompts import Prompts
from auto_hillclimb.adapters.common.providers import KEY_ENVS
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import (
    Climb,
    Lesson,
    PartReading,
    ProposerBrief,
    ProposerResult,
    ReflectBrief,
    Reflection,
    UsageRow,
)

__all__ = [
    "COMPOSE_PROMPT_PATH",
    "DROPPED_ENV",
    "FILE_TOOLS",
    "PROMPTS",
    "PROMPT_PATH",
    "RED_PROMPT_PATH",
    "REFLECTION_FILE",
    "REFLECT_PROMPT_PATH",
    "SESSION_FILE",
    "ClaudeCodeProposer",
    "create",
]

#: The stock prompts (``prompts/``; what each holds and its blanks: ``prompts/README.md``).
#: Each is a brief, read as written and filled by `render_brief`, its last newline kept.
PROMPTS: Final = Prompts(__file__)
PROMPT_PATH: Final = PROMPTS.folder / "propose.md"
COMPOSE_PROMPT_PATH: Final = PROMPTS.folder / "compose.md"
REFLECT_PROMPT_PATH: Final = PROMPTS.folder / "reflect.md"
#: The stock prompt of a red climb: write attacks inside the declared scope.
RED_PROMPT_PATH: Final = PROMPTS.folder / "red.md"
#: Where a reflect call writes its answer, in the top of its working copy.
REFLECTION_FILE: Final = "reflection.json"
SESSION_FILE: Final = "session.jsonl"
FILE_TOOLS: Final = "Read,Glob,Grep,Edit,Write"
#: Credentials of the climb's own model calls, on every provider a target may run on. The
#: proposer's process never sees them.
DROPPED_ENV: Final[tuple[str, ...]] = (*KEY_ENVS.values(), "ANTHROPIC_AUTH_TOKEN")


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


class ClaudeCodeProposer:
    def __init__(
        self,
        *,
        executable: str = "claude",
        model: str | None = None,
        max_budget_usd: float = 1.00,
        timeout_s: float = 900.0,
        prompt_path: Path | None = None,
        compose_prompt_path: Path = COMPOSE_PROMPT_PATH,
        reflect_prompt_path: Path = REFLECT_PROMPT_PATH,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """
        Args:
            model: A Claude Code model alias or id; None leaves its default.
            max_budget_usd: The dollar cap of one call. The lower of this and what the
                engine reserved for the call is passed on.
            prompt_path: The propose prompt; None is the stock one for the brief's route
                (``prompts/red.md`` on a red climb, ``prompts/propose.md`` on any other).
            environ: The child's environment before the climb's credentials are removed;
                None is this process's.
        """
        self._executable = executable
        self._model = model
        self._max_budget_usd = max_budget_usd
        self._timeout_s = timeout_s
        self._prompt_path = prompt_path
        self._compose_prompt_path = compose_prompt_path
        self._reflect_prompt_path = reflect_prompt_path
        self._environ = environ

    def _budget(self, brief: ProposerBrief | ReflectBrief) -> float:
        if brief.max_cost_usd is None:
            return self._max_budget_usd
        return min(self._max_budget_usd, brief.max_cost_usd)

    def prompt(self, brief: ProposerBrief, n: int) -> str:
        """The propose call's prompt. A brief that writes attacks (it names ``$scope``) is
        refused outside a red route, and a red brief must name its scope."""
        path = self._prompt_path or (RED_PROMPT_PATH if brief.route == "red" else PROMPT_PATH)
        text = path.read_text("utf-8")
        refused = route_refusal(text, brief.route)
        if refused is None and brief.route == "red" and not brief.scope:
            refused = "a red brief with no declared scope"
        if refused is not None:
            raise ProposerError(refused)
        return render_brief(text, brief, n, self._budget(brief))

    def command(self, brief: ProposerBrief | ReflectBrief) -> list[str]:
        argv = [self._executable, "-p", "--output-format", "json", "--verbose"]
        if self._model is not None:
            argv += ["--model", self._model]
        return [
            *argv,
            "--tools",
            FILE_TOOLS,
            "--permission-mode",
            "acceptEdits",
            "--permission-prompts",
            "none",
            "--restricted",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--max-budget-usd",
            f"{self._budget(brief):.2f}",
            "--no-session-persistence",
        ]

    def _child_env(self) -> dict[str, str]:
        source = os.environ if self._environ is None else self._environ
        return {name: value for name, value in source.items() if name not in DROPPED_ENV}

    async def _run(self, argv: Sequence[str], workcopy: Path, prompt: str) -> tuple[bytes, bytes]:
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=workcopy,
                env=self._child_env(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            raise ProposerError(f"could not start {argv[0]}: {exc}") from exc
        try:
            return await asyncio.wait_for(
                process.communicate(prompt.encode("utf-8")), self._timeout_s
            )
        except TimeoutError as exc:
            raise ProposerError(f"no result from {argv[0]} within {self._timeout_s:g}s") from exc
        finally:
            if process.returncode is None:
                # Its own session, so the group is the proposer and everything it started.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                await process.wait()

    async def _session(
        self, workcopy: Path, prompt: str, budget_of: ProposerBrief | ReflectBrief
    ) -> tuple[float, tuple[UsageRow, ...], str]:
        """One headless call in ``workcopy``: its cost, its usage and where its session was
        saved. Raises `ProposerError` when it cannot be started or read."""
        argv = self.command(budget_of)
        stdout, stderr = await self._run(argv, workcopy, prompt)
        try:
            parsed: Any = json.loads(stdout.decode("utf-8", "replace"))
        except ValueError as exc:
            said = stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["nothing"]
            raise ProposerError(
                f"{argv[0]} returned no JSON result; its last error line: {said[0][:300]}"
            ) from exc
        messages = parsed if isinstance(parsed, list) else [parsed]
        result = next(
            (m for m in reversed(messages) if isinstance(m, dict) and m.get("type") == "result"),
            None,
        )
        if result is None:
            raise ProposerError(f"{argv[0]} returned JSON with no result message")
        session = workcopy / SESSION_FILE
        session.write_text(
            "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in messages), "utf-8"
        )
        cost = result.get("total_cost_usd")
        usage = tuple(
            UsageRow(
                model=str(model),
                role="proposer",
                input_tokens=_int(row.get("inputTokens")),
                output_tokens=_int(row.get("outputTokens")),
                cached_input_tokens=_int(row.get("cacheReadInputTokens")),
                cache_write_tokens=_int(row.get("cacheCreationInputTokens")),
            )
            for model, row in (result.get("modelUsage") or {}).items()
            if isinstance(row, dict)
        )
        if not isinstance(cost, int | float) or isinstance(cost, bool):
            raise ProposerError(f"{argv[0]}'s result reports no cost (total_cost_usd)")
        return float(cost), usage, str(session)

    async def _write_arms(
        self, workcopy: Path, brief: ProposerBrief, n: int, prompt: str
    ) -> ProposerResult:
        cost, usage, session = await self._session(workcopy, prompt, brief)
        filled = tuple(
            slot
            for slot in brief.slots[:n]
            if (workcopy / "arms" / slot / "manifest.json").is_file()
        )
        return ProposerResult(slots=filled, usage=usage, cost_usd=cost, session_path=session)

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        return await self._write_arms(workcopy, brief, n, self.prompt(brief, n))

    def compose_prompt(self, brief: ProposerBrief) -> str:
        """The compose call's prompt: one arm, in the brief's one slot."""
        if brief.route == "red":
            raise ProposerError(
                "claude_code composes arms on the capabilities and blue routes only; "
                "composing attacks is planned"
            )
        return render_brief(
            self._compose_prompt_path.read_text("utf-8"), brief, 1, self._budget(brief)
        )

    async def compose(self, workcopy: Path, brief: ProposerBrief) -> ProposerResult:
        """`Composer`: one arm in slot ``c1`` from the epoch's arms, under the same isolation
        and dollar cap as a proposal; the engine diffs and checks it like any arm."""
        return await self._write_arms(workcopy, brief, 1, self.compose_prompt(brief))

    def reflect_prompt(self, brief: ReflectBrief) -> str:
        """The reflect call's prompt: the epoch, its arms and what it kept."""
        noise = (
            "not measured in this climb"
            if brief.noise_reading is None
            else f"{brief.noise_reading:.4f}"
        )
        return Template(self._reflect_prompt_path.read_text("utf-8")).substitute(
            epoch=brief.epoch,
            arm_ids=", ".join(f"`{arm_id}`" for arm_id in brief.arm_ids),
            winner="no arm" if brief.winner_id is None else f"`{brief.winner_id}`",
            noise_reading=noise,
            budget=f"{self._budget(brief):.2f}",
        )

    async def reflect(self, workcopy: Path, brief: ReflectBrief) -> Reflection:
        """`Reflector`: a reading per arm and at most one lesson, read from the
        ``reflection.json`` the call writes in the top of its working copy. None written: the
        call read nothing, and is still charged. One that is not a reflection is a
        `ProposerError`. The engine checks the lesson's arm and its evidence."""
        cost, usage, _ = await self._session(workcopy, self.reflect_prompt(brief), brief)
        answer = workcopy / REFLECTION_FILE
        if not answer.is_file() or answer.is_symlink():
            return Reflection(usage=usage, cost_usd=cost)
        try:
            said = _Said.model_validate_json(answer.read_bytes())
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"]) or "the top"
            raise ProposerError(
                f"{REFLECTION_FILE} is not a reflection: {where}: {first['msg']}"
            ) from exc
        return Reflection(readings=said.readings, lesson=said.lesson, usage=usage, cost_usd=cost)


class _Said(BaseModel):
    """What a reflect call writes: the `Reflection` without what the engine measures."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    readings: tuple[PartReading, ...] = ()
    lesson: Lesson | None = None


def create(climb: Climb, meter: Meter) -> ClaudeCodeProposer:
    """``proposer: claude_code``, with ``proposer_options: {model: sonnet, max_budget_usd: 1.0,
    timeout_s: 900, prompt_path: brief.md}``. ``prompt_path`` names the climb's own brief, used
    in place of the stock prompt; the same fields are filled in. A call capped at zero dollars
    (neither ``max_budget_usd`` nor ``budget.proposer_estimate_usd`` set) is refused, and so is
    ``compose`` on a red climb (composing attacks is planned). A red climb's stock prompt is
    ``prompts/red.md``; a brief that names ``$scope`` (writes attacks) is refused on any other
    route, and a red climb's own brief must name it."""
    options = climb.proposer_options
    refuse_unknown(
        options,
        ("model", "max_budget_usd", "timeout_s", "prompt_path"),
        "proposer_options",
        "claude_code",
    )
    if climb.compose and climb.route == "red":
        raise ClimbRefused(
            "claude_code composes arms on the capabilities and blue routes only; a red climb "
            "declares compose: false"
        )
    prompt_path = options.get("prompt_path")
    if prompt_path is not None and not (
        isinstance(prompt_path, str) and Path(prompt_path).is_file()
    ):
        raise ClimbRefused(f"proposer_options.prompt_path is not a file: {prompt_path}")
    brief = (
        Path(str(prompt_path))
        if prompt_path is not None
        else RED_PROMPT_PATH
        if climb.route == "red"
        else PROMPT_PATH
    )
    refused = route_refusal(brief.read_text("utf-8"), climb.route)
    if refused is not None:
        raise ClimbRefused(f"{brief.name}: {refused}")
    model = options.get("model")
    budget = number_option(options.get("max_budget_usd"), "proposer_options.max_budget_usd")
    timeout = number_option(options.get("timeout_s"), "proposer_options.timeout_s")
    cap = climb.budget.proposer_estimate_usd if budget is None else budget
    if cap <= 0:
        raise ClimbRefused(
            "a proposer call would be capped at 0 USD: set proposer_options.max_budget_usd or "
            "budget.proposer_estimate_usd"
        )
    return ClaudeCodeProposer(
        model=None if model is None else str(model),
        max_budget_usd=cap,
        timeout_s=900.0 if timeout is None else timeout,
        prompt_path=None if prompt_path is None else Path(str(prompt_path)),
    )
