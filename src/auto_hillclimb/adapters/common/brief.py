"""A proposer brief: a template whose ``$name`` blanks are filled from the engine's brief.

Every proposer that takes a ``prompt_path`` fills the same blanks the same way
(`render_brief`). `check_brief` reads a brief before any call: a blank no proposer fills, or a
brief that never names the manifest an arm must end with, is refused at no cost.
"""

from __future__ import annotations

from pathlib import Path
from string import Template
from typing import Final

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import ProposerBrief, Route

__all__ = ["BLANKS", "check_brief", "render_brief", "route_refusal"]

#: Each blank a brief may use. ``noise_floor`` is ``noise_reading``, and ``round`` is
#: ``epoch``, under its old name. ``scope`` is a red climb's attack categories: a brief that
#: names it writes attacks (`route_refusal`).
BLANKS: Final = frozenset(
    {
        "reward_id",
        "epoch",
        "round",
        "n",
        "slots",
        "include",
        "max_files_changed",
        "noise_reading",
        "noise_floor",
        "budget",
        "scope",
    }
)

#: What the output contract must name: an arm is kept only when its slot holds this file.
MANIFEST: Final = "manifest.json"


def render_brief(text: str, brief: ProposerBrief, n: int, budget_usd: float) -> str:
    """``text`` with every blank filled; `KeyError` for a blank not in `BLANKS`."""
    noise = (
        "not measured in this climb"
        if brief.noise_reading is None
        else f"{brief.noise_reading:.4f}"
    )
    return Template(text).substitute(
        reward_id=brief.reward_id,
        epoch=brief.epoch,
        round=brief.epoch,
        n=n,
        slots=", ".join(f"`{slot}`" for slot in brief.slots[:n]),
        include=", ".join(f"`{pattern}`" for pattern in brief.include),
        max_files_changed=brief.max_files_changed,
        noise_reading=noise,
        noise_floor=noise,
        budget=f"{budget_usd:.2f}",
        scope=", ".join(f"`{category}`" for category in brief.scope) or "none declared",
    )


def route_refusal(text: str, route: Route) -> str | None:
    """Why a brief may not be used on a climb of ``route``, or None. A brief that names
    ``$scope`` writes attacks: it is refused outside a red route, and a red climb's brief must
    name its scope."""
    writes_attacks = "scope" in Template(text).get_identifiers()
    if route == "red" and not writes_attacks:
        return "a red climb's brief names its scope ($scope): every attack must stay inside it"
    if route != "red" and writes_attacks:
        return (
            "a brief that names the attack scope ($scope) writes attacks: it is refused outside "
            f"a red route, and this climb's route is {route}"
        )
    return None


def check_brief(path: Path) -> None:
    """Refuse a brief whose blanks would not fill, or that never names ``manifest.json``."""
    template = Template(path.read_text("utf-8"))
    if not template.is_valid():
        raise ClimbRefused(f"{path}: a `$` that starts no blank; write `$$` for a dollar sign")
    unknown = sorted(set(template.get_identifiers()) - BLANKS)
    if unknown:
        raise ClimbRefused(
            f"{path}: blanks no proposer fills: {', '.join('$' + u for u in unknown)}; "
            f"the blanks are {', '.join('$' + b for b in sorted(BLANKS))}"
        )
    if MANIFEST not in template.template:
        raise ClimbRefused(
            f"{path}: the brief never names {MANIFEST}: tell the proposer to edit "
            f"arms/<slot>/tree/ and write arms/<slot>/{MANIFEST} last, or every slot is discarded"
        )
