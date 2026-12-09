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

from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.core.errors import ClimbRefused, ProposerError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb, ProposerBrief, ProposerResult, UsageRow

__all__ = [
    "DROPPED_ENV",
    "FILE_TOOLS",
    "PROMPT_PATH",
    "SESSION_FILE",
    "ClaudeCodeProposer",
    "create",
]

PROMPT_PATH: Final = Path(__file__).parent / "prompts" / "propose.md"
SESSION_FILE: Final = "session.jsonl"
FILE_TOOLS: Final = "Read,Glob,Grep,Edit,Write"
#: Credentials of the climb's own model calls. The proposer's process never sees them.
DROPPED_ENV: Final[tuple[str, ...]] = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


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
        prompt_path: Path = PROMPT_PATH,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """
        Args:
            model: A Claude Code model alias or id; None leaves its default.
            max_budget_usd: The dollar cap of one call. The lower of this and what the
                engine reserved for the call is passed on.
            environ: The child's environment before the climb's credentials are removed;
                None is this process's.
        """
        self._executable = executable
        self._model = model
        self._max_budget_usd = max_budget_usd
        self._timeout_s = timeout_s
        self._prompt_path = prompt_path
        self._environ = environ

    def _budget(self, brief: ProposerBrief) -> float:
        if brief.max_cost_usd is None:
            return self._max_budget_usd
        return min(self._max_budget_usd, brief.max_cost_usd)

    def prompt(self, brief: ProposerBrief, n: int) -> str:
        template = Template(self._prompt_path.read_text("utf-8"))
        return template.substitute(
            reward_id=brief.reward_id,
            round=brief.round,
            n=n,
            slots=", ".join(f"`{slot}`" for slot in brief.slots[:n]),
            include=", ".join(f"`{pattern}`" for pattern in brief.include),
            max_files_changed=brief.max_files_changed,
            noise_floor="not measured in this climb"
            if brief.noise_floor is None
            else f"{brief.noise_floor:.4f}",
            budget=f"{self._budget(brief):.2f}",
        )

    def command(self, brief: ProposerBrief) -> list[str]:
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

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        argv = self.command(brief)
        stdout, stderr = await self._run(argv, workcopy, self.prompt(brief, n))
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
        filled = tuple(
            slot
            for slot in brief.slots[:n]
            if (workcopy / "arms" / slot / "manifest.json").is_file()
        )
        return ProposerResult(
            slots=filled, usage=usage, cost_usd=float(cost), session_path=str(session)
        )


def create(climb: Climb, meter: Meter) -> ClaudeCodeProposer:
    """``proposer: claude_code``, with ``proposer_options: {model: sonnet, max_budget_usd: 1.0,
    timeout_s: 900, prompt_path: brief.md}``. ``prompt_path`` names the climb's own brief, used
    in place of the stock prompt; the same fields are filled in. A call capped at zero dollars
    (neither ``max_budget_usd`` nor ``budget.proposer_estimate_usd`` set) is refused."""
    options = climb.proposer_options
    refuse_unknown(
        options, ("model", "max_budget_usd", "timeout_s", "prompt_path"), "proposer_options"
    )
    prompt_path = options.get("prompt_path")
    if prompt_path is not None and not (
        isinstance(prompt_path, str) and Path(prompt_path).is_file()
    ):
        raise ClimbRefused(f"proposer_options.prompt_path is not a file: {prompt_path}")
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
        prompt_path=PROMPT_PATH if prompt_path is None else Path(str(prompt_path)),
    )
