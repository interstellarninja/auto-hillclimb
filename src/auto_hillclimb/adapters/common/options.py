"""Readers for the loose option mappings of a climb declaration. A value of the wrong shape
is a `ClimbRefused`: the climb is not started."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

from auto_hillclimb.core.errors import ClimbRefused

__all__ = ["number_option", "refuse_unknown", "resolve_path"]


def resolve_path(value: object, folder: Path) -> str:
    """``value`` as an absolute path; a relative one is read against ``folder``."""
    if not isinstance(value, str) or not value:
        raise ClimbRefused("a path in the declaration is missing or not text")
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else (folder / path).resolve())


def number_option(value: object, what: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ClimbRefused(f"{what} must be a number")
    return float(value)


def refuse_unknown(options: Mapping[str, object], known: Iterable[str], what: str) -> None:
    unknown = sorted(set(options) - set(known))
    if unknown:
        raise ClimbRefused(f"unknown {what}: {', '.join(unknown)}")
