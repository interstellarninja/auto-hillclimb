"""`OpenclawTarget`: one case, run as one ``openclaw agent exec`` turn in a throwaway root.

    build      the parent's surface files with the arm's changes applied, read and checked
               (`surface.py`). No secret is ever in a variant.
    run_case   a fresh owner-only root outside the run directory:
                   <root>/home/        HOME for the child, with its TMPDIR
                   <root>/state/       openclaw's state folder (its config, its agent store)
                   <root>/guard/       the scripts that shadow launchctl and its like
                   <root>/task.txt     the task as the agent is given it
               the variant's instruction files (AGENTS.md, SOUL.md, TOOLS.md) are laid into the
               case folder, which openclaw makes the agent's workspace, and taken out again
               when the run ends; then one child process, ``node openclaw.mjs agent exec``,
               with ``--isolated`` (no ambient config, no installed plugins), the variant's
               ``openclaw.json`` as ``--config-override``, direct tool exposure, the key in its
               environment only, a deadline, and on macOS a sandbox profile
    usage      one row per model call from the agent store's transcript, cross-checked
               against the totals in the envelope ``agent exec --json`` prints; priced by this
               project's meter, never by openclaw
    deliverable  openclaw's file tools write text; a ``.docx`` deliverable is written as
               markdown and rendered after the run (`adapters/common/deliverables.py`)
    trace      the transcript as ``call``, ``text``, ``tool_use`` and ``tool_result`` records,
               the envelope and the outcome, one JSON line each in ``<cell>.trace.jsonl``,
               beside the case folder and out of the agent's reach (`trace_file`), with the
               value of any credential replaced before it is written
    afterwards the child's whole session is killed and the root is deleted, whatever happened
    conversation  mode ``interactive`` (`converse`): the user's opening is the first turn, and
               each follow-up is one more ``agent exec`` turn in a root of its own, given the
               conversation so far in its message (`carried`): ``agent exec`` starts a new
               session on every run and cannot resume one. The instruction files stay laid
               in the case folder, and its ``output/`` carries over, from turn to turn

The child's environment keeps openclaw on the program it was given: no search for, or download
of, another Node and no respawn (``OPENCLAW_NODE_UPDATE_RESPAWNED``, ``OPENCLAW_NO_RESPAWN``,
``NODE_DISABLE_COMPILE_CACHE``), no update check and no statistics (``OPENCLAW_NO_AUTO_UPDATE``,
``DO_NOT_TRACK``, and the pinned config).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, ClassVar, Final

from pydantic import JsonValue

from auto_hillclimb.adapters.common.deliverables import (
    DOCX_NOTE,
    OUTPUT_DIR,
    collect,
)
from auto_hillclimb.adapters.common.deliverables import sweep_stale_roots as _sweep
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.keys import KEY_ENV
from auto_hillclimb.adapters.common.process import (
    KILL_MARGIN_S,
    ChildExit,
    Sandbox,
    confine,
    deadlines,
    exit_error,
    program_roots,
    stop_word,
)
from auto_hillclimb.adapters.common.process_target import Launch, Launched, ProcessTarget
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, Provider
from auto_hillclimb.adapters.common.skills import SKILLS_DIR
from auto_hillclimb.adapters.common.thread import ScriptedUser, TracedUser, UserScript, task_text
from auto_hillclimb.adapters.common.trace import (
    TraceWriter,
    environment_secrets,
    read_trace,
    trace_file,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.adapters.common.usage import failed_usage, over_ceiling
from auto_hillclimb.adapters.targets.openclaw.surface import (
    AGENTS_FILE,
    COMPONENTS,
    LAID_FILES,
    TOOLS_FILE,
    TOOLS_HEADING,
    WORKSPACE_FILES,
    OpenclawHome,
    load_home,
)
from auto_hillclimb.adapters.targets.openclaw.usage import (
    Transcript,
    call_rows,
    count,
    envelope_row,
    provider_error,
    read_transcript,
    totals,
    trace_records,
    unreadable_fix,
)
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.loop import flat_loop_facts
from auto_hillclimb.core.ports import Meter, UserSimulator
from auto_hillclimb.core.types import (
    CaseInput,
    Component,
    Limits,
    RunMode,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

__all__ = [
    "CARRIED_HEAD",
    "CARRIED_NOW",
    "KEY_ENV",
    "PROVIDER",
    "ROOT_PREFIX",
    "OpenclawTarget",
    "Sandbox",
    "carried",
    "package_roots",
    "sweep_roots",
    "sweep_stale_roots",
]

#: The provider when a declaration names none; `PROVIDERS` is the allow-list.
PROVIDER: Final = DEFAULT_PROVIDER
ROOT_PREFIX: Final = "ahc-openclaw-"
#: What a follow-up turn is given before the conversation so far, and before the follow-up.
CARRIED_HEAD: Final = (
    "This message continues a conversation with the user. What was said before it, oldest first:"
)
CARRIED_NOW: Final = "The user now says:"
#: The least time a follow-up turn is started with, beside the kill margin.
LEAST_TURN_S: Final = 10.0
#: The skills folders openclaw reads from a workspace, above every other source.
WORKSPACE_SKILLS: Final[tuple[str, ...]] = (SKILLS_DIR, ".agents/skills")


def sweep_stale_roots(parent: Path) -> list[str]:
    """Delete the roots an earlier process of this adapter left when it was killed: the ones
    named for a process that no longer exists. Returns their names."""
    return _sweep(parent, ROOT_PREFIX)


#: The earlier name of `sweep_stale_roots`.
sweep_roots = sweep_stale_roots


def package_roots(entry: Path) -> list[Path]:
    """What openclaw's launcher loads code from: its own package folder and, for an npm
    install, the ``node_modules`` folder above it that holds the packages it depends on
    (npm installs them beside openclaw, not inside it)."""
    package = Path(os.path.realpath(entry)).parent
    roots = [package]
    for folder in package.parents:
        if folder.name == "node_modules":
            roots.append(folder)
            break
    return roots


def _envelope(lines: list[str]) -> dict[str, Any]:
    """The JSON object ``agent exec --json`` printed, whole or as its last line."""
    whole = "\n".join(lines).strip()
    candidates = [whole, *(line.strip() for line in reversed(lines))]
    for text in candidates:
        if not text.startswith("{"):
            continue
        try:
            value = json.loads(text)
        except ValueError:
            continue
        if isinstance(value, dict) and "status" in value:
            return value
    return {}


def _reported_error(
    exit_: ChildExit,
    envelope: Mapping[str, Any],
    status: str,
    error_info: Mapping[str, Any],
    provider_said: str = "",
) -> str:
    """What openclaw itself says went wrong, after the checks every process target makes, with
    what the provider answered when a model call failed (openclaw's envelope rewords it)."""
    if not envelope:
        return f"openclaw ended (status {exit_.returncode}) without a result envelope"
    if status != "ok":
        message = str(error_info.get("message") or status or "a failed turn")
        said = f"; the provider said: {provider_said[:300]}" if provider_said else ""
        return f"openclaw reported ({status}): {message[:300]}{said}"
    if envelope.get("codeModeEngaged") is True:
        return "openclaw ran in code mode, not with its file tools exposed directly"
    return ""


class OpenclawTarget(ProcessTarget[OpenclawHome]):
    WHO: ClassVar[str] = "openclaw"
    ROOT_PREFIX: ClassVar[str] = ROOT_PREFIX

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        node: Path,
        entry: Path,
        render_docx: Callable[[str, Path], None] = write_docx,
        sandbox: Sandbox = "auto",
        max_agent_cost_usd: float | None = None,
        provider: Provider = DEFAULT_PROVIDER,
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        watch_every_s: float = 5.0,
        run_mode: RunMode = "workflow",
    ) -> None:
        """
        Args:
            model: The model the agent runs on (``<provider>/<model>`` to openclaw).
            node: The Node program openclaw runs under.
            entry: openclaw's launcher, ``openclaw.mjs`` in its installed package.
            render_docx: Markdown to a Word package at a path.
            sandbox: ``auto`` confines the child with ``sandbox-exec`` where it exists.
            max_agent_cost_usd: The most the agent's own calls may cost in one case. The
                lower of this and the limit the engine hands over applies.
            provider: The provider the agent runs on (`adapters.common.providers`).
            key_env: The environment variable that holds the provider key; None is the
                provider's own (`KEY_ENVS`).
            environ: Where the key is read from; None is this process's environment.
            temp_parent: Where the throwaway roots are made; None is the system temp folder.
            run_mode: The climb's mode (`Climb.mode`). ``auto``: openclaw's own tool loop, one
                agent at depth 1 (no tool that spawns another agent is one a variant may
                allow), with the loop facts read from its stored calls.
        """
        super().__init__(
            surface,
            meter,
            model=model,
            render_docx=render_docx,
            sandbox=sandbox,
            max_agent_cost_usd=max_agent_cost_usd,
            provider=provider,
            key_env=key_env,
            environ=environ,
            temp_parent=temp_parent,
            watch_every_s=watch_every_s,
        )
        self._node = node
        self._entry = entry
        self._run_mode: RunMode = run_mode

    def modes(self) -> frozenset[RunMode]:
        """``workflow``, ``interactive`` (`converse`) and ``auto``. In ``auto``, openclaw's own
        tool loop runs as it always does in one ``agent exec`` turn, as one agent; its model
        calls are made inside the child process, so they are metered as one cell and watched
        against the cell's ceiling, not reserved one by one."""
        return frozenset({"workflow", "interactive", "auto"})

    def _stock_facts(
        self, trace_path: Path, calls: int, usage: Sequence[UsageRow], stopped: str
    ) -> dict[str, JsonValue]:
        """The stock facts of a run: the trajectory facts, and in mode ``auto`` the recovery
        facts and the flat loop facts (``calls``: the model calls openclaw stored)."""
        records = read_trace(trace_path)
        if self._run_mode != "auto":
            return trajectory_facts(records)
        return {
            **trajectory_facts(records, loop=True),
            # A run with usage and no stored call (the envelope's totals) made at least one.
            **flat_loop_facts(
                max(calls, 1 if usage else 0),
                self._meter.cost(usage),
                stopped.startswith("cost_ceiling"),
            ),
        }

    def components(self) -> tuple[Component, ...]:
        return COMPONENTS

    def _load(self, root: Path) -> OpenclawHome:
        return load_home(root)

    @staticmethod
    def _lay_out(root: Path, task: str, variant: Variant, files: OpenclawHome) -> None:
        (root / "state").mkdir()
        (root / "home" / "tmp").mkdir(parents=True)
        (root / "task.txt").write_text(task, "utf-8")
        if files.skills:
            shutil.copytree(Path(variant.root) / SKILLS_DIR, root / SKILLS_DIR)

    def _argv(
        self, root: Path, workdir: Path, files: OpenclawHome, budget_s: float, confined: bool
    ) -> list[str]:
        argv = [
            str(self._node),
            str(self._entry),
            "agent",
            "exec",
            "--isolated",
            "--json",
            "--message-file",
            str(root / "task.txt"),
            "--cwd",
            str(workdir),
            "--state-dir",
            str(root / "state"),
            "--model",
            f"{self._provider}/{self._model}",
            "--code-mode",
            "direct",
            "--timeout",
            f"{budget_s:.0f}",
            "--config-override",
            files.overlay_for(root / SKILLS_DIR),
        ]
        if not confined:
            return argv
        return confine(
            argv,
            root,
            writable=[root, workdir / OUTPUT_DIR],
            readable=[
                workdir,
                *program_roots(self._node),
                *package_roots(self._entry),
            ],
        )

    def _child_env(self, root: Path, key: str) -> dict[str, str]:
        home = root / "home"
        node_bin = Path(os.path.abspath(self._node)).parent
        return {
            "HOME": str(home),
            "TMPDIR": str(home / "tmp"),
            "OPENCLAW_STATE_DIR": str(root / "state"),
            "PATH": f"{root / 'guard'}:{node_bin}:/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
            # The Node it was given, no respawn, no compile cache written.
            "OPENCLAW_NODE_UPDATE_RESPAWNED": "1",
            "OPENCLAW_NO_RESPAWN": "1",
            "NODE_DISABLE_COMPILE_CACHE": "1",
            # No update check and no statistics, whatever a later openclaw defaults to.
            "OPENCLAW_NO_AUTO_UPDATE": "1",
            "DO_NOT_TRACK": "1",
            self._key_env: key,
        }

    @staticmethod
    def _lay_instructions(workdir: Path, variant: Variant, memory: str = "") -> list[Path]:
        """Copy the variant's instruction files into the case folder (openclaw reads them from
        the workspace), ``TOOLS.md`` appended to ``AGENTS.md``; returns what was laid, to take
        out again."""
        # A workspace's own skills folders would load beside the variant's, above them.
        present = [
            name for name in (*WORKSPACE_FILES, *WORKSPACE_SKILLS) if (workdir / name).exists()
        ]
        if present:
            raise TargetError(
                f"the case folder already holds {', '.join(present)}: openclaw would read it "
                "as the agent's instructions in place of the variant's",
                usage=(),
            )
        laid: list[Path] = []
        for name in LAID_FILES:
            source = Path(variant.root) / name
            if source.is_file():
                shutil.copyfile(source, workdir / name)
                laid.append(workdir / name)
        notes = Path(variant.root) / TOOLS_FILE
        appended = (TOOLS_HEADING + notes.read_text("utf-8") if notes.is_file() else "") + memory
        if appended:
            with (workdir / AGENTS_FILE).open("a", encoding="utf-8") as agents:
                agents.write(appended)
        return laid

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        return await self._play(variant, case, limits, None)

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        """Mode ``interactive``: one case as a conversation with ``user``. The user's opening
        is the first turn; after each turn the user is asked to follow up, and a follow-up is
        the next ``agent exec`` turn, given the conversation so far (`carried`): ``agent
        exec`` starts a new session on every run and has no flag to resume one. openclaw's
        ``ask_user`` is not offered on this surface and no allowed tool asks for approval, so
        the user is never asked a question or an approval. The user ending the conversation,
        a failed turn, the cost ceiling or too little time left for a turn ends it."""
        return await self._play(variant, case, limits, user)

    async def _play(
        self,
        variant: Variant,
        case: CaseInput,
        limits: Limits,
        simulated: UserSimulator | None,
    ) -> RunOutcome:
        files = self._load(Path(variant.root))
        environ, key = self._key()
        if case.container is not None:
            raise TargetError(
                "the benchmark staged this case in a container: the openclaw target runs on "
                "this machine only",
                usage=(),
            )
        workdir = Path(case.workdir).resolve()
        script: UserScript | None = None
        task = ""
        if simulated is None:
            # Refused before anything is written: a thread that needs a second turn.
            task, script = task_text(case, DOCX_NOTE, who="openclaw")
        laid = self._lay_instructions(workdir, variant, files.memory)
        secrets = environment_secrets(environ, also=(key,))
        try:
            (workdir / OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
            trace = TraceWriter(trace_file(workdir), secrets)
        except BaseException:
            _take_out(laid)
            raise
        try:
            talk = None if simulated is None else TracedUser(simulated, trace)
            if talk is not None:
                task = "\n\n".join((await talk.opening(), DOCX_NOTE))
            play = _Play(variant, case, limits, files, key, trace, script)
            return await self._turns(play, task, talk, secrets)
        finally:
            _take_out(laid)
            trace.close()

    async def _turns(
        self, play: _Play, task: str, talk: TracedUser | None, secrets: Sequence[str]
    ) -> RunOutcome:
        """One ``agent exec`` turn per message, each in a fresh root: the task, then in a
        conversation each follow-up, carried with what was said before it."""
        started = time.monotonic()
        ceiling = self._ceiling(play.limits)
        turns: list[_Turn] = []
        said: list[tuple[str, str]] = []
        user_text = message = task
        ended = ""
        while True:
            earlier = [row for done in turns for row in done.usage]
            turn = await self._turn(
                play,
                message,
                # The first turn has the whole timeout; a follow-up, what the turns before left.
                left_s=play.limits.timeout_s - (time.monotonic() - started if turns else 0.0),
                ceiling=ceiling,
                earlier=earlier,
                first=not turns,
            )
            turns.append(turn)
            if talk is None:
                break
            spent = (*earlier, *turn.usage)
            left_s = play.limits.timeout_s - (time.monotonic() - started)
            if turn.error or turn.exit.stopped:
                ended = "turn_failed" if turn.error else "cost_ceiling"
            elif over_ceiling(self._meter, ceiling, partial(tuple, spent)):
                ended = "cost_ceiling"
            elif left_s < KILL_MARGIN_S + LEAST_TURN_S:
                ended = "deadline"
            if ended:
                break
            follow_up = await talk.follow_up(turn.final)
            if follow_up is None:
                ended = f"user ({talk.ended})" if talk.ended else "user"
                break
            said.append((user_text, turn.final))
            user_text = follow_up
            message = carried(said, follow_up)
        return self._conclude(play.trace, turns, play.workdir, secrets, ended or None)

    async def _turn(
        self,
        play: _Play,
        message: str,
        *,
        left_s: float,
        ceiling: float | None,
        earlier: Sequence[UsageRow],
        first: bool,
    ) -> _Turn:
        """One ``agent exec`` turn given ``message``, in a root of its own, its records written
        to the trace as soon as it ends."""
        workdir = play.workdir
        confined = self._confined()
        deadline_s, budget_s = deadlines(left_s)
        root = self._root(play.variant, workdir, usage=tuple(earlier))
        stdout: list[str] = []
        state = root / "state"
        trace = play.trace

        def prepare() -> Launch:
            self._lay_out(root, message, play.variant, play.files)
            if first:
                trace.write(
                    "run",
                    {
                        "arm": play.variant.arm_id,
                        "case": play.case.case_id,
                        "trial": play.case.trial,
                        "fingerprint": play.files.fingerprint,
                        "model": self._model,
                        "tools": list(play.files.tools),
                        "thinking": play.files.thinking,
                        "run_budget_s": round(budget_s, 3),
                        "deadline_s": round(deadline_s, 3),
                        "cost_ceiling_usd": ceiling,
                        "sandbox": "seatbelt" if confined else "none",
                        "instructions": dict(play.files.instructions),
                        "task": message,
                    },
                )
                if play.script is not None:
                    ScriptedUser(play.script, trace).opening()

            def watch() -> str:
                return over_ceiling(
                    self._meter,
                    ceiling,
                    lambda: [*earlier, *call_rows(read_transcript(state).messages, self._model)],
                )

            return Launch(
                self._argv(root, workdir, play.files, budget_s, confined),
                self._child_env(root, play.key),
                stdout.append,
                watch,
            )

        ran = await self._launch(
            root,
            trace,
            workdir=workdir,
            deadline_s=deadline_s,
            prepare=prepare,
            stored=lambda: read_transcript(state),
        )
        return self._read_turn(trace, ran, stdout, deadline_s)

    def _read_turn(
        self, trace: TraceWriter, ran: Launched[Transcript], stdout: list[str], deadline_s: float
    ) -> _Turn:
        """What one turn said and spent, its records written to the trace: what it printed
        when no envelope came, its transcript, its envelope and reply, and its stderr when it
        failed."""
        exit_, transcript, tripped = ran.exit, ran.stored, ran.tripped
        envelope = _envelope(stdout)
        if not envelope:
            for line in stdout:
                if line.strip():
                    trace.write("stdout", {"text": line})
        for kind, record in trace_records(transcript.messages):
            trace.write(kind, record)
        reported = envelope_row(envelope, self._model)
        per_call = call_rows(transcript.messages, self._model)
        raw_error = envelope.get("error")
        error_info: dict[str, Any] = raw_error if isinstance(raw_error, dict) else {}
        status = str(envelope.get("status") or "")
        final = str(envelope.get("final") or "")
        if envelope:
            # Everything the envelope says beside the reply, which is the ``result`` record.
            trace.write(
                "envelope",
                {key: value for key, value in envelope.items() if key not in ("final", "payloads")},
            )
            trace.write(
                "result",
                {
                    "text": final,
                    "error": str(error_info.get("message") or ""),
                    "exit_code": exit_.returncode,
                },
            )
        error = exit_error(exit_, tripped, deadline_s)
        if error is None:
            error = _reported_error(
                exit_, envelope, status, error_info, provider_error(transcript.messages)
            )
        if exit_.stderr_tail and (error or exit_.returncode):
            trace.write("stderr", {"tail": list(exit_.stderr_tail)})
        return _Turn(
            ran=ran,
            envelope=envelope,
            transcript=transcript,
            per_call=per_call,
            reported=reported,
            status=status,
            final=final,
            error=error,
        )

    def _conclude(
        self,
        trace: TraceWriter,
        turns: Sequence[_Turn],
        workdir: Path,
        secrets: Sequence[str],
        ended: str | None,
    ) -> RunOutcome:
        """The run's outcome from its turns (one, outside a conversation): their usage, their
        facts, the last turn's reply and error, and the deliverables the case folder holds."""
        last = turns[-1]
        exit_ = last.exit
        usage = tuple(row for turn in turns for row in turn.usage)
        per_call = all(turn.per_call for turn in turns)
        sources = {turn.source for turn in turns}
        source = sources.pop() if len(sources) == 1 else "mixed"
        enveloped = [turn.envelope for turn in turns if turn.envelope]
        reported = [turn.reported for turn in turns if turn.reported is not None]
        kept_files = collect(workdir, self._render_docx, secrets)
        written = kept_files.written
        own: dict[str, JsonValue] = {"deliverable_written": bool(written)}
        if enveloped:
            summaries = [_tool_summary(envelope) for envelope in enveloped]
            own["assistant_turns"] = sum(count(e.get("assistantTurns")) for e in enveloped)
            own["tool_calls"] = sum(count(summary.get("calls")) for summary in summaries)
            own["tool_failures"] = sum(count(summary.get("failures")) for summary in summaries)
        calls = sum(len(turn.per_call) for turn in turns)
        facts = with_own_facts(self._stock_facts(trace.path, calls, usage, exit_.stopped), own)
        costs = [e.get("costUsd") for e in enveloped]
        fix = unreadable_fix([turn.transcript for turn in turns])
        outcome: dict[str, JsonValue] = {
            "stop": stop_word(exit_),
            "error": last.error,
            "returncode": exit_.returncode,
            "status": last.status,
            "openclaw_model": str(last.envelope.get("model") or ""),
            "openclaw_provider": str(last.envelope.get("provider") or ""),
            "usage": [row.model_dump(mode="json") for row in usage],
            "usage_source": source,
            "usage_rows": "per_call" if per_call else "per_run",
            "transcript_found": all(turn.transcript.found for turn in turns),
            "transcript_unreadable": sum(turn.transcript.unreadable for turn in turns),
            **({"transcript_unreadable_fix": fix} if fix else {}),
            "reported_totals": dict(totals(tuple(reported))) if reported else {},
            "usage_agrees": all(turn.agrees for turn in turns),
            "cost_usd": self._meter.cost(usage),
            "openclaw_cost_usd": last.envelope.get("costUsd")
            if len(turns) == 1
            else _summed([cost for cost in costs if isinstance(cost, int | float)]),
            "facts": facts,
            "deliverables": list(written),
            "converted_to_docx": list(kept_files.converted),
            "scrubbed": list(kept_files.scrubbed),
            "guard_tripped": [line for turn in turns for line in turn.ran.tripped],
            "home_removed": all(turn.ran.removed for turn in turns),
        }
        if ended is not None:
            outcome["turns"] = len(turns)
            outcome["ended"] = ended
        trace.write("outcome", outcome)
        if last.error:
            raise TargetError(last.error, usage=failed_usage(usage))
        return RunOutcome(
            output=last.final,
            artifacts=written,
            usage=usage,
            trace_path=str(trace.path),
            facts=facts,
        )


@dataclass(frozen=True)
class _Play:
    """What every turn of one case shares."""

    variant: Variant
    case: CaseInput
    limits: Limits
    files: OpenclawHome
    key: str
    trace: TraceWriter
    script: UserScript | None

    @property
    def workdir(self) -> Path:
        return Path(self.case.workdir).resolve()


@dataclass(frozen=True)
class _Turn:
    """One ``agent exec`` turn as it ended."""

    ran: Launched[Transcript]
    envelope: dict[str, Any]
    transcript: Transcript
    per_call: tuple[UsageRow, ...]
    reported: UsageRow | None
    status: str
    final: str
    error: str

    @property
    def exit(self) -> ChildExit:
        return self.ran.exit

    @property
    def usage(self) -> tuple[UsageRow, ...]:
        """One row per stored call, else the envelope's totals as one row."""
        return self.per_call or ((self.reported,) if self.reported else ())

    @property
    def source(self) -> str:
        return "transcript" if self.per_call else "envelope" if self.reported else "none"

    @property
    def agrees(self) -> bool:
        """The stored calls add up to the envelope's totals."""
        return (
            bool(self.per_call)
            and self.reported is not None
            and totals(self.per_call) == totals((self.reported,))
        )


def _tool_summary(envelope: Mapping[str, Any]) -> dict[str, Any]:
    summary = envelope.get("toolSummary")
    return summary if isinstance(summary, dict) else {}


def _summed(costs: Sequence[float]) -> float | None:
    return round(sum(costs), 6) if costs else None


def _take_out(laid: Sequence[Path]) -> None:
    for path in laid:
        path.unlink(missing_ok=True)


def carried(said: Sequence[tuple[str, str]], follow_up: str) -> str:
    """A follow-up as the next ``agent exec`` turn is given it: the conversation so far, each
    of the user's messages and the agent's reply to it, oldest first, then the follow-up.
    ``agent exec`` starts a new session on every run, so the conversation is carried in the
    message."""
    exchanges = "\n".join(
        f"<user>\n{user}\n</user>\n<assistant>\n{agent}\n</assistant>" for user, agent in said
    )
    return (
        f"{CARRIED_HEAD}\n\n<conversation>\n{exchanges}\n</conversation>\n\n"
        f"{CARRIED_NOW}\n\n{follow_up}"
    )
