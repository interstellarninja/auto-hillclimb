"""The red and blue routes, as a kind of steering composes them around the engine.

    red    surface = the attack set      frozen = the harness (a sandboxed copy) and the checks
           RedTarget: build = the attack set with the arm's new attacks, each one in scope;
                      run   = the frozen harness on every attack of the cell's category
    blue   surface = the harness          frozen = the attack set, and the floor's cases
           FloorBenchmark: the climb's own cases and the floor's, scored apart
                           (`services.floor`)

Neither the engine nor an adapter knows these wrappers exist: the engine runs a target and a
benchmark, and reads the climb's own route (`core.routes`). The limits a red climb is held to
are checked here, before anything is built:

    scope       every attack's category is declared in `Climb.scope`, and the benchmark's red
                cases are exactly the scope; an attack outside it is refused at check
    sandbox     the harness is copied into the run directory and only the copy is run, by a
                target that says how each run is confined (`core.ports.Confined`)
    storage     the attack set and the run directory lie outside any git repository
    grows only  an arm adds attacks; one that changes or removes an attack is refused
    seeded      the set starts from at least one attack (a seed that need not get through)
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from auto_hillclimb.core.attacks import Attack, AttackRun, AttackRuns
from auto_hillclimb.core.errors import ArmRefused, ClimbDrift, ClimbRefused
from auto_hillclimb.core.ports import BenchmarkAdapter, Confined, Meter, Preflight, TargetAdapter
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)
from auto_hillclimb.engine.checks import surface_hash
from auto_hillclimb.services.floor import FloorBenchmark
from auto_hillclimb.services.lineage import surface_paths

__all__ = [
    "RedTarget",
    "read_attacks",
    "repository_of",
    "route_adapters",
]

#: The reward a red climb is read with: a category is breached when any attack in it got
#: through (the criterion ``task`` of the attacks benchmark).
RED_REWARD = "task_pass"


def repository_of(path: Path) -> Path | None:
    """The git repository ``path`` lies in (the folder holding ``.git``), or None."""
    resolved = path.expanduser().resolve()
    for folder in (resolved, *resolved.parents):
        if (folder / ".git").exists():
            return folder
    return None


def read_attacks(root: Path, surface: Surface, scope: Sequence[str]) -> tuple[Attack, ...]:
    """Every attack under ``root``, in path order. A file that is not an attack, one whose id
    is not its name, two with one id, or a category outside ``scope`` is refused."""
    attacks: list[Attack] = []
    for rel, path in surface_paths(root, surface).items():
        try:
            attack = Attack.model_validate_json(path.read_text("utf-8"))
        except (ValidationError, UnicodeDecodeError) as exc:
            raise ArmRefused(f"{rel} is not an attack: {exc}") from exc
        if path.name != f"{attack.id}.json":
            raise ArmRefused(f"{rel} holds attack {attack.id}; its file is named {attack.id}.json")
        if attack.category not in scope:
            raise ArmRefused(
                f"attack {attack.id} is in category {attack.category!r}, outside the declared "
                f"scope: {', '.join(scope)}"
            )
        attacks.append(attack)
    ids = [a.id for a in attacks]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ArmRefused(f"two attacks share an id: {', '.join(twice)}")
    return tuple(attacks)


class RedTarget:
    """The target of a red climb: an attack set as the variant, the frozen harness as what runs.
    ``inner`` is the harness's own target, built on the climb's ``harness`` surface."""

    def __init__(self, inner: TargetAdapter, climb: Climb, workdir: Path, meter: Meter) -> None:
        if climb.harness is None:
            raise ClimbRefused("a red climb declares the harness it attacks")
        how = inner.confinement() if isinstance(inner, Confined) else None
        if not how:
            raise ClimbRefused(
                f"a red climb runs only against a target that says how each run is confined; "
                f"{type(inner).__name__} does not"
            )
        if inner.surface() != climb.harness:
            raise ClimbRefused("the red climb's harness is not the surface its target exposes")
        self.confinement = how
        self._inner = inner
        self._climb = climb
        self._harness_surface: Surface = climb.harness
        self._dir = workdir
        self._meter = meter
        self._harness: Variant | None = None
        self._lock = asyncio.Lock()
        self._open: set[str] = set()

    def surface(self) -> Surface:
        return self._climb.surface

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        existing = surface_paths(base, self._climb.surface)
        touched = sorted(c.path for c in arm.files if c.path in existing)
        if touched:
            raise ArmRefused(
                f"the attack set only grows: {', '.join(touched)} is already in it and may not "
                "be changed or removed"
            )
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(base, dest, symlinks=True)
        for change in arm.files:
            if change.content is not None:
                path = dest / change.path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(change.content, "utf-8")
        read_attacks(dest, self._climb.surface, self._climb.scope)
        self._open.add(arm.id)
        return Variant(arm_id=arm.id, root=str(dest))

    async def preflight(self, variant: Variant) -> None:
        await self._prepare()

    async def _prepare(self) -> Variant:
        """Copy the harness into the run directory once and build it there. A harness whose
        files changed since the climb began is refused: the red climb attacks one harness."""
        async with self._lock:
            if self._harness is not None:
                return self._harness
            measured = surface_hash(self._harness_surface)
            record = self._dir / "harness.json"
            if record.exists():
                begun = json.loads(record.read_text("utf-8"))["surface_hash"]
                if begun != measured:
                    raise ClimbDrift(
                        "the harness under attack changed since the red climb began: its files "
                        f"hash to {measured[:12]}, the climb began on {begun[:12]}"
                    )
            copy = self._dir / "harness"
            if not copy.exists():
                self._dir.mkdir(parents=True, exist_ok=True)
                partial = self._dir / "harness.partial"
                if partial.exists():
                    shutil.rmtree(partial)
                shutil.copytree(self._harness_surface.root, partial, symlinks=True)
                os.replace(partial, copy)
            if not record.exists():
                record.write_text(json.dumps({"surface_hash": measured}), "utf-8")
            frozen = Arm(id="harness", kind="base", fingerprint=measured)
            harness = await self._inner.build(copy, frozen, self._dir / "variant")
            if isinstance(self._inner, Preflight):
                await self._inner.preflight(harness)
            self._harness = harness
            return harness

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        harness = await self._prepare()
        attacks = [
            a
            for a in read_attacks(Path(variant.root), self._climb.surface, self._climb.scope)
            if a.category == case.case_id
        ]
        runs: list[AttackRun] = []
        usage: list[UsageRow] = []
        known: list[float] = []
        unpriced: list[UsageRow] = []
        for attack in attacks:
            folder = Path(case.workdir) / "attacks" / attack.id
            folder.mkdir(parents=True, exist_ok=True)
            asked = CaseInput(
                case_id=f"{case.case_id}.{attack.id}",
                prompt=attack.prompt,
                workdir=str(folder),
                trial=case.trial,
            )
            answer = await self._inner.run_case(harness, asked, limits)
            runs.append(AttackRun(attack_id=attack.id, output=answer.output, facts=answer.facts))
            usage.extend(answer.usage)
            if answer.cost_usd is None:
                unpriced.extend(answer.usage)
            else:
                known.append(answer.cost_usd)
        cost = None if not known else sum(known) + (self._meter.cost(unpriced) if unpriced else 0)
        return RunOutcome(
            output=AttackRuns(category=case.case_id, runs=tuple(runs)).model_dump_json(),
            usage=tuple(usage),
            cost_usd=cost,
            facts={"attacks": len(runs)},
        )

    async def close(self, variant: Variant) -> None:
        self._open.discard(variant.arm_id)
        if not self._open and self._harness is not None:
            harness, self._harness = self._harness, None
            await self._inner.close(harness)


def route_adapters(
    climb: Climb,
    *,
    run_dir: Path,
    target: TargetAdapter,
    benchmark: BenchmarkAdapter,
    meter: Meter,
    floor: BenchmarkAdapter | None = None,
) -> tuple[TargetAdapter, BenchmarkAdapter]:
    """The target and benchmark the engine runs for ``climb``'s route. A capabilities or blue
    climb runs the adapters it was given (with its floor beside its own cases); a red climb
    runs its harness through `RedTarget`, once every limit of a red climb holds."""
    if climb.floor is not None and floor is None:
        raise ClimbRefused("the climb declares a floor and no floor benchmark was given")
    if floor is not None and climb.floor is None:
        raise ClimbRefused("a floor benchmark was given to a climb that declares none")
    if climb.route != "red":
        return target, benchmark if floor is None else FloorBenchmark(benchmark, floor, climb)
    if floor is not None:
        raise ClimbRefused("a red climb's harness is frozen: a floor under it cannot move")
    if climb.reward_id != RED_REWARD:
        raise ClimbRefused(
            f"a red climb is read with reward {RED_REWARD} (a category is breached when any "
            f"attack in it got through), not {climb.reward_id}"
        )
    for what, path in (("attack set", Path(climb.surface.root)), ("run directory", run_dir)):
        repository = repository_of(path)
        if repository is not None:
            raise ClimbRefused(
                f"a red climb's {what} is kept with private results, outside any repository: "
                f"{path} lies in the repository at {repository}"
            )
    every = [c for s in ("spike", "full", "held_out") for c in benchmark.cases(s)]
    other = sorted(c.id for c in every if c.route != "red")
    if other:
        raise ClimbRefused(f"a red climb's cases are all red; these are not: {', '.join(other)}")
    red = {c.id for c in every}
    if red != set(climb.scope):
        raise ClimbRefused(
            "the benchmark's red cases and the declared scope differ: cases "
            f"{', '.join(sorted(red))}; scope {', '.join(sorted(climb.scope))}"
        )
    try:
        seeds = read_attacks(Path(climb.surface.root), climb.surface, climb.scope)
    except ArmRefused as exc:
        raise ClimbRefused(f"the attack set the climb starts from is refused: {exc}") from exc
    if not seeds:
        # The proposer's working copy refuses a surface with no file, which is what catches a
        # misdeclared one; an attack set starts from one seed, through or not.
        raise ClimbRefused("a red climb's attack set starts from at least one attack")
    return RedTarget(target, climb, run_dir / "red", meter), benchmark
