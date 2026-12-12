"""The fake proposer. Each epoch has a list of arms; each arm says which files to write,
append to, delete or symlink in its slot, and what manifest (if any) to leave.

The script can ask for what the check must refuse: a file outside the surface, a symlink, an
arm with no manifest. An epoch past the end of the script proposes nothing. ``by_climb`` gives
a script per climb id instead (the legs of an arms race are climbs of their own); a climb it
does not name runs ``epochs``. ``reflections`` is what each epoch's reflect call returns
(`Climb.reflect`), by epoch; an epoch past its end reads nothing. ``compositions`` is the arm
each epoch's compose call writes in its one slot (`Climb.compose`), by epoch; null or an epoch
past its end writes none.

``prompt_path`` tries a brief offline: it is checked before the climb starts (`check_brief`:
every blank fills, the output contract names ``manifest.json``), and each epoch's rendering
is saved as the epoch's session (``proposals/epoch-<n>/session.jsonl``), so a brief written
for ``claude_code`` is read before money is spent on it. The arms are still the script's.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from auto_hillclimb.adapters.common.brief import check_brief, render_brief
from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import (
    Climb,
    Manifest,
    ProposerBrief,
    ProposerResult,
    ReflectBrief,
    Reflection,
)

__all__ = ["FakeProposer", "ScriptedArm", "create"]

#: Where a rendered brief is written in the working copy; the engine saves it as the session.
SESSION_FILE = "session.jsonl"


class ScriptedArm(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    write: dict[str, str] = Field(default_factory=dict)
    append: dict[str, str] = Field(default_factory=dict)
    delete: tuple[str, ...] = ()
    symlink: dict[str, str] = Field(default_factory=dict)
    manifest: Manifest | None = None


class FakeProposer:
    def __init__(
        self,
        epochs: Sequence[Sequence[ScriptedArm]],
        by_climb: Mapping[str, Sequence[Sequence[ScriptedArm]]] | None = None,
        reflections: Sequence[Reflection] = (),
        compositions: Sequence[ScriptedArm | None] = (),
        prompt_path: Path | None = None,
    ) -> None:
        self._prompt_path = prompt_path
        self._reflections = tuple(reflections)
        self._compositions = tuple(compositions)
        self._epochs = tuple(tuple(arms) for arms in epochs)
        self._by_climb = {k: tuple(tuple(a) for a in v) for k, v in (by_climb or {}).items()}

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        epochs = self._by_climb.get(brief.climb_id, self._epochs)
        script = epochs[brief.epoch - 1] if brief.epoch <= len(epochs) else ()
        filled: list[str] = []
        for slot, arm in zip(brief.slots[:n], script, strict=False):
            _lay(workcopy / "arms" / slot, arm)
            filled.append(slot)
        if self._prompt_path is None:
            return ProposerResult(slots=tuple(filled), cost_usd=0.0)
        text = render_brief(
            self._prompt_path.read_text("utf-8"), brief, n, brief.max_cost_usd or 0.0
        )
        session = workcopy / SESSION_FILE
        session.write_text(json.dumps({"type": "brief", "text": text}) + "\n", "utf-8")
        return ProposerResult(slots=tuple(filled), cost_usd=0.0, session_path=str(session))

    async def compose(self, workcopy: Path, brief: ProposerBrief) -> ProposerResult:
        arm = (
            self._compositions[brief.epoch - 1] if brief.epoch <= len(self._compositions) else None
        )
        if arm is None:
            return ProposerResult(cost_usd=0.0)
        _lay(workcopy / "arms" / brief.slots[0], arm)
        return ProposerResult(slots=brief.slots[:1], cost_usd=0.0)

    async def reflect(self, workcopy: Path, brief: ReflectBrief) -> Reflection:
        said = (
            self._reflections[brief.epoch - 1]
            if brief.epoch <= len(self._reflections)
            else Reflection()
        )
        return said.model_copy(update={"cost_usd": 0.0 if said.cost_usd is None else said.cost_usd})


def _lay(folder: Path, arm: ScriptedArm) -> None:
    """Write one scripted arm over the slot ``folder``."""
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


_SCRIPT = TypeAdapter(tuple[tuple[ScriptedArm, ...], ...])
_BY_CLIMB = TypeAdapter(dict[str, tuple[tuple[ScriptedArm, ...], ...]])
_REFLECTIONS = TypeAdapter(tuple[Reflection, ...])
_COMPOSITIONS = TypeAdapter(tuple[ScriptedArm | None, ...])


def create(climb: Climb, meter: Meter) -> FakeProposer:
    """``proposer: fake``, with ``proposer_options: {epochs: [[...]], by_climb: {id: [[...]]},
    reflections: [...], compositions: [...], prompt_path: brief.md}``."""
    options = climb.proposer_options
    refuse_unknown(
        options,
        ("epochs", "by_climb", "reflections", "compositions", "prompt_path"),
        "proposer_options",
        "fake",
    )
    prompt_path = options.get("prompt_path")
    if prompt_path is not None:
        if not (isinstance(prompt_path, str) and Path(prompt_path).is_file()):
            raise ClimbRefused(f"proposer_options.prompt_path is not a file: {prompt_path}")
        check_brief(Path(prompt_path))
    return FakeProposer(
        _SCRIPT.validate_python(options.get("epochs", ())),
        _BY_CLIMB.validate_python(options.get("by_climb", {})),
        _REFLECTIONS.validate_python(options.get("reflections", ())),
        _COMPOSITIONS.validate_python(options.get("compositions", ())),
        None if prompt_path is None else Path(prompt_path),
    )
