"""A scripted proposer. Each round has a list of arms; each arm says which files to write,
append to, delete or symlink in its slot, and what manifest (if any) to leave.

The script can ask for what the check must refuse: a file outside the surface, a symlink, an
arm with no manifest. A round past the end of the script proposes nothing.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb, Manifest, ProposerBrief, ProposerResult

__all__ = ["FakeProposer", "ScriptedArm", "create"]


class ScriptedArm(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    write: dict[str, str] = Field(default_factory=dict)
    append: dict[str, str] = Field(default_factory=dict)
    delete: tuple[str, ...] = ()
    symlink: dict[str, str] = Field(default_factory=dict)
    manifest: Manifest | None = None


class FakeProposer:
    def __init__(self, rounds: Sequence[Sequence[ScriptedArm]]) -> None:
        self._rounds = tuple(tuple(arms) for arms in rounds)

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        script = self._rounds[brief.round - 1] if brief.round <= len(self._rounds) else ()
        filled: list[str] = []
        for slot, arm in zip(brief.slots[:n], script, strict=False):
            folder = workcopy / "arms" / slot
            tree = folder / "tree"
            for rel, text in arm.write.items():
                (tree / rel).parent.mkdir(parents=True, exist_ok=True)
                (tree / rel).write_text(text, "utf-8")
            for rel, text in arm.append.items():
                with (tree / rel).open("a", encoding="utf-8") as handle:
                    handle.write(text if text.endswith("\n") else text + "\n")
            for rel in arm.delete:
                (tree / rel).unlink()
            for rel, target in arm.symlink.items():
                (tree / rel).unlink(missing_ok=True)
                (tree / rel).symlink_to(target)
            if arm.manifest is not None:
                (folder / "manifest.json").write_text(
                    json.dumps(arm.manifest.model_dump(mode="json")), "utf-8"
                )
            filled.append(slot)
        return ProposerResult(slots=tuple(filled), cost_usd=0.0)


_SCRIPT = TypeAdapter(tuple[tuple[ScriptedArm, ...], ...])


def create(climb: Climb, meter: Meter) -> FakeProposer:
    """``proposer: fake``, with ``proposer_options: {rounds: [[...]]}``."""
    return FakeProposer(_SCRIPT.validate_python(climb.proposer_options.get("rounds", ())))
