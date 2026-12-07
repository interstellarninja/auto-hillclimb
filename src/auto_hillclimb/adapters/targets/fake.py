"""A deterministic target. Its harness is the text of the surface files, and it answers every
case by reciting that text, so what an arm writes there really changes the score.

Faults make it misbehave on a given case: ``crash`` raises, ``hang`` never returns, ``omit``
leaves out every harness line holding a keyword. A fault may be narrowed to one arm or trial.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import Meter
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

__all__ = ["FAKE_MODEL", "FakeFault", "FakeTarget", "create"]

FAKE_MODEL = "fake-model"


class FakeFault(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["crash", "hang", "omit"]
    case: str
    arm: str | None = None
    trial: int | None = None
    keyword: str | None = None


class FakeTarget:
    def __init__(self, surface: Surface, faults: Sequence[FakeFault] = ()) -> None:
        self._surface = surface
        self._faults = tuple(faults)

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
        if not self._harness_lines(dest):
            raise TargetError(f"arm {arm.id} leaves the harness with no instructions")
        return Variant(arm_id=arm.id, root=str(dest))

    def _harness_lines(self, root: Path) -> list[str]:
        lines: list[str] = []
        for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
            if self._surface.contains(path.relative_to(root).as_posix()):
                lines.extend(line for line in path.read_text("utf-8").splitlines() if line.strip())
        return lines

    def _fault(self, variant: Variant, case: CaseInput) -> list[FakeFault]:
        return [
            fault
            for fault in self._faults
            if fault.case == case.case_id
            and fault.arm in (None, variant.arm_id)
            and fault.trial in (None, case.trial)
        ]

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        lines = self._harness_lines(Path(variant.root))
        for fault in self._fault(variant, case):
            if fault.kind == "crash":
                raise RuntimeError(f"fake target crashed on {case.case_id}")
            if fault.kind == "hang":
                await asyncio.sleep(3600)
            if fault.kind == "omit" and fault.keyword:
                lines = [line for line in lines if fault.keyword.lower() not in line.lower()]
        return RunOutcome(
            output="\n".join([*lines, f"Case: {case.prompt}"]),
            usage=(UsageRow(model=FAKE_MODEL, input_tokens=8_000, output_tokens=1_000),),
        )

    async def close(self, variant: Variant) -> None:
        return None


_FAULTS = TypeAdapter(tuple[FakeFault, ...])


def create(climb: Climb, meter: Meter) -> FakeTarget:
    """``target: fake``, with ``target_options: {faults: [...]}``."""
    return FakeTarget(
        climb.surface, _FAULTS.validate_python(climb.target_options.get("faults", ()))
    )
