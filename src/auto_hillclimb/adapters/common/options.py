"""Readers for the loose option mappings of a climb declaration. A value of the wrong shape
is a `ClimbRefused`: the climb is not started."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Final, Literal

from auto_hillclimb.core.errors import ClimbRefused

__all__ = [
    "CACHE_DIR",
    "OptionSection",
    "choice_option",
    "number_option",
    "refuse_unknown",
    "resolve_path",
    "text_option",
    "tool_path",
]

#: Where a program an adapter runs, or a task set it fetches, is installed by default.
CACHE_DIR: Final = Path.home() / ".cache" / "auto-hillclimb"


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


#: The option mappings of a declaration, each read by one adapter.
OptionSection = Literal[
    "target_options", "benchmark_options", "proposer_options", "classifier_options", "user_options"
]


def refuse_unknown(
    options: Mapping[str, object], known: Iterable[str], section: OptionSection, adapter: str
) -> None:
    """Refuse a key ``adapter`` does not read, in one wording for every adapter:
    ``unknown <section> for <adapter>: <keys>``."""
    unknown = sorted(set(options) - set(known))
    if unknown:
        raise ClimbRefused(f"unknown {section} for {adapter}: {', '.join(unknown)}")


def tool_path(environ: Mapping[str, str] | None, env_name: str, default: Sequence[str]) -> Path:
    """Where a program is installed: ``env_name`` when set, else ``default`` under
    `CACHE_DIR`. Never in a declaration: where a program is installed is a fact about the
    machine, not the climb."""
    source = os.environ if environ is None else environ
    return Path(source.get(env_name) or str(CACHE_DIR.joinpath(*default))).expanduser()


def text_option(options: Mapping[str, object], key: str, message: str) -> str:
    """A required, non-empty text option; ``message`` refuses anything else."""
    value = options.get(key)
    if not isinstance(value, str) or not value:
        raise ClimbRefused(message)
    return value


def choice_option(
    options: Mapping[str, object], key: str, choices: Sequence[str], default: str, message: str
) -> str:
    """One of ``choices`` (``default`` when absent); ``message`` refuses anything else."""
    value = options.get(key, default)
    if value not in choices:
        raise ClimbRefused(message)
    return str(value)
