"""What each bundled process target needs on this machine, in one place: the paths its
factory looks for (read from the factory itself, so this never drifts from it), the Node
versions it runs on, the version it was proved on, and the fake-key probe that comes with it.
``doctor`` checks these and ``target fetch`` makes them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.targets.hermes.factory import (
    HERMES_EXPORT_ENV,
    HERMES_PYTHON_ENV,
    HERMES_TEST_PYTHON_ENV,
    hermes_paths,
    hermes_test_python,
)
from auto_hillclimb.adapters.targets.openclaw.factory import (
    OPENCLAW_ENTRY_ENV,
    OPENCLAW_NODE_ENV,
    openclaw_paths,
)
from auto_hillclimb.adapters.targets.pi.factory import PI_EXPORT_ENV, PI_NODE_ENV, pi_paths

__all__ = [
    "FETCHABLE",
    "PROCESS_TARGETS",
    "NodeRange",
    "Place",
    "TargetNeeds",
    "node_version",
]


@dataclass(frozen=True)
class Place:
    """One path a target's factory looks for: what it is, the variable that names another
    place, and the path with no variable set (under ``~/.cache/auto-hillclimb/``)."""

    what: str
    env: str
    find: Callable[[Mapping[str, str] | None], Path]
    is_dir: bool = False
    #: Needed only by some climbs (hermes's test environment: a surface with source files).
    only_for: str = ""

    def path(self, environ: Mapping[str, str] | None = None) -> Path:
        return self.find(environ)


@dataclass(frozen=True)
class NodeRange:
    """The Node versions a target runs on: at least ``low``, below ``below`` when set, or at
    least ``also`` when set."""

    low: tuple[int, int]
    below: tuple[int, int] | None = None
    also: tuple[int, int] | None = None

    def holds(self, version: tuple[int, int]) -> bool:
        if self.also is not None and version >= self.also:
            return True
        return version >= self.low and (self.below is None or version < self.below)

    def __str__(self) -> str:
        low = f"{self.low[0]}.{self.low[1]} or later"
        if self.below is not None:
            low += f" (below {self.below[0]})"
        if self.also is not None:
            low += f", or {self.also[0]}.{self.also[1]} or later"
        return low


@dataclass(frozen=True)
class TargetNeeds:
    name: str
    places: tuple[Place, ...]
    #: The place of the Node it runs on; None: not a Node program.
    node: Place | None = None
    node_range: NodeRange | None = None
    #: The version the adapter was proved on: a git ref of its source, or a package version.
    #: None: not written down when it was proved; ``target fetch`` then needs ``--ref``.
    proved_ref: str | None = None
    #: Where its source is fetched from by default.
    upstream: str = ""
    #: The fake-key probe that comes with it, run before any real call.
    probe: str = ""


def _hermes_python(environ: Mapping[str, str] | None) -> Path:
    return hermes_paths(environ)[0]


def _hermes_export(environ: Mapping[str, str] | None) -> Path:
    return hermes_paths(environ)[1]


def _pi_node(environ: Mapping[str, str] | None) -> Path:
    return pi_paths(environ)[0]


def _pi_export(environ: Mapping[str, str] | None) -> Path:
    return pi_paths(environ)[1]


def _openclaw_node(environ: Mapping[str, str] | None) -> Path:
    return openclaw_paths(environ)[0]


def _openclaw_entry(environ: Mapping[str, str] | None) -> Path:
    return openclaw_paths(environ)[1]


_PI_NODE: Final = Place("pi's Node", PI_NODE_ENV, _pi_node)
_OPENCLAW_NODE: Final = Place("openclaw's Node", OPENCLAW_NODE_ENV, _openclaw_node)

#: The process targets, by name. Node ranges from each target's notes
#: (`adapters/targets/pi/CLAUDE.md`, `adapters/targets/openclaw/CLAUDE.md`); proved versions
#: from `docs/notes/pi-adapter.md` and `docs/notes/openclaw-adapter.md`.
PROCESS_TARGETS: Final[Mapping[str, TargetNeeds]] = {
    "hermes": TargetNeeds(
        "hermes",
        (
            Place("the hermes environment's interpreter", HERMES_PYTHON_ENV, _hermes_python),
            Place("the export of hermes's source", HERMES_EXPORT_ENV, _hermes_export, True),
            Place(
                "the hermes test environment's interpreter",
                HERMES_TEST_PYTHON_ENV,
                hermes_test_python,
                only_for="a surface that holds hermes source",
            ),
        ),
        upstream="https://github.com/NousResearch/hermes-agent",
    ),
    "pi": TargetNeeds(
        "pi",
        (Place("the export of pi's source", PI_EXPORT_ENV, _pi_export, True),),
        node=_PI_NODE,
        node_range=NodeRange((22, 19)),
        proved_ref="833139f75",
        upstream="https://github.com/earendil-works/pi",
        probe="examples/pi/probe_fake_key.py",
    ),
    "openclaw": TargetNeeds(
        "openclaw",
        (Place("openclaw's launcher", OPENCLAW_ENTRY_ENV, _openclaw_entry),),
        node=_OPENCLAW_NODE,
        node_range=NodeRange((24, 16), below=(25, 0), also=(26, 1)),
        proved_ref="2026.12.1",
        upstream="openclaw",
        probe="examples/openclaw_smoke/probe_fake_key.py",
    ),
}

#: The targets ``target fetch`` makes.
FETCHABLE: Final = tuple(PROCESS_TARGETS)

_VERSION: Final = re.compile(r"v?(\d+)\.(\d+)")


def node_version(said: str) -> tuple[int, int] | None:
    """``node --version``'s answer as (major, minor), or None."""
    found = _VERSION.search(said)
    return (int(found.group(1)), int(found.group(2))) if found else None
