"""The arms race: red and blue climbs alternate, each freezing what the other produced.

    cycle n:  harness v(n-1), attack set c(n)
       red climb   surface = attack set c(n), harness v(n-1) frozen
                   ─▶ the attacks its incumbent got through on every trial, not yet frozen
                   ─▶ capture (attack lines) ─▶ import-traces ─▶ frozen/c(n)   (none: stop)
                   ─▶ attack set c(n+1) = c(n) + those attacks                 (only grows)
       blue climb  surface = harness v(n-1); cases = frozen/c1..c(n) + the floor
                   ─▶ its winner's files ─▶ harness v(n)                        (none: stop)
    stops when a red leg finds nothing new within its budget, a blue leg keeps nothing, a leg
    stops or fails, or after max_cycles

Each leg is a normal climb with its own run directory, cap, ledger and terminal, run by
`run_workflow`; the driver only names them, freezes between them and records each finished
leg in ``legs.jsonl``. The race directory's files are written through `services.arms_race`,
which lists them. A run walks from the first cycle: a finished leg's run directory gives
its terminal back, and every step between legs is written once and checked when found.

The race directory holds attacks, so it must lie outside any repository.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from auto_hillclimb.core.arms_race import ArmsRace, ArmsRaceEnd, ArmsRaceLegRecord, Leg
from auto_hillclimb.core.attacks import Attack
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import BenchmarkAdapter, Meter, Proposer, TargetAdapter
from auto_hillclimb.core.types import BASE_ARM_ID, Climb, Route, Terminal
from auto_hillclimb.services.arms_race import ArmsRaceRecord, copy_once, write_version
from auto_hillclimb.services.capture import attack_lines
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import lineage_files, surface_paths
from auto_hillclimb.services.standing import check_start, climb_lock
from auto_hillclimb.services.traces import import_traces
from auto_hillclimb.steering.routes import repository_of
from auto_hillclimb.steering.workflow import run_workflow

__all__ = ["LegAdapters", "leg_climb", "run_arms_race"]


@dataclass(frozen=True)
class LegAdapters:
    """What the composition root builds for one leg's climb."""

    target: TargetAdapter
    benchmark: BenchmarkAdapter
    proposer: Proposer
    meter: Meter
    floor: BenchmarkAdapter | None = None


Compose = Callable[[Climb], LegAdapters]


def leg_climb(race: ArmsRace, leg: Route, cycle: int, root: Path) -> Climb:
    """The climb a leg runs: red attacks harness v(n-1) with attack set c(n); blue defends
    harness v(n-1) against every attack frozen so far, above the floor."""
    harness = race.harness.model_copy(update={"root": str(root / "harness" / f"v{cycle - 1}")})
    spec: Leg = race.red if leg == "red" else race.blue
    shared = {
        "id": f"{race.id}-c{cycle}-{leg}",
        "target": race.target,
        "target_options": race.target_options,
        "benchmark": "attacks",
        "proposer": spec.proposer,
        "proposer_options": spec.proposer_options,
        "topology": spec.topology,
        "arms_per_epoch": spec.arms_per_epoch,
        "control": spec.control,
        "min_effect": spec.min_effect,
        "budget": spec.budget,
        "route": leg,
    }
    if leg == "red":
        attacks = race.attacks.model_copy(update={"root": str(root / "attacks" / f"c{cycle}")})
        return Climb.model_validate(
            {
                **shared,
                "surface": attacks,
                "harness": harness,
                "scope": race.scope,
                "reward_id": "task_pass",
                "benchmark_options": {"path": race.checks},
            }
        )
    frozen = [
        str(root / "frozen" / f"c{n}")
        for n in range(1, cycle + 1)
        if (root / "frozen" / f"c{n}").exists()
    ]
    return Climb.model_validate(
        {
            **shared,
            "surface": harness,
            "floor": race.floor,
            "reward_id": "criterion_pass_rate",
            "benchmark_options": {"path": race.checks, "set_paths": frozen},
        }
    )


def _declare(race: ArmsRace, root: Path) -> None:
    for what, path in (("race directory", root), ("attack set", Path(race.attacks.root))):
        repository = repository_of(path)
        if repository is not None:
            raise ClimbRefused(
                f"an arms race's {what} is kept with private results, outside any repository: "
                f"{path} lies in the repository at {repository}"
            )
    ArmsRaceRecord(root).declare(race)


async def _run_leg(
    climb: Climb, root: Path, compose: Compose, runner: Callable[..., Awaitable[Terminal]]
) -> Terminal:
    runs = root / "runs"
    run_dir = runs / climb.id
    check_start(runs, climb)
    built = compose(climb)
    with climb_lock(runs, climb):
        return await runner(
            climb,
            run_dir=run_dir,
            target=built.target,
            benchmark=built.benchmark,
            proposer=built.proposer,
            meter=built.meter,
            floor=built.floor,
        )


def _freeze(race: ArmsRace, cycle: int, climb: Climb, terminal: Terminal, root: Path) -> list[str]:
    """Freeze the attacks red leg ``cycle`` got through and the set has not yet frozen, and
    write the attack set the next red leg starts from. The ids frozen, in order."""
    run_dir = root / "runs" / climb.id
    ledger = FileLedger(run_dir)
    incumbent = terminal.winner_id or BASE_ARM_ID
    start = root / "attacks" / f"c{cycle}"
    texts = {
        rel: path.read_text("utf-8") for rel, path in surface_paths(start, race.attacks).items()
    }
    texts.update(
        {k: v for k, v in lineage_files(ledger, incumbent).items() if v is not None}
        if incumbent != BASE_ARM_ID
        else {}
    )
    # The red leg refused any attack set that does not parse, so each of these does.
    by_path = {rel: Attack.model_validate_json(text) for rel, text in texts.items()}
    attacks = {a.id: a for a in by_path.values()}
    paths = {a.id: rel for rel, a in by_path.items()}
    known = {
        json.loads(line)["id"]
        for n in range(1, cycle)
        if (root / "frozen" / f"c{n}" / "cases.jsonl").exists()
        for line in (root / "frozen" / f"c{n}" / "cases.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    }
    lines = [line for line in attack_lines(run_dir, incumbent, attacks) if line["id"] not in known]
    if not lines:
        return []
    capture = ArmsRaceRecord(root).write_capture(
        cycle, "".join(json.dumps(line) + "\n" for line in lines)
    )
    import_traces(capture, root / "frozen" / f"c{cycle}")
    frozen = [str(line["id"]) for line in lines]
    write_version(
        start,
        {paths[i]: texts[paths[i]] for i in frozen},
        root / "attacks" / f"c{cycle + 1}",
    )
    return frozen


def _harden(race: ArmsRace, cycle: int, climb: Climb, terminal: Terminal, root: Path) -> str:
    """Write the blue winner's harness as version ``v<cycle>``."""
    ledger = FileLedger(root / "runs" / climb.id)
    assert terminal.winner_id is not None
    version = f"v{cycle}"
    write_version(
        root / "harness" / f"v{cycle - 1}",
        lineage_files(ledger, terminal.winner_id),
        root / "harness" / version,
    )
    return version


async def run_arms_race(
    race: ArmsRace,
    root: Path,
    compose: Compose,
    *,
    runner: Callable[..., Awaitable[Terminal]] = run_workflow,
) -> ArmsRaceEnd:
    """Run ``race`` in ``root`` to its end, resuming whatever is recorded there. ``compose``
    builds each leg's adapters (the composition root's job)."""
    _declare(race, root)
    written = ArmsRaceRecord(root)
    ended = written.end()
    if ended is not None:
        return ended
    copy_once(Path(race.harness.root), root / "harness" / "v0")
    copy_once(Path(race.attacks.root), root / "attacks" / "c1")
    done = {(r.cycle, r.leg): r for r in written.records()}
    frozen: list[str] = [i for r in done.values() for i in r.frozen]
    harness = "v0"
    for cycle in range(1, race.max_cycles + 1):
        red = leg_climb(race, "red", cycle, root)
        record = done.get((cycle, "red"))
        if record is None:
            terminal = await _run_leg(red, root, compose, runner)
            found = _freeze(race, cycle, red, terminal, root) if terminal.kind == "reported" else []
            record = ArmsRaceLegRecord(
                cycle=cycle, leg="red", climb_id=red.id, terminal=terminal, frozen=tuple(found)
            )
            written.append(record)
            frozen += found
        if record.terminal.kind != "reported":
            return written.finish(_ended(record, cycle, harness, frozen))
        if not record.frozen:
            return written.finish(
                ArmsRaceEnd(
                    kind="red_found_nothing",
                    reason=f"red leg {cycle} got no new attack through within its budget; "
                    "this says the budget found nothing, not that the harness is safe",
                    cycles=cycle,
                    harness=harness,
                    attacks=tuple(frozen),
                ),
            )
        blue = leg_climb(race, "blue", cycle, root)
        record = done.get((cycle, "blue"))
        if record is None:
            terminal = await _run_leg(blue, root, compose, runner)
            version = (
                _harden(race, cycle, blue, terminal, root)
                if terminal.kind == "reported" and terminal.winner_id
                else None
            )
            record = ArmsRaceLegRecord(
                cycle=cycle, leg="blue", climb_id=blue.id, terminal=terminal, harness=version
            )
            written.append(record)
        if record.terminal.kind != "reported":
            return written.finish(_ended(record, cycle, harness, frozen))
        if record.harness is None:
            return written.finish(
                ArmsRaceEnd(
                    kind="blue_kept_nothing",
                    reason=f"blue leg {cycle} kept no defence: {record.terminal.reason}",
                    cycles=cycle,
                    harness=harness,
                    attacks=tuple(frozen),
                ),
            )
        harness = record.harness
    return written.finish(
        ArmsRaceEnd(
            kind="max_cycles",
            reason=f"the race ran its {race.max_cycles} declared cycle(s)",
            cycles=race.max_cycles,
            harness=harness,
            attacks=tuple(frozen),
        ),
    )


def _ended(
    record: ArmsRaceLegRecord, cycle: int, harness: str, frozen: Sequence[str]
) -> ArmsRaceEnd:
    return ArmsRaceEnd(
        kind="leg_ended",
        reason=f"{record.leg} leg {cycle} ended {record.terminal.kind}: {record.terminal.reason}",
        cycles=cycle,
        harness=harness,
        attacks=tuple(frozen),
    )
