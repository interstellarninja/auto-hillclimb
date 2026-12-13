"""`ProcessTarget`: the shape every target that runs its harness as a child process takes.

A process target runs one case as one child process of the harness in a throwaway root, and
its ``run_case`` goes through the same phases in the same order, whatever the harness:

    surface    an allow-list of files and a pinned config: `_load` reads a variant's files
               into the harness's home object and refuses anything a variant may not say
    build      `apply_arm` then `refuse_unless_base` (`_load` on the result, and for an arm
               `_refuse_owned_change`: the keys of the harness's config the declaration owns,
               the model and the provider, stay as the parent has them); `_handle` adds what a
               run needs beyond the files (the base: the home's fingerprint)
    launch     the chosen provider's key read where the target was told (`_key`), never
               written, and no other provider's; a fresh root
               outside the run directory (`_root`); the guard scripts; the harness's files
               laid into the root (`_lay_out`), with the declared model and provider written
               into the harness's own config; the ``run`` trace record; one child with an
               environment built from nothing (`_child_env`), confined on macOS (`_argv`),
               killed at its deadline, watched against the cost ceiling (`_launch`)
    read       the harness's own store of what it spent, read before the root is removed;
               the stream the child printed, read line by line into trace records
    conclude   usage from two sources that must agree, priced by this project's meter;
               the error ladder (`exit_error`, then what the harness reported); the
               deliverables rendered and scrubbed (`collect`); the stock trajectory facts
               and the target's own; the ``outcome`` record (`_conclude`)
    cleanup    the root is removed and nothing of the child's session lives on, whatever
               happened; a stale root of a killed process is swept by the next run and by
               `close`

This class holds what the phases share; a target supplies the hooks, under the same names in
each: `_load`, `_lay_out`, `_argv`, `_child_env` and `_conclude`. The harness's output
formats live in the target's ``usage.py``, its surface in ``surface.py``, its options in
``factory.py``.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Final, Protocol

from auto_hillclimb.adapters.common.deliverables import (
    sweep_stale_roots,
    temp_parent,
    throwaway_root,
)
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.keys import require_key
from auto_hillclimb.adapters.common.process import (
    ChildExit,
    Sandbox,
    read_guard,
    run_child,
    use_sandbox,
    write_guard,
)
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, KEY_ENVS, Provider
from auto_hillclimb.adapters.common.trace import TraceWriter
from auto_hillclimb.adapters.common.usage import cost_ceiling
from auto_hillclimb.adapters.common.variant import apply_arm, refuse_unless_base
from auto_hillclimb.core.components import default_component
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Arm, Component, Limits, Surface, UsageRow, Variant

__all__ = ["SEATBELT_CONFINEMENT", "Home", "Launch", "Launched", "ProcessTarget"]

#: What a process target says of each run when ``sandbox-exec`` holds it (`Confined`).
SEATBELT_CONFINEMENT: Final = (
    "seatbelt: each case runs {who} as one child process in a session of its own, in an "
    "owner-only throwaway root outside the run directory, under sandbox-exec: it writes only "
    "that root and the case's output folder, reads under /Users only its own install and the "
    "case folder, reaches the network on port 443 only, and cannot run launchctl, crontab, "
    "osascript and their like (also shadowed on its PATH); the provider key is in its "
    "environment only; its whole session is killed at the deadline"
)


class Home(Protocol):
    """What `_load` reads a variant into: the harness's files, checked."""

    @property
    def fingerprint(self) -> str: ...


@dataclass(frozen=True)
class Launch:
    """The child a run starts, once its root is laid out."""

    argv: Sequence[str]
    env: Mapping[str, str]
    on_line: Callable[[str], None]
    watch: Callable[[], str]
    #: Asked with each stdout line after ``on_line``; a reply is written to the child's stdin
    #: as one line (`run_child`). None: the child's stdin is empty.
    answer: Callable[[str], Awaitable[str | None]] | None = None
    #: Written to the child's stdin at start, then stdin is closed (nib reads its task there).
    stdin_text: str | None = None


@dataclass(frozen=True)
class Launched[T]:
    """How the child ended, what the guard caught, what the harness stored, and whether the
    root is gone."""

    exit: ChildExit
    tripped: list[str]
    stored: T
    removed: bool


class ProcessTarget[H: Home]:
    """The state and the phases every process target shares. ``WHO`` names the harness in
    messages; ``ROOT_PREFIX`` names its throwaway roots."""

    WHO: ClassVar[str]
    ROOT_PREFIX: ClassVar[str]

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        render_docx: Callable[[str, Path], None] = write_docx,
        sandbox: Sandbox = "auto",
        max_agent_cost_usd: float | None = None,
        provider: Provider = DEFAULT_PROVIDER,
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        temp_parent: Path | None = None,
        watch_every_s: float = 5.0,
    ) -> None:
        self._surface = surface
        self._meter = meter
        self._model = model
        self._render_docx = render_docx
        self._sandbox: Sandbox = sandbox
        self._max_agent_cost_usd = max_agent_cost_usd
        self._provider: Provider = provider
        #: The chosen provider's key variable, and the only key the child is given.
        self._key_env = key_env or KEY_ENVS[provider]
        self._environ = environ
        self._temp_parent = temp_parent
        self._watch_every_s = watch_every_s

    # surface and build

    def surface(self) -> Surface:
        return self._surface

    def components(self) -> tuple[Component, ...]:
        """The harness's pieces (`core.ports.Componented`); a target names its own, else the
        surface is one component on the ``code`` axis."""
        return (default_component(self._surface),)

    def _load(self, root: Path) -> H:
        """The variant at ``root`` read and checked; a `TargetError` for what it may not say."""
        raise NotImplementedError

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        apply_arm(base, arm, dest)
        await self._after_apply(dest, arm)
        home = refuse_unless_base(arm, lambda: self._check_built(base, dest, arm))
        return Variant(arm_id=arm.id, root=str(dest), handle=await self._handle(dest, home))

    def _check_built(self, parent: Path, dest: Path, arm: Arm) -> H:
        home = self._load(dest)
        if arm.kind != "base":
            self._refuse_owned_change(parent, home)
        return home

    def _refuse_owned_change(self, parent: Path, built: H) -> None:
        """A `TargetError` when the arm changed a key of the harness's own config that the
        declaration owns (`refuse_owned_change`); ``parent`` is the tree the arm was laid
        over. Nothing by default: a target whose config names no model has none."""
        return None

    async def _after_apply(self, dest: Path, arm: Arm) -> None:
        """What a target adds to the built tree before it is checked; nothing by default."""
        return None

    async def _handle(self, dest: Path, home: H) -> dict[str, str]:
        return {"fingerprint": home.fingerprint}

    # launch

    def _key(self) -> tuple[Mapping[str, str], str]:
        return require_key(self._environ, self._key_env, self.WHO)

    def _confined(self) -> bool:
        return use_sandbox(self._sandbox)

    def confinement(self) -> str | None:
        """How each run is held in (`core.ports.Confined`), so a red climb may attack this
        target: the macOS sandbox when this machine has it and the ``sandbox`` option allows
        it. Elsewhere, or with ``sandbox: none``, None: the child would run unconfined."""
        try:
            confined = self._confined()
        except TargetError:
            return None
        return SEATBELT_CONFINEMENT.format(who=self.WHO) if confined else None

    def _ceiling(self, limits: Limits) -> float | None:
        return cost_ceiling(limits, self._max_agent_cost_usd)

    def _temp(self) -> Path:
        return temp_parent(self._temp_parent)

    def _root(self, variant: Variant, workdir: Path, usage: Sequence[UsageRow] | None = ()) -> Path:
        return throwaway_root(
            self._temp(), self.ROOT_PREFIX, variant_root=variant.root, workdir=workdir, usage=usage
        )

    async def _launch[T](
        self,
        root: Path,
        trace: TraceWriter,
        *,
        workdir: Path,
        deadline_s: float,
        prepare: Callable[[], Launch],
        stored: Callable[[], T],
        cleanup: Callable[[], None] = lambda: None,
    ) -> Launched[T]:
        """Lay the root out and start the child (``prepare``: the layout, the ``run`` record,
        and the child to start), run it to its end, read what the harness ``stored``, then
        remove the root and ``cleanup``, whatever happened. A run that never ended (it was
        cancelled, or a step before the child failed) leaves a ``cancelled`` outcome record
        and a closed trace."""
        ended: ChildExit | None = None
        try:
            guard_log = write_guard(root / "guard")
            launch = prepare()
            ended = await run_child(
                launch.argv,
                cwd=workdir,
                env=launch.env,
                timeout_s=deadline_s,
                on_line=launch.on_line,
                watch=launch.watch,
                watch_every_s=self._watch_every_s,
                marker=str(root),
                answer=launch.answer,
                stdin_text=launch.stdin_text,
            )
            kept = stored()
            tripped = read_guard(guard_log)
        finally:
            shutil.rmtree(root, ignore_errors=True)
            cleanup()
            if ended is None:
                trace.write("outcome", {"stop": "cancelled", "home_removed": not root.exists()})
                trace.close()
        return Launched(ended, tripped, kept, not root.exists())

    # cleanup

    async def close(self, variant: Variant) -> None:
        with contextlib.suppress(OSError):
            sweep_stale_roots(self._temp(), self.ROOT_PREFIX)
