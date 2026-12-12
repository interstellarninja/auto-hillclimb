"""What a target does to a case folder after its agent has run, and the throwaway root the
agent runs in.

    finish_docx   render the ``.docx`` deliverables an agent with text-only file tools wrote
                  as markdown:
                      <workdir>/output/report.docx.md   written by the agent
                      <workdir>/output/report.docx      rendered from it here
                      <workdir>/sources/report.docx.md  the markdown, kept beside ``output/``
    scrub         replace any credential's value in what the run wrote
    written       the files the run left under ``output/``
    collect       the three above, in order, after a run
    make_root     one owner-only folder per run, outside the run directory, named for the
                  process that made it (``<prefix><pid>-...``)
    throwaway_root    `make_root` for a target's run: outside the run directory and the case
                  folder, a refusal there is a `TargetError`
    temp_parent   where the throwaway roots are made: the folder a target was given, or the
                  system temp folder
    sweep_stale_roots   delete the roots a killed process left
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.process import alive
from auto_hillclimb.adapters.common.trace import REDACTED
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "DOCX_NOTE",
    "OUTPUT_DIR",
    "SOURCES_DIR",
    "Collected",
    "collect",
    "finish_docx",
    "make_root",
    "scrub",
    "sweep_stale_roots",
    "temp_parent",
    "throwaway_root",
    "written",
]

OUTPUT_DIR: Final = "output"
#: Where the markdown behind a rendered ``.docx`` is kept: beside ``output/``, never in it.
SOURCES_DIR: Final = "sources"
_ZIP_MAGIC: Final = b"PK\x03\x04"

#: What an agent whose file tools write text is told about a ``.docx`` deliverable.
DOCX_NOTE: Final = (
    "Your file tools write text only. For a deliverable whose name ends in .docx, write its "
    "whole content as Markdown to that same path with .md added (for example "
    "output/report.docx.md). It is converted to a Word document when you finish; do not try "
    "to write the .docx itself."
)


def finish_docx(workdir: Path, render: Callable[[str, Path], None]) -> list[str]:
    """Render each markdown deliverable that stands for a ``.docx``; returns their names,
    relative to ``workdir``."""
    output = workdir / OUTPUT_DIR
    converted: list[str] = []
    if not output.is_dir():
        return converted
    for path in sorted(p for p in output.rglob("*") if p.is_file() and not p.is_symlink()):
        name = path.name.lower()
        if name.endswith(".docx.md"):
            target = path.with_name(path.name[: -len(".md")])
        elif name.endswith(".docx") and path.read_bytes()[:4] != _ZIP_MAGIC:
            target = path
        else:
            continue
        markdown = path.read_text("utf-8", "replace")
        kept = workdir / SOURCES_DIR / (target.relative_to(output).as_posix() + ".md")
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(markdown, "utf-8")
        path.unlink()
        render(markdown, target)
        converted.append(target.relative_to(workdir).as_posix())
    return converted


def scrub(workdir: Path, secrets: Sequence[str]) -> list[str]:
    """Replace a credential's value in anything the run wrote under ``output/`` and
    ``sources/``; returns the files changed."""
    changed: list[str] = []
    for folder in (workdir / OUTPUT_DIR, workdir / SOURCES_DIR):
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
            body = path.read_bytes()
            clean = body
            for secret in secrets:
                clean = clean.replace(secret.encode("utf-8"), REDACTED.encode("utf-8"))
            if clean != body:
                path.write_bytes(clean)
                changed.append(path.relative_to(workdir).as_posix())
    return changed


def written(workdir: Path) -> tuple[str, ...]:
    """The files under ``output/``, relative to ``workdir``."""
    output = workdir / OUTPUT_DIR
    if not output.is_dir():
        return ()
    return tuple(
        sorted(p.relative_to(workdir).as_posix() for p in output.rglob("*") if p.is_file())
    )


@dataclass(frozen=True)
class Collected:
    """What a run left in its case folder, after rendering and scrubbing."""

    converted: list[str]
    scrubbed: list[str]
    written: tuple[str, ...]


def collect(
    workdir: Path, render: Callable[[str, Path], None], secrets: Sequence[str]
) -> Collected:
    """Render the ``.docx`` deliverables, scrub every credential, then list what is left."""
    converted = finish_docx(workdir, render)
    scrubbed = scrub(workdir, secrets)
    return Collected(converted, scrubbed, written(workdir))


def sweep_stale_roots(parent: Path, prefix: str) -> list[str]:
    """Delete the roots named ``<prefix><pid>-...`` whose process no longer exists: what an
    earlier process left when it was killed. Returns their names."""
    removed: list[str] = []
    for path in parent.glob(f"{prefix}*"):
        owner = path.name[len(prefix) :].split("-", 1)[0]
        if path.is_dir() and not path.is_symlink() and owner.isdigit() and not alive(int(owner)):
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path.name)
    return removed


def make_root(parent: Path, prefix: str, *, outside: Sequence[Path]) -> Path:
    """A fresh owner-only folder under ``parent``, after sweeping stale ones. ``parent`` may
    not lie inside any of ``outside`` (the run directory, the case folder): the root sits
    beside the key's process. Raises `ValueError` when it would."""
    parent = parent.resolve()
    for inside in outside:
        if parent.is_relative_to(inside):
            raise ValueError(
                f"the throwaway root would be inside {inside}: it must be outside the run "
                "directory, because it sits beside the key's process"
            )
    sweep_stale_roots(parent, prefix)
    root = Path(tempfile.mkdtemp(prefix=f"{prefix}{os.getpid()}-", dir=parent))
    root.chmod(0o700)
    return root


def temp_parent(given: Path | None) -> Path:
    """Where a target makes its throwaway roots: ``given``, or the system temp folder."""
    return (given or Path(tempfile.gettempdir())).resolve()


def throwaway_root(
    parent: Path,
    prefix: str,
    *,
    variant_root: str,
    workdir: Path,
    usage: Sequence[UsageRow] | None = (),
) -> Path:
    """A run's root under ``parent``, outside the run directory (two levels above the
    variant) and the case folder. Refused as a `TargetError` carrying ``usage``."""
    try:
        return make_root(
            parent, prefix, outside=(Path(variant_root).resolve().parent.parent, workdir)
        )
    except ValueError as exc:
        raise TargetError(str(exc), usage=usage) from exc
