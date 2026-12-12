"""A harness as named components on axes: what a target declares, and what a climb opens.

target_components   the target's own (`Componented`), or the one component every surface
                    is without them: the whole surface, on the ``code`` axis
open_components     the components a climb's surface names, by name or by axis; a name
                    that is neither is refused before anything runs
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import get_args

from auto_hillclimb.core.climb import Axis, Component, Surface
from auto_hillclimb.core.ports import Componented, TargetAdapter

__all__ = ["AXES", "SURFACE_COMPONENT", "default_component", "open_components", "target_components"]

AXES: tuple[str, ...] = get_args(Axis)
#: The name of the one component a target that declares none has.
SURFACE_COMPONENT = "surface"


def default_component(surface: Surface) -> Component:
    """The whole surface as one component. A target that declares no components says nothing
    about what its files are, so the axis is the widest: the harness's own source."""
    return Component(name=SURFACE_COMPONENT, axis="code", include=surface.include)


def target_components(target: TargetAdapter) -> tuple[Component, ...]:
    """What ``target`` declares (`Componented`), else its surface as one component."""
    if isinstance(target, Componented):
        return tuple(target.components())
    return (default_component(target.surface()),)


def open_components(surface: Surface, declared: Sequence[Component]) -> tuple[Component, ...]:
    """The components ``surface.components`` names, in declared order: a name opens that
    component, an axis opens every component on it. Empty when the surface names none (the
    surface is then read as one piece). A `ValueError` names what the target does not have."""
    if not surface.components:
        return ()
    names = {c.name for c in declared}
    unknown = [n for n in surface.components if n not in names and n not in AXES]
    if unknown:
        raise ValueError(
            f"the surface opens what the target does not declare: {', '.join(unknown)}; its "
            "components are " + ", ".join(f"{c.name} ({c.axis})" for c in declared)
        )
    axes = {c.axis for c in declared}
    empty = [n for n in surface.components if n not in names and n not in axes]
    if empty:
        raise ValueError(f"the target declares no component on the axis: {', '.join(empty)}")
    wanted = set(surface.components)
    opened = tuple(c for c in declared if c.name in wanted or c.axis in wanted)
    carried = [c.name for c in opened if c.state_class == "carried"]
    if carried:
        raise ValueError(
            f"the surface opens a component whose state is carried from cell to cell: "
            f"{', '.join(carried)}; carried state is allowed only inside an episode (a fixed "
            "sequence of cases scored as one cell), which is planned"
        )
    return opened
