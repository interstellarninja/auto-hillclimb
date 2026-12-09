"""`HermesTarget`: one case, run by the hermes agent in a throwaway home.

    build      the parent's surface files with the arm's changes applied, read and checked
               (`surface.py`). No secret is ever in a variant. An arm that changes hermes
               source gets a copy-on-write clone of the export with its files laid over,
               and hermes's own tests are run against the clone; a failing run refuses the
               arm (`source.py`).
    run_case   a fresh root outside the run directory, owner-only:
                   <root>/home/.hermes/   SOUL.md and config.yaml, copied from the variant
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
    trace      every record of the run as one JSON line in ``<cell>/trace.jsonl``, with the
               value of any credential replaced before it is written
    facts      what became of the iteration budget, read from the agent's own counters and
               transcript by the driver, and whether a deliverable file exists: in the
               trace's ``outcome`` record and in `RunOutcome.facts`
    afterwards the child's whole session is killed and the root is deleted, whatever happened

The key is read from this process's environment and handed to the child's environment. It is
never written to the home, the case folder, the trace or the variant.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import JsonValue

from auto_hillclimb.adapters.common.docker import Docker
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.trace import (
    REDACTED,
    TRACE_FILE,
    TraceWriter,
    environment_secrets,
    read_trace,
    trajectory_facts,
)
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
from auto_hillclimb.adapters.targets.hermes.process import (
    SANDBOX_EXEC,
    ChildExit,
    run_child,
    seatbelt_available,
    seatbelt_profile,
    write_guard,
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
from auto_hillclimb.adapters.targets.hermes.surface import SURFACE_FILES, HermesHome, load_home
from auto_hillclimb.adapters.targets.hermes.usage import budget_facts, call_row
from auto_hillclimb.adapters.targets.hermes.usage import count as _int
from auto_hillclimb.adapters.targets.hermes.usage import per_call as _per_call
from auto_hillclimb.adapters.targets.hermes.usage import totals as _totals
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Environment,
    Limits,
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
OUTPUT_DIR: Final = "output"
#: Where the markdown behind a rendered ``.docx`` is kept: beside ``output/``, never in it.
SOURCES_DIR: Final = "sources"
KEY_ENV: Final = "ANTHROPIC_API_KEY"
ROOT_PREFIX: Final = "ahc-hermes-"
#: Beside the run directory's ``variants/``: one clone of the export per source arm.
SOURCE_CLONES_DIR: Final = "hermes-sources"
Sandbox = Literal["auto", "seatbelt", "none"]

_MIN_SECRET_CHARS: Final = 8
#: hermes ends its own turn this long before the adapter would kill it, so a slow run still
#: reports its tokens; the adapter's kill comes this long before the engine's timeout.
_BUDGET_MARGIN: Final = 0.1
_BUDGET_MARGIN_MAX_S: Final = 60.0
_KILL_MARGIN_S: Final = 5.0
_ZIP_MAGIC: Final = b"PK\x03\x04"
_SETUP_STEP_S: Final = 60.0
_SOURCE_COPY_S: Final = 300.0

_DOCX_NOTE: Final = (
    "Your file tools write text only. For a deliverable whose name ends in .docx, write its "
    "whole content as Markdown to that same path with .md added (for example "
    "output/report.docx.md). It is converted to a Word document when you finish; do not try "
    "to write the .docx itself."
)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def sweep_stale_roots(parent: Path) -> list[str]:
    """Delete the roots an earlier process of this adapter left when it was killed: the ones
    named for a process that no longer exists. Returns their names."""
    removed: list[str] = []
    for path in parent.glob(f"{ROOT_PREFIX}*"):
        owner = path.name[len(ROOT_PREFIX) :].split("-", 1)[0]
        if path.is_dir() and not path.is_symlink() and owner.isdigit() and not _alive(int(owner)):
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path.name)
    return removed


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


class HermesTarget:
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
        key_env: str = KEY_ENV,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        watch_every_s: float = 5.0,
        test_python: Path | None = None,
        source_tests: Sequence[str] = (),
        reference_files: Sequence[str] = (),
        source_tests_timeout_s: float = 900.0,
        container: bool = False,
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
            key_env: The environment variable that holds the provider key.
            environ: Where the key is read from; None is this process's environment.
            temp_parent: Where the throwaway roots are made; None is the system temp folder.
            test_python: The interpreter hermes's own tests run under, for arms that change
                hermes source.
            source_tests: The hermes test files every source arm must keep passing.
            reference_files: Hermes files copied into the variant for a proposer to read.
            container: The agent runs inside the container a benchmark stages each case in
                (`CaseInput.environment`) and never on this machine. Only then may a
                variant enable the ``terminal`` toolset.
        """
        self._surface = surface
        self._meter = meter
        self._model = model
        self._python = python
        self._render_docx = render_docx
        self._source = source
        self._driver = driver
        self._sandbox: Sandbox = sandbox
        self._max_agent_cost_usd = max_agent_cost_usd
        self._key_env = key_env
        self._environ = environ
        self._temp_parent = temp_parent
        self._watch_every_s = watch_every_s
        self._test_python = test_python
        self._source_tests = tuple(source_tests)
        self._reference_files = tuple(reference_files)
        self._source_tests_timeout_s = source_tests_timeout_s
        self._container = container

    def surface(self) -> Surface:
        return self._surface

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(base, dest, symlinks=True)
        for change in arm.files:
            path = dest / change.path
            if change.content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(change.content, "utf-8")
        sources = source_includes(self._surface.include)
        fresh = not (dest / SOURCE_DIR).exists() and not (dest / REFERENCE_DIR).exists()
        if (sources or self._reference_files) and fresh:
            materialise(self._export(), dest, sources, self._reference_files)
            for change in arm.files:
                if change.content is not None:
                    (dest / change.path).write_text(change.content, "utf-8")
        try:
            home = load_home(dest, model=self._model, container=self._container)
        except TargetError as exc:
            if arm.kind == "base":
                raise
            # A home the arm made that says more than a variant may: refused, never run.
            raise ArmRefused(str(exc)) from exc
        handle = {"fingerprint": home.fingerprint}
        changed = changed_source(dest, self._export(), sources) if sources else {}
        if changed:
            clone = dest.resolve().parent.parent / SOURCE_CLONES_DIR / dest.name
            handle["checks"] = await self._check_source(clone, changed)
            handle["source"] = str(clone)
            handle["source_fingerprint"] = source_fingerprint(changed)
        return Variant(arm_id=arm.id, root=str(dest), handle=handle)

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
            temp_parent=(self._temp_parent or Path(tempfile.gettempdir())).resolve(),
            root_prefix=ROOT_PREFIX,
            confined=self._confined(),
            timeout_s=self._source_tests_timeout_s,
        )
        if not check.passed:
            raise ArmRefused(f"{check.text}; the end of the run:\n{check.tail}")
        return check.text

    def _ceiling(self, limits: Limits) -> float | None:
        ceilings = [c for c in (limits.max_cost_usd, self._max_agent_cost_usd) if c is not None]
        return min(ceilings) if ceilings else None

    def _confined(self) -> bool:
        if self._sandbox == "none":
            return False
        if seatbelt_available():
            return True
        if self._sandbox == "seatbelt":
            raise TargetError(f"the sandbox was asked for and {SANDBOX_EXEC} is not here")
        return False

    def _make_root(self, variant: Variant, workdir: Path) -> Path:
        parent = (self._temp_parent or Path(tempfile.gettempdir())).resolve()
        for inside in (Path(variant.root).resolve().parent.parent, workdir):
            if parent.is_relative_to(inside):
                raise TargetError(
                    f"the throwaway home would be inside {inside}: it must be outside the run "
                    "directory, because it sits beside the key's process"
                )
        sweep_stale_roots(parent)
        root = Path(tempfile.mkdtemp(prefix=f"{ROOT_PREFIX}{os.getpid()}-", dir=parent))
        root.chmod(0o700)
        return root

    @staticmethod
    def _lay_out(root: Path, variant: Variant, task: str) -> Path:
        home = root / "home" / ".hermes"
        home.mkdir(parents=True)
        (root / "home" / "tmp").mkdir()
        for name in SURFACE_FILES:
            shutil.copyfile(Path(variant.root) / name, home / name)
        (root / "task.txt").write_text(task, "utf-8")
        return home

    def _command(
        self, root: Path, workdir: Path, budget_s: float, confined: bool, clone: Path | None = None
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
        ]
        if not confined:
            return argv
        python = Path(os.path.abspath(self._python))
        readable = [
            workdir,
            python.parent.parent,
            Path(os.path.realpath(python)).parent.parent,
            self._driver.resolve(),
            *([self._source.resolve()] if self._source is not None else []),
            *([clone.resolve()] if clone is not None else []),
        ]
        profile = root / "profile.sb"
        profile.write_text(
            seatbelt_profile(
                writable=[root, workdir / OUTPUT_DIR],
                readable=[path for path in readable if path.exists()],
            ),
            "utf-8",
        )
        return [SANDBOX_EXEC, "-f", str(profile), *argv]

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

    def _finish_deliverables(self, workdir: Path) -> list[str]:
        """Render each markdown deliverable that stands for a ``.docx``; returns their names."""
        output = workdir / OUTPUT_DIR
        converted: list[str] = []
        if not output.is_dir():
            return converted
        for path in sorted(p for p in output.rglob("*") if p.is_file() and not p.is_symlink()):
            name = path.name.lower()
            if name.endswith(".docx.md"):
                target = path.with_name(path.name[: -len(".md")])
            elif name.endswith(".docx") and path.read_bytes()[:4] != _ZIP_MAGIC:
                target = path
            else:
                continue
            markdown = path.read_text("utf-8", "replace")
            kept = workdir / SOURCES_DIR / (target.relative_to(output).as_posix() + ".md")
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(markdown, "utf-8")
            path.unlink()
            self._render_docx(markdown, target)
            converted.append(target.relative_to(workdir).as_posix())
        return converted

    @staticmethod
    def _scrub(workdir: Path, secrets: Sequence[str]) -> list[str]:
        """Replace a credential's value in anything the run wrote; returns the files changed."""
        changed: list[str] = []
        for folder in (workdir / OUTPUT_DIR, workdir / SOURCES_DIR):
            for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
                body = path.read_bytes()
                clean = body
                for secret in secrets:
                    clean = clean.replace(secret.encode("utf-8"), REDACTED.encode("utf-8"))
                if clean != body:
                    path.write_bytes(clean)
                    changed.append(path.relative_to(workdir).as_posix())
        return changed

    @staticmethod
    def _written(workdir: Path) -> tuple[str, ...]:
        output = workdir / OUTPUT_DIR
        if not output.is_dir():
            return ()
        return tuple(
            sorted(p.relative_to(workdir).as_posix() for p in output.rglob("*") if p.is_file())
        )

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        files: HermesHome = load_home(
            Path(variant.root), model=self._model, container=self._container
        )
        environ = os.environ if self._environ is None else self._environ
        key = environ.get(self._key_env, "")
        if len(key) < _MIN_SECRET_CHARS:
            raise TargetError(
                f"{self._key_env} is not set: the hermes agent has no provider key", usage=()
            )
        if self._container:
            if case.environment is None:
                raise TargetError(
                    "this target was set up to run inside a benchmark's container "
                    "(runs_in: container) and the case was staged without one",
                    usage=(),
                )
            return await self._run_in_container(variant, case, limits, files, case.environment)
        if case.environment is not None:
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
        deadline_s = max(limits.timeout_s - _KILL_MARGIN_S, 1.0)
        budget_s = deadline_s - min(deadline_s * _BUDGET_MARGIN, _BUDGET_MARGIN_MAX_S)
        task = "\n\n".join(part for part in (case.prompt, case.context, _DOCX_NOTE) if part)
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(workdir / TRACE_FILE, secrets)
        root = self._make_root(variant, workdir)
        answer: list[str] = []
        records: dict[str, dict[str, Any]] = {}
        usage: tuple[UsageRow, ...] = ()
        tripped: list[str] = []
        exit_: ChildExit | None = None
        error = ""
        try:
            home = self._lay_out(root, variant, task)
            guard_log = write_guard(root / "guard")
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

            def over_ceiling() -> str:
                if ceiling is None:
                    return ""
                spent = self._meter.cost(state_db_usage(home))
                return f"cost_ceiling: {spent:.4f} of {ceiling:.4f} USD" if spent > ceiling else ""

            exit_ = await run_child(
                self._command(root, workdir, budget_s, confined, clone),
                cwd=workdir,
                env=self._child_env(root, key, clone),
                timeout_s=deadline_s,
                on_line=self._line_reader(trace, answer, records),
                watch=over_ceiling,
                watch_every_s=self._watch_every_s,
                marker=str(root),
            )
            usage = state_db_usage(home)
            if guard_log.is_file():
                tripped = guard_log.read_text("utf-8", "replace").splitlines()
        finally:
            shutil.rmtree(root, ignore_errors=True)
            if exit_ is None:
                trace.write("outcome", {"stop": "cancelled", "home_removed": not root.exists()})
                trace.close()
        try:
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
            converted = self._finish_deliverables(workdir)
            scrubbed = self._scrub(workdir, secrets)
            written = self._written(workdir)
            result = records.get("result", {})
            facts = {
                **trajectory_facts(read_trace(trace.path)),
                **self._facts(records.get("budget", {}), files, written),
            }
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
            if tripped:
                error = f"the agent's process tried to run: {'; '.join(tripped)[:300]}"
            elif strays or (clone is not None and exit_.returncode == 0 and not loaded):
                error = "the variant's source was not what ran: " + (
                    ", ".join(strays) or "the driver did not say which modules it loaded"
                )
            elif exit_.timed_out:
                error = f"killed at its deadline of {deadline_s:g}s"
            elif exit_.stopped:
                error = ""
            elif not result:
                error = f"hermes ended (status {exit_.returncode}) without a result record"
            elif result.get("error") or result.get("exit_code"):
                error = f"hermes reported: {str(result.get('error') or 'a failed turn')[:300]}"
            if exit_.stderr_tail and (error or exit_.returncode):
                trace.write("stderr", {"tail": list(exit_.stderr_tail)})
            trace.write(
                "outcome",
                {
                    "stop": exit_.stopped or ("timeout" if exit_.timed_out else "ended"),
                    "error": error,
                    "returncode": exit_.returncode,
                    "api_calls": _int(reported.get("api_calls")),
                    "turn_exit_reason": str(reported.get("turn_exit_reason") or ""),
                    "usage": [row.model_dump(mode="json") for row in usage],
                    "usage_source": source,
                    # ``per_call``: one row per model call, so a model priced by the length
                    # of each prompt is priced call by call. ``per_model``: the totals only.
                    "usage_rows": "per_call" if per_call else "per_model",
                    # Tokens the driver saw on responses that hermes's store did not count.
                    "tokens_beyond_store": beyond,
                    "reported_totals": {key: _int(reported.get(key)) for key in totals},
                    "usage_agrees": bool(reported)
                    and all(_int(reported.get(key)) == value for key, value in totals.items()),
                    "cost_usd": self._meter.cost(usage),
                    "hermes_estimated_cost_usd": reported.get("estimated_cost_usd"),
                    "facts": facts,
                    "deliverables": list(written),
                    "converted_to_docx": _strings(converted),
                    "scrubbed": _strings(scrubbed),
                    "guard_tripped": _strings(tripped),
                    "home_removed": not root.exists(),
                },
            )
        finally:
            trace.close()
        if error:
            raise TargetError(error)
        return RunOutcome(
            output="".join(answer).strip() or str(records.get("result", {}).get("text", "")),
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
                "notes say"
            )
        laid = docker.run(
            unpack_command(container, RUN_DIR),
            timeout_s=_SETUP_STEP_S,
            stdin=run_files(files.soul + "\n", files.config_text, task, self._driver),
        )
        if not laid.ok:
            raise TargetError(f"the run's files could not be copied in: {laid.tail[:300]}")
        copied = docker.stream_in(
            unpack_command(container, SOURCE_IN),
            source,
            exclude=SOURCE_EXCLUDE,
            timeout_s=_SOURCE_COPY_S,
        )
        if not copied.ok:
            raise TargetError(f"hermes's source could not be copied in: {copied.tail[:300]}")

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
        environ = os.environ if self._environ is None else self._environ
        key = environ.get(self._key_env, "")
        clone = Path(variant.handle["source"]) if variant.handle.get("source") else None
        source = clone if clone is not None else self._export()
        if not source.is_dir():
            raise TargetError(f"the variant's hermes source is gone: {source.name}")
        container = environment.container
        workdir = Path(case.workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        ceiling = self._ceiling(limits)
        deadline_s = max(limits.timeout_s - _KILL_MARGIN_S, 1.0)
        if environment.agent_timeout_s is not None:
            deadline_s = min(deadline_s, environment.agent_timeout_s)
        budget_s = deadline_s - min(deadline_s * _BUDGET_MARGIN, _BUDGET_MARGIN_MAX_S)
        task = "\n\n".join(part for part in (case.prompt, case.context) if part)
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(workdir / TRACE_FILE, secrets)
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
            began = time.monotonic()
            await asyncio.to_thread(self._set_up_container, docker, container, files, task, source)
            setup_s = round(time.monotonic() - began, 3)
            trace.write("setup", {"seconds": setup_s})

            def on_call(record: Mapping[str, Any]) -> None:
                live.append(call_row(self._model, record))

            def over_ceiling() -> str:
                if ceiling is None:
                    return ""
                spent = self._meter.cost(live)
                return f"cost_ceiling: {spent:.4f} of {ceiling:.4f} USD" if spent > ceiling else ""

            exit_ = await run_child(
                driver_command(container, environment.workdir, budget_s, self._key_env),
                cwd=workdir,
                env=docker_environment(environ, self._key_env, key),
                timeout_s=deadline_s,
                on_line=self._line_reader(trace, answer, records, on_call),
                watch=over_ceiling,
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
            facts: dict[str, JsonValue] = {
                **trajectory_facts(read_trace(trace.path)),
                **budget_facts(records.get("budget", {}), files.max_turns),
                "agent_timed_out": exit_.timed_out,
                "model_calls": len(usage),
            }
            if strays or (exit_.returncode == 0 and not loaded):
                error = "the variant's source was not what ran: " + (
                    ", ".join(strays) or "the driver did not say which modules it loaded"
                )
            elif exit_.timed_out or exit_.stopped:
                error = ""
            elif not result:
                error = f"hermes ended (status {exit_.returncode}) without a result record"
            elif result.get("error") or result.get("exit_code"):
                error = f"hermes reported: {str(result.get('error') or 'a failed turn')[:300]}"
            if exit_.stderr_tail and (error or exit_.returncode):
                trace.write("stderr", {"tail": list(exit_.stderr_tail)})
            trace.write(
                "outcome",
                {
                    "stop": exit_.stopped or ("timeout" if exit_.timed_out else "ended"),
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
            raise TargetError(error)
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
    ) -> Callable[[str], None]:
        """Reads the driver's output a line at a time: every record goes to the trace, the
        answer's pieces are joined, and the closing records are kept by kind."""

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
            if kind == "text":
                answer.append(str(record.get("text", "")))
                return
            if answer and kind in ("tool_use", "result"):
                trace.write("text", {"text": "".join(answer)})
                if kind == "tool_use":
                    answer.clear()
            if kind in ("result", "usage", "budget", "modules", "calls"):
                records[kind] = record
            if kind == "call" and on_call is not None:
                on_call(record)
            trace.write(kind, record)

        return on_line

    @staticmethod
    def _facts(
        budget: Mapping[str, Any], files: HermesHome, written: Sequence[str]
    ) -> dict[str, JsonValue]:
        """The run's observed facts: the driver's reading of the iteration budget, and whether
        a deliverable file exists. A driver that said nothing leaves the budget facts out."""
        return {"deliverable_written": bool(written), **budget_facts(budget, files.max_turns)}

    async def close(self, variant: Variant) -> None:
        with contextlib.suppress(OSError):
            sweep_stale_roots((self._temp_parent or Path(tempfile.gettempdir())).resolve())
