"""`NibTarget`: one case, run by ``nib --json --yolo`` in a throwaway home.

    build      the parent's surface files with the arm's changes applied, read and checked
               (`surface.py`); an arm that changes ``model`` or ``base_url`` is refused (the
               declaration's). nib is a static binary: nothing else to copy or release.
    run_case   a fresh root outside the run directory:
                   <root>/home/nib/config.yaml   the variant's, with model and base_url written
                   <root>/home/tmp/              the child's temp folder
                   <root>/guard/                 the guard scripts
               then one child, ``nib --json --yolo``, with that home, the case folder as its
               working directory, ``instructions.md`` + the task on stdin, and the key in its
               environment only (``API_KEY``). Reply, tool calls and the token total are read
               from nib's JSON Lines (`usage.py`).
    usage      one row per run (nib reports one total); a ``localai`` model is priced at $0
               in the climb's meter (`check_model`), a hosted one through its table.

Where it runs. ``--yolo`` lets nib's tools (shell, file edits) act without asking, so a run is
held in or refused:
    macOS      under ``sandbox-exec`` (`confine`): it writes only its throwaway root and the
               case folder, and reaches this machine's loopback only, so ``base_url`` must be
               a loopback address (a LocalAI on another machine: forward its port here).
    elsewhere  inside a container (`in_container`: Docker, Podman, Kubernetes, LXC), whose
               boundary is the confinement; outside one the target is refused when the climb
               is declared (`refusal`), and a run that gets this far anyway fails.
There is no unconfined mode.

Limits: workflow mode only; no container cases of a benchmark; no skills, plugins or memory.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import ClassVar, Final
from urllib.parse import urlsplit

from auto_hillclimb.adapters.common.process import (
    confine,
    deadlines,
    exit_error,
    program_roots,
    stop_word,
)
from auto_hillclimb.adapters.common.process_target import Launch, Launched, ProcessTarget
from auto_hillclimb.adapters.common.providers import Provider
from auto_hillclimb.adapters.common.trace import (
    TraceWriter,
    environment_secrets,
    read_trace,
    trace_file,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.adapters.common.usage import failed_usage, totals
from auto_hillclimb.adapters.targets.nib.surface import (
    COMPONENTS,
    CONFIG_FILE,
    NibHome,
    declared_config,
    load_home,
)
from auto_hillclimb.adapters.targets.nib.usage import StreamReader
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import (
    CaseInput,
    Component,
    Limits,
    RunOutcome,
    Surface,
    Variant,
)

__all__ = ["ROOT_PREFIX", "NibTarget", "in_container"]

ROOT_PREFIX: Final = "ahc-nib-"
_MAX_TASK_BYTES: Final = 1_000_000
_LOOPBACK: Final = ("localhost", "127.0.0.1", "::1")
#: Words a container runtime leaves in ``/proc/1/cgroup``.
_CONTAINER_CGROUPS: Final = ("docker", "kubepods", "containerd", "libpod", "lxc", "crio")


def in_container(root: Path = Path("/"), environ: Mapping[str, str] | None = None) -> bool:
    """Whether this process runs inside a container: a runtime's marker file, the
    ``container`` variable podman and systemd-nspawn set, or its name in PID 1's cgroup."""
    env = os.environ if environ is None else environ
    if (root / ".dockerenv").exists() or (root / "run" / ".containerenv").exists():
        return True
    if env.get("container"):
        return True
    try:
        cgroup = (root / "proc" / "1" / "cgroup").read_text("utf-8", "replace")
    except OSError:
        return False
    return any(word in cgroup for word in _CONTAINER_CGROUPS)


def _loopback(base_url: str) -> bool:
    return (urlsplit(base_url).hostname or "") in _LOOPBACK


class NibTarget(ProcessTarget[NibHome]):
    WHO: ClassVar[str] = "nib"
    ROOT_PREFIX: ClassVar[str] = ROOT_PREFIX

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        base_url: str,
        command: str,
        provider: Provider = "localai",
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        max_agent_cost_usd: float | None = None,
        watch_every_s: float = 2.0,
        container: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(
            surface,
            meter,
            model=model,
            sandbox="auto",
            max_agent_cost_usd=max_agent_cost_usd,
            provider=provider,
            key_env=key_env,
            environ=environ,
            temp_parent=temp_parent,
            watch_every_s=watch_every_s,
        )
        self._base_url = base_url
        self._command = command
        # looked up at the call, so a test may replace `in_container` for the whole module
        self._in_container = container or (lambda: in_container())

    def refusal(self) -> str | None:
        """Why a run cannot be held in, or None. Checked when the climb is declared and again
        before each run, so nib's ``--yolo`` tools never act unconfined."""
        if self._confined():
            if not _loopback(self._base_url):
                return (
                    f"nib runs under the macOS sandbox, which reaches this machine only: "
                    f"base_url {self._base_url} is not loopback (forward the server's port to "
                    "localhost, or run inside a container)"
                )
            return None
        if self._in_container():
            return None
        return (
            "nib runs with --yolo, so its tools act without asking: it is run under the macOS "
            "sandbox or inside a container, and this is neither (there is no unconfined mode)"
        )

    def confinement(self) -> str | None:
        if self.refusal() is not None:
            return None
        if self._confined():
            return super().confinement()
        return "inside a container: the container is the boundary, nothing narrower"

    def components(self) -> tuple[Component, ...]:
        return COMPONENTS

    def _load(self, root: Path) -> NibHome:
        return load_home(root)

    async def preflight(self, variant: Variant) -> None:
        self._load(Path(variant.root))
        if (why := self.refusal()) is not None:
            raise TargetError(why, usage=())
        program = shutil.which(self._command)
        if program is None or not os.access(program, os.X_OK):
            raise TargetError(f"the nib program is not here: {self._command}", usage=())

    def _lay_out(self, root: Path, files: NibHome) -> None:
        config = root / "home" / "nib"
        config.mkdir(parents=True)
        (root / "home" / "tmp").mkdir()
        (config / CONFIG_FILE).write_text(
            declared_config(files.config_text, self._model, self._base_url), "utf-8"
        )

    def _argv(self, root: Path, workdir: Path) -> list[str]:
        # By its full path: the child's PATH is its own (the guard folder and system folders),
        # and may not hold the folder nib is installed in.
        program = shutil.which(self._command) or self._command
        argv = [program, "--json", "--yolo"]
        if not self._confined():
            return argv
        return confine(
            argv,
            root,
            writable=[root, workdir],
            readable=[workdir, *program_roots(program)],
            network="loopback",
        )

    def _child_env(self, root: Path, key: str) -> dict[str, str]:
        home = root / "home"
        return {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home),
            "TMPDIR": str(home / "tmp"),
            "PATH": f"{root / 'guard'}:/usr/local/bin:/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
            "NIB_NO_SAVED_ENDPOINT": "1",
            "API_KEY": key,
        }

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        files = self._load(Path(variant.root))
        if (why := self.refusal()) is not None:
            raise TargetError(why, usage=())
        environ, key = self._key()
        if case.container is not None:
            raise TargetError("the nib target runs on this machine only in this build", usage=())
        task = "\n\n".join(p for p in (files.instructions, case.prompt, case.context) if p)
        if len(task.encode("utf-8")) > _MAX_TASK_BYTES:
            raise TargetError("the task is longer than the nib target sends", usage=())
        # nib reads one message per stdin line: the task goes in as one line.
        stdin = " ".join(task.splitlines())
        workdir = Path(case.workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        secrets = environment_secrets(environ, also=(key,))
        trace = TraceWriter(trace_file(workdir), secrets)
        deadline_s, _ = deadlines(limits.timeout_s)
        ceiling = self._ceiling(limits)
        root = self._root(variant, workdir)
        reader = StreamReader(trace, self._model)

        def prepare() -> Launch:
            self._lay_out(root, files)
            trace.write(
                "run",
                {
                    "arm": variant.arm_id,
                    "case": case.case_id,
                    "trial": case.trial,
                    "fingerprint": files.fingerprint,
                    "model": self._model,
                    "base_url": self._base_url,
                    "deadline_s": round(deadline_s, 3),
                    "cost_ceiling_usd": ceiling,
                    "task": task,
                },
            )

            def watch() -> str:
                over = (
                    reader.usage is not None
                    and ceiling is not None
                    and self._meter.cost([reader.usage]) > ceiling
                )
                return f"cost_ceiling: over {ceiling}" if over else ""

            return Launch(
                self._argv(root, workdir),
                self._child_env(root, key),
                reader,
                watch,
                stdin_text=stdin,
            )

        ran = await self._launch(
            root,
            trace,
            workdir=workdir,
            deadline_s=deadline_s,
            prepare=prepare,
            stored=lambda: None,
        )
        try:
            return self._conclude(trace, ran, reader, deadline_s)
        finally:
            trace.close()

    def _conclude(
        self, trace: TraceWriter, ran: Launched[None], reader: StreamReader, deadline_s: float
    ) -> RunOutcome:
        exit_ = ran.exit
        usage = (
            (reader.usage,)
            if reader.usage is not None
            and (reader.usage.input_tokens or reader.usage.output_tokens)
            else ()
        )
        error = exit_error(exit_, ran.tripped, deadline_s)
        if error is None:
            if reader.errors:
                error = f"nib reported: {reader.errors[-1]}"
            elif exit_.returncode:
                error = f"nib exited with status {exit_.returncode}"
            elif reader.response is None:
                error = "nib ended without a response"
        if exit_.stderr_tail and (error or exit_.returncode):
            trace.write("stderr", {"tail": list(exit_.stderr_tail)})
        facts = with_own_facts(
            trajectory_facts(read_trace(trace.path)),
            {"assistant_turns": reader.turns, "tool_calls": reader.tool_calls},
        )
        trace.write(
            "outcome",
            {
                "stop": stop_word(exit_),
                "error": error,
                "returncode": exit_.returncode,
                "usage": [row.model_dump(mode="json") for row in usage],
                "usage_source": "stream",
                "usage_rows": "per_run",
                "stream_totals": dict(totals(usage)),
                "cost_usd": self._meter.cost(usage),
                "facts": facts,
                "guard_tripped": list(ran.tripped),
                "home_removed": ran.removed,
            },
        )
        if error:
            raise TargetError(error, usage=failed_usage(usage))
        return RunOutcome(
            output=(reader.response or "").strip(),
            usage=usage,
            trace_path=str(trace.path),
            facts=facts,
        )
