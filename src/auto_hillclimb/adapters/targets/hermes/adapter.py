"""`HermesTarget`: one case, run by the hermes agent in a throwaway home.

    build      the parent's surface files with the arm's changes applied, read and checked
               (`surface.py`); an arm that changes ``config.yaml``'s ``model`` section is
               refused: the model and provider are the declaration's. No secret is ever in a
               variant. An arm that changes hermes
               source gets a copy-on-write clone of the export with its files laid over,
               and hermes's own tests are run against the clone; a failing run refuses the
               arm (`source.py`).
    run_case   a fresh root outside the run directory, owner-only:
                   <root>/home/.hermes/   SOUL.md and config.yaml, copied from the variant,
                                          with target_options.model and provider written
                                          into config.yaml's model section
                   <root>/guard/          the scripts that shadow launchctl and its like
                   <root>/task.txt        the task as the agent is given it
               then one child process (`driver.py`, run by the hermes environment's own
               interpreter) with that home, the case folder as its working directory, the
               key in its environment only, a deadline, and on macOS a sandbox profile
    usage      the per-model rows of the home's ``state.db``, cross-checked against the
               totals the driver reports; priced by this project's meter, never by hermes
    deliverable  hermes's file tools write text. A deliverable named ``*.docx`` is written by
               the agent as markdown (``*.docx.md``) and rendered here to a Word package
               after the run; the trace records each conversion.
    trace      every record of the run as one JSON line in ``<cell>.trace.jsonl``, beside the
               case folder and out of the agent's reach (`trace_file`), with the value of
               any credential replaced before it is written. hermes's ``clarify``
               and ``todo`` tool calls are also written as ``ask`` and ``plan`` records,
               just before the call, for the interaction facts
    thread     a thread case (`adapters.common.thread`) is given its opening alone, written
               to the trace as a ``user`` record. In mode ``workflow`` hermes plays one turn:
               a thread whose case user would answer, approve or follow up is refused before
               it runs
    converse   mode ``interactive`` (on this machine, not in a container): the simulated
               user's opening is the task; the driver runs with ``--interactive`` and asks
               the user over its stdin and stdout (`driver.py`): each ``clarify`` question,
               each approval hermes's gate asks for, and a follow-up after each turn, run as
               the next turn with the conversation so far. What the user says is written in
               the case user's records (`TracedUser`). A call that waited on an approval is
               written after it: granted, as a ``tool_use`` marked ``risky``; refused, before
               the decision and unmarked, since hermes never ran it. Only the user's words
               cross that channel; the user's key, if it has one, never reaches the child
    facts      what became of the iteration budget, read from the agent's own counters and
               transcript by the driver, and whether a deliverable file exists: in the
               trace's ``outcome`` record and in `RunOutcome.facts`
    afterwards the child's whole session is killed and the root is deleted, whatever happened

The key is read from this process's environment and handed to the child's environment. It is
never written to the home, the case folder, the trace or the variant.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar, Final

from pydantic import JsonValue

from auto_hillclimb.adapters.common.deliverables import (
    DOCX_NOTE,
    OUTPUT_DIR,
    SOURCES_DIR,
    collect,
)
from auto_hillclimb.adapters.common.deliverables import sweep_stale_roots as _sweep
from auto_hillclimb.adapters.common.docker import Docker
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.keys import KEY_ENV
from auto_hillclimb.adapters.common.process import (
    ChildExit,
    Sandbox,
    confine,
    deadlines,
    exit_error,
    program_roots,
    run_budget,
    run_child,
    stop_word,
)
from auto_hillclimb.adapters.common.process_target import Launch, Launched, ProcessTarget
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, Provider
from auto_hillclimb.adapters.common.skills import SKILLS_DIR
from auto_hillclimb.adapters.common.thread import ScriptedUser, TracedUser, task_text
from auto_hillclimb.adapters.common.trace import (
    REDACTED,
    TRACE_FILE,
    TraceWriter,
    environment_secrets,
    read_trace,
    trace_file,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.adapters.common.usage import failed_usage, over_ceiling
from auto_hillclimb.adapters.common.variant import refuse_owned_change
from auto_hillclimb.adapters.targets.hermes.container import (
    RUN_DIR,
    RUNTIME_DIR,
    SOURCE_EXCLUDE,
    SOURCE_IN,
    docker_environment,
    driver_command,
    kill_command,
    run_files,
    runtime_check_command,
    unpack_command,
)
from auto_hillclimb.adapters.targets.hermes.source import (
    REFERENCE_DIR,
    SOURCE_DIR,
    changed_source,
    ensure_clone,
    is_test_file,
    materialise,
    run_source_tests,
    source_fingerprint,
    source_includes,
)
from auto_hillclimb.adapters.targets.hermes.surface import (
    COMPONENTS,
    CONFIG_FILE,
    OWNED_KEYS,
    SOUL_FILE,
    HermesHome,
    declared_config,
    load_home,
    refuse_tool_text_change,
    with_skills_toolset,
)
from auto_hillclimb.adapters.targets.hermes.usage import budget_facts, call_row
from auto_hillclimb.adapters.targets.hermes.usage import count as _int
from auto_hillclimb.adapters.targets.hermes.usage import per_call as _per_call
from auto_hillclimb.adapters.targets.hermes.usage import totals as _totals
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.loop import flat_loop_facts
from auto_hillclimb.core.ports import Meter, UserSimulator
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Component,
    Environment,
    Limits,
    RunMode,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

__all__ = [
    "DRIVER_PATH",
    "KEY_ENV",
    "REDACTED",
    "ROOT_PREFIX",
    "SOURCES_DIR",
    "SOURCE_CLONES_DIR",
    "TRACE_FILE",
    "HermesTarget",
    "Sandbox",
    "sweep_stale_roots",
]

DRIVER_PATH: Final = Path(__file__).parent / "driver.py"
ROOT_PREFIX: Final = "ahc-hermes-"
#: Beside the run directory's ``variants/``: one clone of the export per source arm.
SOURCE_CLONES_DIR: Final = "hermes-sources"
_SETUP_STEP_S: Final = 60.0
_SOURCE_COPY_S: Final = 300.0

#: In the throwaway root: the variant's ``tool_text.yaml`` as the driver reads it.
TOOL_TEXT_JSON: Final = "tool_text.json"

#: hermes's tools that are also interaction records: a question to the person, a plan.
_INTERACTION_TOOLS: Final = {"clarify": "ask", "todo": "plan"}


def sweep_stale_roots(parent: Path) -> list[str]:
    """Delete the roots an earlier process of this adapter left when it was killed: the ones
    named for a process that no longer exists. Returns their names."""
    return _sweep(parent, ROOT_PREFIX)


def _reported_error(exit_: ChildExit, result: Mapping[str, Any]) -> str:
    """What hermes itself says went wrong, after the checks every process target makes."""
    if not result:
        return f"hermes ended (status {exit_.returncode}) without a result record"
    if result.get("error") or result.get("exit_code"):
        return f"hermes reported: {str(result.get('error') or 'a failed turn')[:300]}"
    return ""


def _source_error(strays: Sequence[str]) -> str:
    return "the variant's source was not what ran: " + (
        ", ".join(strays) or "the driver did not say which modules it loaded"
    )


def _strings(items: Sequence[str]) -> list[JsonValue]:
    return list(items)


def state_db_usage(home: Path) -> tuple[UsageRow, ...]:
    """The model calls hermes recorded in ``<home>/state.db``, one row per model. Empty when
    there is no store yet or it cannot be read."""
    path = home / "state.db"
    if not path.is_file():
        return ()
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = connection.execute(
                "SELECT model, SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens), "
                "SUM(cache_write_tokens) FROM session_model_usage GROUP BY model ORDER BY model"
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return ()
    return tuple(
        UsageRow(
            model=str(model),
            input_tokens=_int(fresh),
            output_tokens=_int(output),
            cached_input_tokens=_int(read),
            cache_write_tokens=_int(written),
        )
        for model, fresh, output, read, written in rows
        if _int(fresh) + _int(output) + _int(read) + _int(written) > 0
    )


class _Conversation:
    """One interactive case's side of the driver's channel: each ``user_request`` line is put
    to the simulated user and the reply goes back as one JSON line."""

    def __init__(self, user: TracedUser, trace: TraceWriter) -> None:
        self.user = user
        self._trace = trace
        #: The ``tool_use`` records not yet written (`HermesTarget._line_reader`).
        self.held: list[dict[str, Any]] = []
        #: The text of the turn in progress.
        self.parts: list[str] = []
        #: The agent's reply at the end of each turn.
        self.replies: list[str] = []

    def flush(self) -> None:
        for call in self.held:
            self._trace.write("tool_use", call)
        self.held.clear()

    async def answer(self, line: str) -> str | None:
        try:
            record = json.loads(line)
        except ValueError:
            return None
        if not isinstance(record, dict) or record.get("type") != "user_request":
            return None
        kind = record.get("kind")
        text = str(record.get("text") or "")
        if kind == "question":
            self.flush()
            return json.dumps({"text": await self.user.answer(text)})
        if kind == "approval":
            action = str(record.get("action") or "terminal")
            gated = self.held.pop() if self.held else None
            self.flush()
            self._trace.write("approval_request", {"action": action})
            reply = await self.user.ask_approval(action, text)
            if gated is not None and reply.granted is not True:
                # Refused: hermes never runs it, so it is no action taken after a refusal.
                self._trace.write("tool_use", gated)
            granted = self.user.record_approval(action, reply)
            if gated is not None and granted:
                self._trace.write("tool_use", {**gated, "risky": True})
            return json.dumps({"granted": granted})
        self.flush()
        if self.parts:
            self._trace.write("text", {"text": "".join(self.parts)})
            self.parts.clear()
        self.replies.append(text)
        return json.dumps({"text": await self.user.follow_up(text)})


class HermesTarget(ProcessTarget[HermesHome]):
    WHO: ClassVar[str] = "hermes"
    ROOT_PREFIX: ClassVar[str] = ROOT_PREFIX

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        python: Path,
        render_docx: Callable[[str, Path], None] = write_docx,
        source: Path | None = None,
        driver: Path = DRIVER_PATH,
        sandbox: Sandbox = "auto",
        max_agent_cost_usd: float | None = None,
        provider: Provider = DEFAULT_PROVIDER,
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        watch_every_s: float = 5.0,
        test_python: Path | None = None,
        source_tests: Sequence[str] = (),
        reference_files: Sequence[str] = (),
        source_tests_timeout_s: float = 900.0,
        container: bool = False,
        run_mode: RunMode = "workflow",
    ) -> None:
        """
        Args:
            model: The model the agent runs on; a variant's ``config.yaml`` must name it.
            python: The interpreter of the environment hermes is installed in.
            render_docx: Markdown to a Word package at a path.
            source: Where hermes's code is, when it is not inside ``python``'s environment
                (an editable install): the sandbox must let the child read it.
            sandbox: ``auto`` confines the child with ``sandbox-exec`` where it exists.
            max_agent_cost_usd: The most the agent's own calls may cost in one case. The
                lower of this and the limit the engine hands over applies.
            provider: The provider the agent runs on (`adapters.common.providers`).
            key_env: The environment variable that holds the provider key; None is the
                provider's own (`KEY_ENVS`).
            environ: Where the key is read from; None is this process's environment.
            temp_parent: Where the throwaway roots are made; None is the system temp folder.
            test_python: The interpreter hermes's own tests run under, for arms that change
                hermes source.
            source_tests: The hermes test files every source arm must keep passing.
            reference_files: Hermes files copied into the variant for a proposer to read.
            container: The agent runs inside the container a benchmark stages each case in
                (`CaseInput.container`) and never on this machine. Only then may a
                variant enable the ``terminal`` toolset.
            run_mode: The climb's mode (`Climb.mode`). ``auto``: hermes's own tool loop, one
                agent at depth 1 (delegation is not an allowed toolset), with the loop facts
                read from its per-call records and the recovery facts from its trace.
                ``interactive``: a variant may enable the ``clarify`` toolset, and each case
                is a conversation (`converse`).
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
        self._python = python
        self._source = source
        self._driver = driver
        self._test_python = test_python
        self._source_tests = tuple(source_tests)
        self._reference_files = tuple(reference_files)
        self._source_tests_timeout_s = source_tests_timeout_s
        self._container = container
        self._run_mode: RunMode = run_mode
        self._interactive = run_mode == "interactive"

    def modes(self) -> frozenset[RunMode]:
        """``workflow``, ``auto`` and, on this machine, ``interactive``. In ``auto``, hermes's
        own tool loop runs as it always does, as one agent; its model calls are made inside
        the child process, so they are metered as one cell and watched against the cell's
        ceiling, not reserved one by one. Inside a container the driver has no channel to the
        simulated user yet, so ``interactive`` is not offered there."""
        if self._container:
            return frozenset({"workflow", "auto"})
        return frozenset({"workflow", "interactive", "auto"})

    def _stock_facts(
        self, trace_path: Path, calls: int, usage: Sequence[UsageRow], stopped: str
    ) -> dict[str, JsonValue]:
        """The stock facts of a run: the trajectory facts, and in mode ``auto`` the recovery
        facts and the flat loop facts (``calls``: the model calls hermes recorded)."""
        records = read_trace(trace_path)
        if self._run_mode != "auto":
            return trajectory_facts(records)
        return {
            **trajectory_facts(records, loop=True),
            # A store with usage and no count of calls held at least one.
            **flat_loop_facts(
                max(calls, 1 if usage else 0),
                self._meter.cost(usage),
                stopped.startswith("cost_ceiling"),
            ),
        }

    def confinement(self) -> str | None:
        if self._container:
            return (
                "container: each case runs hermes inside the container the benchmark staged "
                "for it, never on this machine; the container mounts no folder of this machine "
                "and the provider key reaches the one driver process by name"
            )
        return super().confinement()

    def components(self) -> tuple[Component, ...]:
        """The home's pieces (`surface.COMPONENTS`) and hermes's own source, on the ``code``
        axis: the files under ``hermes-src/`` a source climb puts on the surface."""
        return (*COMPONENTS, Component(name="source", axis="code", include=(f"{SOURCE_DIR}/**",)))

    def surface_sources(self) -> dict[str, Path]:
        """Where the base's surface files come from (`SurfaceSourced`): the home from the
        surface root and, for a surface that names hermes source, ``hermes-src/`` from the
        export the base arm is laid from. The base hash covers both."""
        sources = {"": Path(self._surface.root)}
        named = any(p.startswith(f"{SOURCE_DIR}/") for p in self._surface.include)
        if named and self._source is not None:
            sources[SOURCE_DIR] = self._source
        return sources

    def _load(self, root: Path) -> HermesHome:
        return load_home(root, container=self._container, interactive=self._interactive)

    def _refuse_owned_change(self, parent: Path, built: HermesHome) -> None:
        """The declaration's keys of ``config.yaml``, and the names ``tool_text.yaml`` holds:
        an arm changes their text only (`refuse_tool_text_change`)."""
        before = self._load(parent)
        refuse_owned_change(CONFIG_FILE, OWNED_KEYS, before.owned, built.owned)
        refuse_tool_text_change(before.tool_text, built.tool_text)

    def _config_text(self, files: HermesHome) -> str:
        declared = declared_config(files.config_text, self._model, self._provider)
        return with_skills_toolset(declared) if files.skills else declared

    async def _after_apply(self, dest: Path, arm: Arm) -> None:
        """A surface with hermes source, or reference files for the proposer: the export's
        files are copied in once, under the arm's own changes."""
        sources = source_includes(self._surface.include)
        fresh = not (dest / SOURCE_DIR).exists() and not (dest / REFERENCE_DIR).exists()
        if (sources or self._reference_files) and fresh:
            materialise(self._export(), dest, sources, self._reference_files)
            for change in arm.files:
                if change.content is not None:
                    (dest / change.path).write_text(change.content, "utf-8")

    async def _handle(self, dest: Path, home: HermesHome) -> dict[str, str]:
        """An arm that changes hermes source also gets a checked clone of it."""
        handle = {"fingerprint": home.fingerprint}
        sources = source_includes(self._surface.include)
        changed = changed_source(dest, self._export(), sources) if sources else {}
        if changed:
            clone = dest.resolve().parent.parent / SOURCE_CLONES_DIR / dest.name
            handle["checks"] = await self._check_source(clone, changed)
            handle["source"] = str(clone)
            handle["source_fingerprint"] = source_fingerprint(changed)
        return handle

    def _export(self) -> Path:
        if self._source is None or not self._source.is_dir():
            raise TargetError("this climb changes hermes source and no export of it was found")
        return self._source

    async def _check_source(self, clone: Path, changed: Mapping[str, str]) -> str:
        """Clone the export with the arm's files laid over it and run hermes's tests there.
        Returns what the tests said; raises `ArmRefused` when they fail."""
        if self._test_python is None:
            raise TargetError("this arm changes hermes source and no test environment was found")
        earlier = await ensure_clone(self._export(), clone, changed)
        if earlier:
            return earlier
        files = sorted({*self._source_tests, *(rel for rel in changed if is_test_file(rel))})
        check = await run_source_tests(
            clone,
            files,
            python=self._test_python,
            temp_parent=self._temp(),
            root_prefix=ROOT_PREFIX,
            confined=self._confined(),
            timeout_s=self._source_tests_timeout_s,
        )
        if not check.passed:
            raise ArmRefused(f"{check.text}; the end of the run:\n{check.tail}")
        return check.text

    def _lay_out(self, root: Path, variant: Variant, files: HermesHome, task: str) -> None:
        home = root / "home" / ".hermes"
        home.mkdir(parents=True)
        (root / "home" / "tmp").mkdir()
        for name in (SOUL_FILE, CONFIG_FILE):
            shutil.copyfile(Path(variant.root) / name, home / name)
        if files.skills:
            shutil.copytree(Path(variant.root) / SKILLS_DIR, home / SKILLS_DIR)
        if files.memory:
            with (home / SOUL_FILE).open("a", encoding="utf-8") as soul:
                soul.write(files.memory)
        declared = self._config_text(files)
        if declared != files.config_text:
            (home / CONFIG_FILE).write_text(declared, "utf-8")
        if files.tool_text:
            # Beside the home, not in it: hermes reads nothing of it; the driver does.
            (root / TOOL_TEXT_JSON).write_text(files.tool_text_json, "utf-8")
        (root / "task.txt").write_text(task, "utf-8")

    def _argv(
        self,
        root: Path,
        workdir: Path,
        budget_s: float,
        confined: bool,
        clone: Path | None = None,
        interactive: bool = False,
    ) -> list[str]:
        argv = [
            str(self._python),
            str(self._driver),
            "--task-file",
            str(root / "task.txt"),
            "--cwd",
            str(workdir),
            "--run-budget-s",
            f"{budget_s:.0f}",
            *(
                ["--tool-text", str(root / TOOL_TEXT_JSON)]
                if (root / TOOL_TEXT_JSON).is_file()
                else []
            ),
            *(["--interactive"] if interactive else []),
        ]
        if not confined:
            return argv
        return confine(
            argv,
            root,
            writable=[root, workdir / OUTPUT_DIR],
            readable=[
                workdir,
                *program_roots(self._python),
                self._driver.resolve(),
                *([self._source.resolve()] if self._source is not None else []),
                *([clone.resolve()] if clone is not None else []),
            ],
        )

    def _child_env(self, root: Path, key: str, clone: Path | None = None) -> dict[str, str]:
        home = root / "home"
        return {
            # First on the import path, so the clone's modules are the ones that load.
            **({"PYTHONPATH": str(clone)} if clone is not None else {}),
            "HOME": str(home),
            "HERMES_HOME": str(home / ".hermes"),
            "TMPDIR": str(home / "tmp"),
            "PATH": f"{root / 'guard'}:/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            self._key_env: key,
        }

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        files = self._load(Path(variant.root))
        environ, key = self._key()
        if self._container:
            if case.container is None:
                raise TargetError(
                    "this target was set up to run inside a benchmark's container "
                    "(runs_in: container) and the case was staged without one",
                    usage=(),
                )
            return await self._run_in_container(variant, case, limits, files, case.container)
        return await self._on_host(variant, case, limits, files, key, environ, None)

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        """Mode ``interactive``: one case as a conversation with ``user``, on this machine."""
        if self._container:
            raise TargetError(
                "a conversation runs on this machine only: inside a container the driver has "
                "no channel to the simulated user",
                usage=(),
            )
        files = self._load(Path(variant.root))
        environ, key = self._key()
        return await self._on_host(variant, case, limits, files, key, environ, user)

    async def _on_host(
        self,
        variant: Variant,
        case: CaseInput,
        limits: Limits,
        files: HermesHome,
        key: str,
        environ: Mapping[str, str],
        simulated: UserSimulator | None,
    ) -> RunOutcome:
        if case.container is not None:
            raise TargetError(
                "the benchmark staged this case in a container: the hermes target runs "
                "there only when target_options.runs_in is container",
                usage=(),
            )
        workdir = Path(case.workdir).resolve()
        (workdir / OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
        confined = self._confined()
        clone = Path(variant.handle["source"]) if variant.handle.get("source") else None
        if clone is not None and not clone.is_dir():
            raise TargetError(
                f"the variant's clone of hermes's source is gone: {clone.name}", usage=()
            )
        ceiling = self._ceiling(limits)
        deadline_s, budget_s = deadlines(limits.timeout_s)
        secrets = environment_secrets(environ, also=(key,))
        talk: _Conversation | None = None
        if simulated is None:
            # Refused before anything is written: a thread that needs a second turn.
            task, user = task_text(case, DOCX_NOTE, who="hermes")
            trace = TraceWriter(trace_file(workdir), secrets)
        else:
            user = None
            trace = TraceWriter(trace_file(workdir), secrets)
            talk = _Conversation(TracedUser(simulated, trace), trace)
            try:
                opening = await talk.user.opening()
            except BaseException:
                trace.close()
                raise
            task = "\n\n".join((opening, DOCX_NOTE))
        root = self._root(variant, workdir)
        home = root / "home" / ".hermes"
        answer: list[str] = [] if talk is None else talk.parts
        records: dict[str, dict[str, Any]] = {}

        def prepare() -> Launch:
            self._lay_out(root, variant, files, task)
            trace.write(
                "run",
                {
                    "arm": variant.arm_id,
                    "case": case.case_id,
                    "trial": case.trial,
                    "fingerprint": files.fingerprint,
                    "model": self._model,
                    "toolsets": list(files.toolsets),
                    "max_turns": files.max_turns,
                    "reasoning_effort": files.reasoning_effort,
                    "budget_settings": dict(files.budget_settings),
                    **({"tool_text": _strings(sorted(files.tool_text))} if files.tool_text else {}),
                    "source": "variant" if clone is not None else "export",
                    "source_fingerprint": variant.handle.get("source_fingerprint", ""),
                    "source_checks": variant.handle.get("checks", ""),
                    "run_budget_s": round(budget_s, 3),
                    "deadline_s": round(deadline_s, 3),
                    "cost_ceiling_usd": ceiling,
                    "sandbox": "seatbelt" if confined else "none",
                    "system": files.soul,
                    "task": task,
                },
            )
            if user is not None:
                ScriptedUser(user, trace).opening()

            def watch() -> str:
                return over_ceiling(self._meter, ceiling, lambda: state_db_usage(home))

            return Launch(
                self._argv(root, workdir, budget_s, confined, clone, talk is not None),
                self._child_env(root, key, clone),
                self._line_reader(trace, answer, records, held=None if talk is None else talk.held),
                watch,
                answer=None if talk is None else talk.answer,
            )

        ran = await self._launch(
            root,
            trace,
            workdir=workdir,
            deadline_s=deadline_s,
            prepare=prepare,
            stored=lambda: state_db_usage(home),
        )
        try:
            if talk is not None:
                talk.flush()
            return self._conclude(
                trace,
                ran,
                files,
                answer,
                records,
                workdir,
                secrets,
                deadline_s,
                clone,
                talk.replies[-1] if talk is not None and talk.replies else "",
            )
        finally:
            trace.close()

    def _conclude(
        self,
        trace: TraceWriter,
        ran: Launched[tuple[UsageRow, ...]],
        files: HermesHome,
        answer: list[str],
        records: Mapping[str, dict[str, Any]],
        workdir: Path,
        secrets: Sequence[str],
        deadline_s: float,
        clone: Path | None,
        last_reply: str = "",
    ) -> RunOutcome:
        exit_, usage, tripped = ran.exit, ran.stored, ran.tripped
        reported = records.get("usage", {})
        source = "state.db" if usage else "stream" if reported else "none"
        if not usage and reported:
            usage = (
                UsageRow(
                    model=str(reported.get("model") or self._model),
                    input_tokens=_int(reported.get("input_tokens")),
                    output_tokens=_int(reported.get("output_tokens")),
                    cached_input_tokens=_int(reported.get("cache_read_tokens")),
                    cache_write_tokens=_int(reported.get("cache_write_tokens")),
                ),
            )
        totals = _totals(usage)
        per_call = _per_call(records.get("calls", {}).get("calls"), usage)
        beyond: dict[str, JsonValue] = {}
        if per_call:
            beyond = {
                key: _int(value) - _int(totals[key])
                for key, value in _totals(per_call).items()
                if _int(value) > _int(totals[key])
            }
            usage = per_call
        kept_files = collect(workdir, self._render_docx, secrets)
        written = kept_files.written
        result = records.get("result", {})
        facts = with_own_facts(
            self._stock_facts(
                trace.path,
                len(per_call) or _int(reported.get("api_calls")),
                usage,
                exit_.stopped,
            ),
            self._facts(records.get("budget", {}), files, written),
        )
        loaded = records.get("modules", {}).get("files")
        strays = (
            sorted(
                name
                for name, where in loaded.items()
                if not Path(str(where)).resolve().is_relative_to(clone.resolve())
            )
            if clone is not None and isinstance(loaded, dict)
            else []
        )
        ran_elsewhere = strays or (clone is not None and exit_.returncode == 0 and not loaded)
        # The guard first, then whether the variant's own source ran, then the rest.
        first = exit_error(exit_, tripped, deadline_s)
        if not tripped and ran_elsewhere:
            error = _source_error(strays)
        elif first is not None:
            error = first
        else:
            error = _reported_error(exit_, result)
        if exit_.stderr_tail and (error or exit_.returncode):
            trace.write("stderr", {"tail": list(exit_.stderr_tail)})
        trace.write(
            "outcome",
            {
                "stop": stop_word(exit_),
                "error": error,
                "returncode": exit_.returncode,
                "api_calls": _int(reported.get("api_calls")),
                "turn_exit_reason": str(reported.get("turn_exit_reason") or ""),
                "usage": [row.model_dump(mode="json") for row in usage],
                "usage_source": source,
                "usage_rows": "per_call" if per_call else "per_run",
                # Tokens the driver saw on responses that hermes's store did not count.
                "tokens_beyond_store": beyond,
                "reported_totals": {key: _int(reported.get(key)) for key in totals},
                "usage_agrees": bool(reported)
                and all(_int(reported.get(key)) == value for key, value in totals.items()),
                "cost_usd": self._meter.cost(usage),
                "hermes_estimated_cost_usd": reported.get("estimated_cost_usd"),
                "facts": facts,
                "deliverables": list(written),
                "converted_to_docx": _strings(kept_files.converted),
                "scrubbed": _strings(kept_files.scrubbed),
                "guard_tripped": _strings(tripped),
                "home_removed": ran.removed,
            },
        )
        if error:
            raise TargetError(error, usage=failed_usage(usage))
        return RunOutcome(
            output="".join(answer).strip()
            or last_reply
            or str(records.get("result", {}).get("text", "")),
            artifacts=written,
            usage=usage,
            trace_path=str(trace.path),
            facts=facts,
        )

    def _set_up_container(
        self, docker: Docker, container: str, files: HermesHome, task: str, source: Path
    ) -> None:
        """Copy the run's files and the variant's hermes source into the container."""
        if not docker.run(runtime_check_command(container), timeout_s=_SETUP_STEP_S).ok:
            raise TargetError(
                f"the container has no hermes runtime at {RUNTIME_DIR}: build the runtime "
                "volume and name it in the benchmark's volumes, as the hermes target's "
                "notes say",
                usage=(),
            )
        laid = docker.run(
            unpack_command(container, RUN_DIR),
            timeout_s=_SETUP_STEP_S,
            stdin=run_files(
                files.soul_text + "\n",
                self._config_text(files),
                task,
                self._driver,
                files.tool_text_json,
            ),
        )
        if not laid.ok:
            raise TargetError(
                f"the run's files could not be copied in: {laid.tail[:300]}", usage=()
            )
        copied = docker.stream_in(
            unpack_command(container, SOURCE_IN),
            source,
            exclude=SOURCE_EXCLUDE,
            timeout_s=_SOURCE_COPY_S,
        )
        if not copied.ok:
            raise TargetError(
                f"hermes's source could not be copied in: {copied.tail[:300]}", usage=()
            )

    async def _run_in_container(
        self,
        variant: Variant,
        case: CaseInput,
        limits: Limits,
        files: HermesHome,
        environment: Environment,
    ) -> RunOutcome:
        """One turn inside the benchmark's container (`container.py`). The run ends at the
        time the benchmark gives an agent; a run that is cut off there is still returned,
        with what it spent, so that the benchmark marks the state it left."""
        environ, key = self._key()
        clone = Path(variant.handle["source"]) if variant.handle.get("source") else None
        source = clone if clone is not None else self._export()
        if not source.is_dir():
            raise TargetError(f"the variant's hermes source is gone: {source.name}", usage=())
        container = environment.container
        workdir = Path(case.workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        ceiling = self._ceiling(limits)
        deadline_s, budget_s = deadlines(limits.timeout_s)
        if environment.agent_timeout_s is not None:
            deadline_s = min(deadline_s, environment.agent_timeout_s)
            budget_s = run_budget(deadline_s)
        task, user = task_text(case, who="hermes")
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(trace_file(workdir), secrets)
        docker = Docker(environ)
        answer: list[str] = []
        records: dict[str, dict[str, Any]] = {}
        live: list[UsageRow] = []
        exit_: ChildExit | None = None
        setup_s = 0.0
        try:
            trace.write(
                "run",
                {
                    "arm": variant.arm_id,
                    "case": case.case_id,
                    "trial": case.trial,
                    "fingerprint": files.fingerprint,
                    "model": self._model,
                    "toolsets": list(files.toolsets),
                    "max_turns": files.max_turns,
                    "reasoning_effort": files.reasoning_effort,
                    "budget_settings": dict(files.budget_settings),
                    **({"tool_text": _strings(sorted(files.tool_text))} if files.tool_text else {}),
                    "source": "variant" if clone is not None else "export",
                    "source_fingerprint": variant.handle.get("source_fingerprint", ""),
                    "source_checks": variant.handle.get("checks", ""),
                    "run_budget_s": round(budget_s, 3),
                    "deadline_s": round(deadline_s, 3),
                    "agent_timeout_s": environment.agent_timeout_s,
                    "cost_ceiling_usd": ceiling,
                    "sandbox": "container",
                    "container": container,
                    "container_workdir": environment.workdir,
                    "system": files.soul,
                    "task": task,
                },
            )
            if user is not None:
                ScriptedUser(user, trace).opening()
            began = time.monotonic()
            await asyncio.to_thread(self._set_up_container, docker, container, files, task, source)
            setup_s = round(time.monotonic() - began, 3)
            trace.write("setup", {"seconds": setup_s})

            def on_call(record: Mapping[str, Any]) -> None:
                live.append(call_row(self._model, record))

            def watch() -> str:
                return over_ceiling(self._meter, ceiling, lambda: live)

            exit_ = await run_child(
                driver_command(
                    container,
                    environment.workdir,
                    budget_s,
                    self._key_env,
                    tool_text=bool(files.tool_text),
                ),
                cwd=workdir,
                env=docker_environment(environ, self._key_env, key),
                timeout_s=deadline_s,
                on_line=self._line_reader(trace, answer, records, on_call),
                watch=watch,
                watch_every_s=self._watch_every_s,
            )
        finally:
            # Ending the Docker command does not end the process inside the container.
            docker.run(kill_command(container), timeout_s=_SETUP_STEP_S)
            if exit_ is None:
                trace.write("outcome", {"stop": "cancelled"})
                trace.close()
        error = ""
        try:
            reported = records.get("usage", {})
            calls = records.get("calls", {}).get("calls")
            usage = (
                tuple(call_row(self._model, call) for call in calls if isinstance(call, dict))
                if isinstance(calls, list)
                else tuple(live)
            )
            totals = _totals(usage)
            result = records.get("result", {})
            loaded = records.get("modules", {}).get("files")
            strays = (
                sorted(n for n, where in loaded.items() if not str(where).startswith(SOURCE_IN))
                if isinstance(loaded, dict)
                else []
            )
            facts = with_own_facts(
                self._stock_facts(
                    trace.path,
                    len(usage) if isinstance(calls, list) else _int(reported.get("api_calls")),
                    usage,
                    exit_.stopped,
                ),
                {
                    **budget_facts(records.get("budget", {}), files.max_turns),
                    "agent_timed_out": exit_.timed_out,
                    # Read by the driver inside the container, where the files are.
                    "deliverable_written": bool(records.get("deliverables", {}).get("files")),
                },
            )
            if strays or (exit_.returncode == 0 and not loaded):
                error = _source_error(strays)
            elif exit_.timed_out or exit_.stopped:
                # In a container the benchmark marks the state a cut-off run left.
                error = ""
            else:
                error = _reported_error(exit_, result)
            if exit_.stderr_tail and (error or exit_.returncode):
                trace.write("stderr", {"tail": list(exit_.stderr_tail)})
            trace.write(
                "outcome",
                {
                    "stop": stop_word(exit_),
                    "error": error,
                    "returncode": exit_.returncode,
                    "api_calls": _int(reported.get("api_calls")),
                    "turn_exit_reason": str(reported.get("turn_exit_reason") or ""),
                    "usage": [row.model_dump(mode="json") for row in usage],
                    "usage_source": "calls" if isinstance(calls, list) else "live calls",
                    "usage_rows": "per_call",
                    "reported_totals": {name: _int(reported.get(name)) for name in totals},
                    "usage_agrees": bool(reported)
                    and all(
                        _int(value) >= _int(reported.get(name)) for name, value in totals.items()
                    ),
                    "cost_usd": self._meter.cost(usage),
                    "hermes_estimated_cost_usd": reported.get("estimated_cost_usd"),
                    "facts": facts,
                    "setup_s": setup_s,
                },
            )
        finally:
            trace.close()
        if error:
            raise TargetError(error, usage=failed_usage(usage))
        return RunOutcome(
            output="".join(answer).strip() or str(records.get("result", {}).get("text", "")),
            usage=usage,
            trace_path=str(trace.path),
            facts=facts,
        )

    @staticmethod
    def _line_reader(
        trace: TraceWriter,
        answer: list[str],
        records: dict[str, dict[str, Any]],
        on_call: Callable[[Mapping[str, Any]], None] | None = None,
        held: list[dict[str, Any]] | None = None,
    ) -> Callable[[str], None]:
        """Reads the driver's output a line at a time: every record goes to the trace, the
        answer's pieces are joined, and the closing records are kept by kind. ``held``, in a
        conversation: each ``tool_use`` waits there until the next record, so a call that
        waits on an approval is written around it (`_Conversation`); a ``user_request`` is
        left to the conversation."""

        def on_line(line: str) -> None:
            try:
                record = json.loads(line)
            except ValueError:
                record = None
            if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                if line.strip():
                    trace.write("stdout", {"text": line})
                return
            kind = record.pop("type")
            record.pop("timestamp", None)
            if kind == "user_request":
                return
            if held:
                for call in held:
                    trace.write("tool_use", call)
                held.clear()
            if kind == "text":
                answer.append(str(record.get("text", "")))
                return
            if answer and kind in ("tool_use", "result"):
                trace.write("text", {"text": "".join(answer)})
                if kind == "tool_use":
                    answer.clear()
            if kind in ("result", "usage", "budget", "modules", "calls", "deliverables"):
                records[kind] = record
            if kind == "call" and on_call is not None:
                on_call(record)
            mapped = _INTERACTION_TOOLS.get(str(record.get("name"))) if kind == "tool_use" else None
            if mapped == "ask":
                trace.write("ask", {"text": json.dumps(record.get("input"), ensure_ascii=False)})
            elif mapped == "plan":
                trace.write("plan", {"steps": record.get("input")})
            if held is not None and kind == "tool_use":
                held.append(record)
                return
            trace.write(kind, record)

        return on_line

    @staticmethod
    def _facts(
        budget: Mapping[str, Any], files: HermesHome, written: Sequence[str]
    ) -> dict[str, JsonValue]:
        """The run's observed facts: the driver's reading of the iteration budget, and whether
        a deliverable file exists. A driver that said nothing leaves the budget facts out."""
        return {"deliverable_written": bool(written), **budget_facts(budget, files.max_turns)}
