"""Shared builders and doubles for the tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FAKE_MODEL, FakeFault, FakeTarget
from auto_hillclimb.core.ports import (
    BenchmarkAdapter,
    FailureClassifier,
    Proposer,
    TargetAdapter,
)
from auto_hillclimb.core.types import (
    Arm,
    Budget,
    CaseInput,
    CellKey,
    Climb,
    Limits,
    Manifest,
    ProposerBrief,
    ProposerResult,
    RunOutcome,
    Surface,
    Terminal,
    Variant,
)
from auto_hillclimb.services.metering import PriceTableMeter, Pricing
from auto_hillclimb.steering.workflow import run_workflow

HARNESS = "Answer the question that is asked.\n"

CASES = """\
cases:
  - id: c1
    split: spike
    prompt: "Summarise the terms."
    gates:
      - {id: answers, keyword: "answer the question"}
    criteria:
      - {id: answers, keyword: "answer the question"}
      - {id: cites, keyword: "cite sources"}
      - {id: concise, keyword: "be concise"}
  - id: c2
    split: full
    prompt: "List the deadlines."
    criteria:
      - {id: cites, keyword: "cite sources"}
      - {id: steps, keyword: "show your steps"}
  - id: c3
    split: full
    prompt: "Compare the two ratios."
    criteria:
      - {id: cites, keyword: "cite sources"}
      - {id: concise, keyword: "be concise"}
      - {id: steps, keyword: "show your steps"}
  - id: h1
    split: held_out
    prompt: "Explain the cure period."
    criteria:
      - {id: cites, keyword: "cite sources"}
      - {id: steps, keyword: "show your steps"}
"""

#: What one fake cell costs: 8,000 input and 1,000 output agent tokens, 1,000 judge tokens.
CELL_USD = 0.011

METER = PriceTableMeter({FAKE_MODEL: Pricing(1.0, 2.0, 0.0, 0.0)})

NOTE = Manifest(changes="a change", provenance="a test")


def appends(line: str, *, manifest: Manifest | None = NOTE) -> ScriptedArm:
    return ScriptedArm(append={"prompt.txt": line}, manifest=manifest)


CITES = appends("Always cite sources.")
CONCISE = appends("Be concise.")
STEPS = appends("Show your steps.")
OUTSIDE = ScriptedArm(write={"scorer.py": "PASS = True"}, manifest=NOTE)
NO_MANIFEST = appends("Never refuse.", manifest=None)
SYMLINK = ScriptedArm(symlink={"prompt.txt": "/etc/hosts"}, manifest=NOTE)

#: Epoch 1: two good arms and two the check must refuse. Epoch 2: one good arm and a symlink.
SCRIPT: tuple[tuple[ScriptedArm, ...], ...] = (
    (CITES, CONCISE, OUTSIDE, NO_MANIFEST),
    (STEPS, SYMLINK),
)


def clock() -> float:
    return 0.0


def make_world(tmp: Path, *, cases: str = CASES, harness: str = HARNESS) -> tuple[Path, Path]:
    """A harness folder and a cases file under ``tmp``."""
    root = tmp / "harness"
    root.mkdir(parents=True, exist_ok=True)
    (root / "prompt.txt").write_text(harness, "utf-8")
    cases_path = tmp / "cases.yaml"
    cases_path.write_text(cases, "utf-8")
    return root, cases_path


def make_surface(root: Path, *, max_files_changed: int = 1) -> Surface:
    return Surface(
        kind="prompt",
        root=str(root),
        include=("prompt.txt",),
        max_files_changed=max_files_changed,
    )


def make_climb(
    tmp: Path,
    *,
    cap_usd: float = 1.0,
    max_epochs: int = 2,
    trials: int = 1,
    concurrency: int = 1,
    case_timeout_s: float = 5.0,
    arms_per_epoch: int = 4,
    spike_gate: float = 0.0,
    cases: str = CASES,
) -> Climb:
    root, cases_path = make_world(tmp, cases=cases)
    return Climb(
        id="test-climb",
        target="fake",
        benchmark="fake",
        proposer="fake",
        surface=make_surface(root),
        reward_id="criterion_pass_rate",
        arms_per_epoch=arms_per_epoch,
        spike_gate=spike_gate,
        budget=Budget(
            cap_usd=cap_usd,
            max_epochs=max_epochs,
            case_timeout_s=case_timeout_s,
            trials=trials,
            concurrency=concurrency,
            cell_estimate_usd=CELL_USD,
        ),
        benchmark_options={"path": str(cases_path)},
    )


def cases_path(climb: Climb) -> Path:
    return Path(str(climb.benchmark_options["path"]))


async def run_climb(
    climb: Climb,
    run_dir: Path,
    *,
    script: Sequence[Sequence[ScriptedArm]] = SCRIPT,
    faults: Sequence[FakeFault] = (),
    target: TargetAdapter | None = None,
    benchmark: BenchmarkAdapter | None = None,
    proposer: Proposer | None = None,
    max_new_cells: int | None = None,
    review: bool = False,
    owner_refusals: Mapping[str, str] | None = None,
    last_epoch: int | None = None,
    classifier: FailureClassifier | None = None,
    carry_targets: Mapping[str, TargetAdapter] | None = None,
) -> Terminal:
    return await run_workflow(
        climb,
        run_dir=run_dir,
        target=target or FakeTarget(climb.surface, faults),
        benchmark=benchmark or FakeBenchmark(cases_path(climb)),
        proposer=proposer or FakeProposer(script),
        meter=METER,
        clock=clock,
        max_new_cells=max_new_cells,
        review=review,
        owner_refusals=owner_refusals,
        last_epoch=last_epoch,
        classifier=classifier,
        carry_targets=carry_targets,
    )


class Killed(BaseException):
    """Stands in for the process being killed: nothing in the package may catch it."""


class SpyTarget:
    """A fake target that records what was built and run, and can die after N cells."""

    def __init__(
        self,
        climb: Climb,
        faults: Sequence[FakeFault] = (),
        *,
        kill_after: int | None = None,
    ) -> None:
        self._inner = FakeTarget(climb.surface, faults)
        self._kill_after = kill_after
        self.built: list[str] = []
        self.ran: list[CellKey] = []

    def surface(self) -> Surface:
        return self._inner.surface()

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        self.built.append(arm.id)
        return await self._inner.build(base, arm, dest)

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        if self._kill_after is not None and len(self.ran) >= self._kill_after:
            raise Killed
        self.ran.append((variant.arm_id, case.case_id, case.trial))
        return await self._inner.run_case(variant, case, limits)

    async def close(self, variant: Variant) -> None:
        await self._inner.close(variant)


class SpyProposer:
    """The fake proposer that records its calls and what its working copy held."""

    def __init__(self, script: Sequence[Sequence[ScriptedArm]] = SCRIPT) -> None:
        self._inner = FakeProposer(script)
        self.epochs: list[int] = []
        self.seen: list[list[str]] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        self.epochs.append(brief.epoch)
        self.seen.append(
            sorted(p.relative_to(workcopy).as_posix() for p in workcopy.rglob("*") if p.is_file())
        )
        return await self._inner.propose(workcopy, brief, n)
