"""`PiTarget`: one case, run by the pi coding agent in a throwaway agent folder.

    build      the parent's surface files with the arm's changes applied, read and checked
               (`surface.py`); an arm that changes ``defaultProvider`` or ``defaultModel`` is
               refused: the provider and model are the declaration's. No secret is ever in a
               variant.
    run_case   a fresh root outside the run directory, owner-only:
                   <root>/home/.pi/agent/   APPEND_SYSTEM.md, SYSTEM.md, settings.json (with
                                            target_options.provider and model written in)
                   <root>/home/tmp/         the child's temp folder
                   <root>/sessions/         pi's session file for this run
                   <root>/guard/            the scripts that shadow launchctl and its like
               then one child process, ``pi --mode json``, with that folder as its agent
               folder, the case folder as its working directory, every startup network
               request, extension, skill, prompt template, context file and project setting
               switched off on its command line, the key in its environment only, a deadline,
               and on macOS a sandbox profile
    usage      one row per model call from pi's session file, checked against the calls the
               stream reported; priced by this project's meter, never by pi
    deliverable  pi's file tools write text. A deliverable named ``*.docx`` is written by the
               agent as markdown (``*.docx.md``) and rendered after the run
    trace      the stream's records as one JSON line each in ``<cell>.trace.jsonl``, beside the
               case folder and out of the agent's reach (`trace_file`), with the value of any
               credential replaced before it is written
    afterwards the child's whole session is killed and the root is deleted, whatever happened
    converse   mode ``interactive``: the simulated user's opening is the task of the first
               run; after each run the user is asked to follow up, and the follow-up is the
               task of the next run, which resumes the same session (``--continue``) in the
               same root. pi has no question or approval channel with extensions off, so
               follow-ups are the only thing the user says after the opening
    mode auto  the same run: pi's own tool loop, as one agent at depth 1. Its model calls are
               made inside the child, so the cell is reserved as one, watched against its
               ceiling and settled with what the session file holds; the recovery facts and
               the flat loop facts are added (`flat_loop_facts`)

pi exits 0 in JSON mode even when the provider refused every call: whether the run failed is
read from its last model reply (``stopReason`` ``error`` or ``aborted``).
"""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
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
    ChildExit,
    Sandbox,
    confine,
    deadlines,
    exit_error,
    program_roots,
    read_guard,
    run_child,
    stop_word,
    write_guard,
)
from auto_hillclimb.adapters.common.process_target import Launch, Launched, ProcessTarget
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, Provider
from auto_hillclimb.adapters.common.skills import SKILLS_DIR
from auto_hillclimb.adapters.common.thread import (
    ScriptedUser,
    TracedUser,
    UserScript,
    task_text,
)
from auto_hillclimb.adapters.common.trace import (
    TraceWriter,
    environment_secrets,
    read_trace,
    trace_file,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.adapters.common.usage import failed_usage, over_ceiling
from auto_hillclimb.adapters.common.variant import refuse_owned_change
from auto_hillclimb.adapters.targets.pi.surface import (
    APPEND_FILE,
    COMPONENTS,
    OWNED_KEYS,
    SETTINGS_FILE,
    SURFACE_FILES,
    PiHome,
    declared_settings,
    load_home,
)
from auto_hillclimb.adapters.targets.pi.usage import StreamReader, session_usage, totals
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.loop import flat_loop_facts
from auto_hillclimb.core.ports import Meter, UserSimulator
from auto_hillclimb.core.types import (
    Arm,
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
    "KEY_ENV",
    "PI_FLAGS",
    "ROOT_PREFIX",
    "PiTarget",
    "Sandbox",
    "sweep_stale_roots",
]

ROOT_PREFIX: Final = "ahc-pi-"
#: Switched off on every run, whatever a variant says: the startup requests to pi.dev (model
#: catalog, version check) and the downloads of ripgrep and fd (``--offline``); every
#: extension, built-in ones included (MCP, codemode, tool search, llama.cpp); skills, prompt
#: templates and themes; ``AGENTS.md`` and ``CLAUDE.md`` in the working folder and every
#: folder above it, which would be the owner's files; and a case folder's own ``.pi``.
PI_FLAGS: Final[tuple[str, ...]] = (
    "--offline",
    "--no-extensions",
    "--no-mcp",
    "--no-skills",
    "--no-prompt-templates",
    "--no-themes",
    "--no-context-files",
    "--no-approve",
)
#: The task is pi's one positional argument; a command line has a size limit.
_MAX_TASK_BYTES: Final = 200_000
_FAILED_STOPS: Final = frozenset({"error", "aborted"})


def sweep_stale_roots(parent: Path) -> list[str]:
    """Delete the roots an earlier process of this adapter left when it was killed: the ones
    named for a process that no longer exists. Returns their names."""
    return _sweep(parent, ROOT_PREFIX)


def _refuse_container(case: CaseInput) -> None:
    if case.container is not None:
        raise TargetError(
            "the benchmark staged this case in a container, and the pi target runs only "
            "on this machine in this build",
            usage=(),
        )


def _refuse_long(task: str, what: str) -> None:
    if len(task.encode("utf-8")) > _MAX_TASK_BYTES:
        raise TargetError(
            f"the {what} is longer than the {_MAX_TASK_BYTES} bytes pi's command line takes",
            usage=(),
        )


def _reported_error(exit_: ChildExit, final: Mapping[str, Any], stop: str) -> str:
    """What pi itself says went wrong, after the checks every process target makes."""
    if not final:
        return f"pi ended (status {exit_.returncode}) without a model reply"
    if stop in _FAILED_STOPS:
        return f"pi reported: {str(final.get('error') or stop)[:300]}"
    return ""


class PiTarget(ProcessTarget[PiHome]):
    WHO: ClassVar[str] = "pi"
    ROOT_PREFIX: ClassVar[str] = ROOT_PREFIX

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        command: Sequence[str],
        readable: Sequence[Path] = (),
        render_docx: Callable[[str, Path], None] = write_docx,
        sandbox: Sandbox = "auto",
        max_agent_cost_usd: float | None = None,
        provider: Provider = DEFAULT_PROVIDER,
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        watch_every_s: float = 2.0,
        run_mode: RunMode = "workflow",
    ) -> None:
        """
        Args:
            model: The model the agent runs on; a variant's ``settings.json`` must name it.
            command: What starts pi, before its own arguments: the Node interpreter and
                pi's command-line script.
            readable: Where pi's code is (the export and the interpreter's install): the
                sandbox lets the child read these and nothing else under ``/Users``.
            render_docx: Markdown to a Word package at a path.
            sandbox: ``auto`` confines the child with ``sandbox-exec`` where it exists.
            max_agent_cost_usd: The most the agent's own calls may cost in one case. The
                lower of this and the limit the engine hands over applies.
            provider: The provider the agent runs on (`adapters.common.providers`).
            key_env: The environment variable that holds the provider key; None is the
                provider's own (`KEY_ENVS`).
            environ: Where the key is read from; None is this process's environment.
            temp_parent: Where the throwaway roots are made; None is the system temp folder.
            watch_every_s: How often the cost ceiling and the turn limit are checked.
            run_mode: The climb's mode (`Climb.mode`); ``auto`` adds the loop facts.
        """
        if not command:
            raise ValueError("command names the program that starts pi")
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
        self._command = tuple(command)
        self._readable = tuple(readable)
        self._run_mode: RunMode = run_mode

    def modes(self) -> frozenset[RunMode]:
        """``workflow``, ``interactive`` (`converse`) and ``auto``. In ``auto``, pi's own tool
        loop runs as it always does, as one agent: pi has no sub-agent of its own and every
        extension is off. Its model calls are made inside the child process, so they are
        metered as one cell and watched against the cell's ceiling, not reserved one by one.
        pi runs on this machine only, so every mode is played here."""
        return frozenset({"workflow", "interactive", "auto"})

    def _stock_facts(
        self, trace_path: Path, calls: int, usage: Sequence[UsageRow], stopped: str
    ) -> dict[str, JsonValue]:
        """The stock facts of a run: the trajectory facts, and in mode ``auto`` the recovery
        facts and the flat loop facts (``calls``: the model calls pi made). ``stopped_at_cap``
        is true when the watcher stopped the run at the cell's ceiling or the turn limit."""
        records = read_trace(trace_path)
        if self._run_mode != "auto":
            return trajectory_facts(records)
        return {
            **trajectory_facts(records, loop=True),
            **flat_loop_facts(
                calls,
                self._meter.cost(usage),
                stopped.startswith(("cost_ceiling", "max_turns")),
            ),
        }

    def components(self) -> tuple[Component, ...]:
        return COMPONENTS

    def _load(self, root: Path) -> PiHome:
        return load_home(root)

    def _refuse_owned_change(self, parent: Path, built: PiHome) -> None:
        refuse_owned_change(SETTINGS_FILE, OWNED_KEYS, self._load(parent).owned, built.owned)

    def _check_built(self, parent: Path, dest: Path, arm: Arm) -> PiHome:
        """An empty ``APPEND_SYSTEM.md`` is the base's way to run pi's stock prompt; an arm
        that empties one its parent filled has removed the harness's instructions."""
        home = super()._check_built(parent, dest, arm)
        if arm.kind != "base" and not home.append_system and self._load(parent).append_system:
            raise TargetError(
                f"{APPEND_FILE} is empty: an arm may not empty it (only a base may be the "
                "stock prompt with nothing appended)"
            )
        return home

    async def preflight(self, variant: Variant) -> None:
        self._load(Path(variant.root))
        program = Path(self._command[0])
        if not program.is_file() or not os.access(program, os.X_OK):
            raise TargetError(f"the program that starts pi is not here: {program}", usage=())

    def _lay_out(self, root: Path, variant: Variant, files: PiHome) -> None:
        agent = root / "home" / ".pi" / "agent"
        agent.mkdir(parents=True)
        (root / "home" / "tmp").mkdir()
        (root / "sessions").mkdir()
        for name in SURFACE_FILES:
            source = Path(variant.root) / name
            # An empty addendum is not laid: pi appends any file that is not zero bytes.
            if source.is_file() and (name != APPEND_FILE or files.append_system):
                shutil.copyfile(source, agent / name)
        declared = declared_settings(files.settings_text, self._model, self._provider)
        if declared != files.settings_text:
            (agent / SETTINGS_FILE).write_text(declared, "utf-8")
        if files.memory:
            with (agent / APPEND_FILE).open("a", encoding="utf-8") as appended:
                appended.write(files.memory)
        if files.skills:
            # Outside the agent folder: pi reads them only where `--skill` names them.
            shutil.copytree(Path(variant.root) / SKILLS_DIR, root / SKILLS_DIR)

    def _argv(
        self,
        root: Path,
        workdir: Path,
        files: PiHome,
        task: str,
        confined: bool,
        resume: bool = False,
    ) -> list[str]:
        """``resume``: a follow-up in a conversation, run on the session the earlier runs
        left under ``--session-dir`` (``--continue``: its most recent one for this folder)."""
        argv = [
            *self._command,
            "--mode",
            "json",
            "--agent-dir",
            str(root / "home" / ".pi" / "agent"),
            "--session-dir",
            str(root / "sessions"),
            *(["--continue"] if resume else []),
            "--provider",
            self._provider,
            "--model",
            self._model,
            "--thinking",
            files.thinking,
            "--tools",
            ",".join(files.tools),
            *PI_FLAGS,
            # `--no-skills` stops every discovery; only the variant's own skills are named.
            *(arg for name in files.skills for arg in ("--skill", str(root / SKILLS_DIR / name))),
            "--",
            # A first argument that starts with "@" is read by pi as a file to attach.
            f"\n{task}" if task.startswith("@") else task,
        ]
        if not confined:
            return argv
        return confine(
            argv,
            root,
            writable=[root, workdir / OUTPUT_DIR],
            readable=[
                workdir,
                *program_roots(self._command[0]),
                *(path.resolve() for path in self._readable),
            ],
        )

    def _child_env(self, root: Path, key: str) -> dict[str, str]:
        home = root / "home"
        return {
            "HOME": str(home),
            "PI_CODING_AGENT_DIR": str(home / ".pi" / "agent"),
            "PI_OFFLINE": "1",
            "PI_SKIP_VERSION_CHECK": "1",
            "TMPDIR": str(home / "tmp"),
            "PATH": f"{root / 'guard'}:/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
            self._key_env: key,
        }

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        files = self._load(Path(variant.root))
        environ, key = self._key()
        _refuse_container(case)
        task, user = task_text(case, DOCX_NOTE, who="pi")
        _refuse_long(task, "task")
        workdir = Path(case.workdir).resolve()
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(trace_file(workdir), secrets)
        return await self._play(variant, case, limits, files, key, secrets, trace, task, user)

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        """Mode ``interactive``: one case as a conversation with ``user``. The user's opening
        is the task of the first run; after each run the user is asked to follow up, and a
        follow-up is the task of the next run, which resumes the same session
        (``--continue``) in the same throwaway root. pi asks no question and no approval of
        its own (its only channel for them is an extension's dialog, and extensions are
        off), so a question the agent writes in its reply reaches the user as the end of
        its turn, and the user's answer is the follow-up."""
        files = self._load(Path(variant.root))
        environ, key = self._key()
        _refuse_container(case)
        workdir = Path(case.workdir).resolve()
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(trace_file(workdir), secrets)
        talk = TracedUser(user, trace)
        try:
            opening = await talk.opening()
            task = "\n\n".join((opening, DOCX_NOTE))
            _refuse_long(task, "opening")
        except BaseException:
            trace.close()
            raise
        return await self._play(variant, case, limits, files, key, secrets, trace, task, None, talk)

    async def _play(
        self,
        variant: Variant,
        case: CaseInput,
        limits: Limits,
        files: PiHome,
        key: str,
        secrets: Sequence[str],
        trace: TraceWriter,
        task: str,
        user: UserScript | None,
        talk: TracedUser | None = None,
    ) -> RunOutcome:
        """One case: one run of pi, or with ``talk`` a conversation of resumed runs."""
        workdir = Path(case.workdir).resolve()
        (workdir / OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
        confined = self._confined()
        ceiling = self._ceiling(limits)
        deadline_s, _ = deadlines(limits.timeout_s)
        root = self._root(variant, workdir)
        reader = StreamReader(trace, self._model)

        def prepare() -> Launch:
            self._lay_out(root, variant, files)
            trace.write(
                "run",
                {
                    "arm": variant.arm_id,
                    "case": case.case_id,
                    "trial": case.trial,
                    "fingerprint": files.fingerprint,
                    "model": self._model,
                    "tools": list(files.tools),
                    "thinking": files.thinking,
                    "deadline_s": round(deadline_s, 3),
                    "cost_ceiling_usd": ceiling,
                    "max_turns": limits.max_turns,
                    "sandbox": "seatbelt" if confined else "none",
                    "system": files.system,
                    "append_system": files.append_system,
                    "task": task,
                },
            )
            if user is not None:
                ScriptedUser(user, trace).opening()

            def watch() -> str:
                stop = over_ceiling(self._meter, ceiling, lambda: reader.calls)
                if stop:
                    return stop
                if limits.max_turns is not None and reader.turns >= limits.max_turns:
                    return f"max_turns: {reader.turns} of {limits.max_turns}"
                return ""

            return Launch(
                self._argv(root, workdir, files, task, confined),
                self._child_env(root, key),
                reader,
                watch,
            )

        def stored() -> tuple[UsageRow, ...] | None:
            return session_usage(root / "sessions", self._model)

        if talk is None:
            ran = await self._launch(
                root, trace, workdir=workdir, deadline_s=deadline_s, prepare=prepare, stored=stored
            )
        else:

            def again(said: str) -> list[str]:
                return self._argv(root, workdir, files, said, confined, resume=True)

            ran = await self._conversation(
                root,
                trace,
                workdir=workdir,
                deadline_s=deadline_s,
                prepare=prepare,
                stored=stored,
                talk=talk,
                reader=reader,
                again=again,
                max_turns=limits.max_turns,
            )
        try:
            return self._conclude(trace, ran, reader, workdir, secrets, deadline_s)
        finally:
            trace.close()

    async def _conversation(
        self,
        root: Path,
        trace: TraceWriter,
        *,
        workdir: Path,
        deadline_s: float,
        prepare: Callable[[], Launch],
        stored: Callable[[], tuple[UsageRow, ...] | None],
        talk: TracedUser,
        reader: StreamReader,
        again: Callable[[str], list[str]],
        max_turns: int | None,
    ) -> Launched[tuple[UsageRow, ...] | None]:
        """`ProcessTarget._launch` for a conversation: the root is laid out once and kept for
        every run of it, so each follow-up resumes pi's session there. After each run that
        ended well the user is asked to follow up; the conversation ends when the user ends
        it, a run fails or is stopped, the turn limit is reached or the deadline (one for the
        whole conversation) passes. The root is removed whatever happened."""
        began = time.monotonic()
        ended: ChildExit | None = None
        finished = False
        try:
            guard_log = write_guard(root / "guard")
            launch = prepare()
            argv = list(launch.argv)
            while True:
                ended = await run_child(
                    argv,
                    cwd=workdir,
                    env=launch.env,
                    timeout_s=deadline_s - (time.monotonic() - began),
                    on_line=launch.on_line,
                    watch=launch.watch,
                    watch_every_s=self._watch_every_s,
                    marker=str(root),
                )
                stop = str(reader.final.get("stop_reason", ""))
                if ended.timed_out or ended.stopped or ended.returncode or not reader.final:
                    break
                if stop in _FAILED_STOPS:
                    break
                if max_turns is not None and reader.turns >= max_turns:
                    ended = replace(ended, stopped=f"max_turns: {reader.turns} of {max_turns}")
                    break
                follow = await talk.follow_up(str(reader.final.get("text", "")))
                if follow is None:
                    break
                if deadline_s - (time.monotonic() - began) <= 0:
                    ended = replace(ended, timed_out=True)
                    break
                if len(follow.encode("utf-8")) > _MAX_TASK_BYTES:
                    ended = replace(ended, stopped=f"follow_up_too_long: over {_MAX_TASK_BYTES}")
                    break
                # The next run's reply is its own: a run that ends with none is a crash.
                reader.final = {}
                argv = again(follow)
            kept = stored()
            tripped = read_guard(guard_log)
            finished = True
        finally:
            shutil.rmtree(root, ignore_errors=True)
            if not finished:
                trace.write("outcome", {"stop": "cancelled", "home_removed": not root.exists()})
                trace.close()
        assert ended is not None
        return Launched(ended, tripped, kept, not root.exists())

    def _conclude(
        self,
        trace: TraceWriter,
        ran: Launched[tuple[UsageRow, ...] | None],
        reader: StreamReader,
        workdir: Path,
        secrets: Sequence[str],
        deadline_s: float,
    ) -> RunOutcome:
        exit_, stored = ran.exit, ran.stored
        streamed = tuple(reader.calls)
        seen, kept = totals(streamed), totals(stored or ())
        # The session file is pi's own record of every call; the stream is the check of it.
        # A session file that holds less than the stream saw is not used.
        if stored is not None and all(kept[k] >= seen[k] for k in seen):
            usage, source = stored, "session"
        else:
            usage, source = streamed, "stream"
        final = reader.final
        stop = str(final.get("stop_reason", ""))
        error = exit_error(exit_, ran.tripped, deadline_s)
        if error is None:
            error = _reported_error(exit_, final, stop)
        if exit_.stderr_tail and (error or exit_.returncode):
            trace.write("stderr", {"tail": list(exit_.stderr_tail)})
        if final:
            trace.write(
                "result",
                {"text": str(final.get("text", "")), "error": error, "stop_reason": stop},
            )
        kept_files = collect(workdir, self._render_docx, secrets)
        left = kept_files.written
        facts = with_own_facts(
            # A session file can hold a call the stream did not report (its usage entry).
            self._stock_facts(
                trace.path, max(reader.model_calls, len(usage)), usage, exit_.stopped
            ),
            {
                "assistant_turns": reader.turns,
                "tool_calls": reader.tool_calls,
                "turn_limit_reached": exit_.stopped.startswith("max_turns"),
                "stop_reason": stop,
                "deliverable_written": bool(left),
            },
        )
        trace.write(
            "outcome",
            {
                "stop": stop_word(exit_),
                "error": error,
                "returncode": exit_.returncode,
                "usage": [row.model_dump(mode="json") for row in usage],
                "usage_source": source,
                "usage_rows": "per_call",
                "stream_totals": dict(seen),
                "session_totals": dict(kept) if stored is not None else None,
                "usage_agrees": stored is not None and seen == kept,
                "cost_usd": self._meter.cost(usage),
                "facts": facts,
                "deliverables": list(left),
                "converted_to_docx": list(kept_files.converted),
                "scrubbed": list(kept_files.scrubbed),
                "guard_tripped": list(ran.tripped),
                "home_removed": ran.removed,
            },
        )
        if error:
            raise TargetError(error, usage=failed_usage(usage))
        return RunOutcome(
            output=str(final.get("text", "")).strip(),
            artifacts=left,
            usage=usage,
            trace_path=str(trace.path),
            facts=facts,
        )
