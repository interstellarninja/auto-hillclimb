"""A variant's memory seed: notes the agent reads at the start of every run, the same for every
target with a ``memory_seed`` axis.

    memory/<name>.md     one note per file, plain text; at most `MAX_MEMORY_BYTES` in all

The cheapest mechanism every harness honours is an include: the notes are appended to the
instruction file the target lays for the run (`memory_include`), never to the variant's own
copy. Each run lays them fresh from the arm's files and drops whatever the run did, so the
seed's state class is ``per_cell``; a seed carried from one cell to the next needs an episode.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from auto_hillclimb.core.errors import TargetError

__all__ = [
    "MAX_MEMORY_BYTES",
    "MEMORY_DIR",
    "MEMORY_HEADING",
    "load_memory",
    "memory_include",
]

MEMORY_DIR: Final = "memory"
#: The most the whole seed may hold: it is in the context of every call of the run.
MAX_MEMORY_BYTES: Final = 32_000
#: What opens the notes in the laid instruction file.
MEMORY_HEADING: Final = "## Notes from earlier work"


def load_memory(root: Path) -> tuple[tuple[str, str], ...]:
    """The notes under ``root/memory``, by file name, checked; none when the folder is absent."""
    folder = root / MEMORY_DIR
    if not folder.exists():
        return ()
    if folder.is_symlink() or not folder.is_dir():
        raise TargetError(f"{MEMORY_DIR} must be a folder")
    entries = sorted(folder.iterdir())
    refused = [p.name for p in entries if p.is_symlink() or not p.is_file() or p.suffix != ".md"]
    if refused:
        raise TargetError(
            f"{MEMORY_DIR} holds only .md notes, one level deep; not: {', '.join(refused)}"
        )
    notes: list[tuple[str, str]] = []
    for path in entries:
        try:
            text = path.read_text("utf-8")
        except UnicodeDecodeError:
            raise TargetError(f"{MEMORY_DIR}/{path.name} is not text") from None
        if not text.strip():
            raise TargetError(f"{MEMORY_DIR}/{path.name} is empty")
        notes.append((path.name, text))
    total = sum(len(text.encode("utf-8")) for _, text in notes)
    if total > MAX_MEMORY_BYTES:
        raise TargetError(f"{MEMORY_DIR} holds {total} bytes; the most is {MAX_MEMORY_BYTES}")
    return tuple(notes)


def memory_include(notes: tuple[tuple[str, str], ...]) -> str:
    """What is appended to the laid instruction file; empty for no notes."""
    if not notes:
        return ""
    parts = [f"### {name}\n\n{text.strip()}" for name, text in notes]
    return f"\n\n{MEMORY_HEADING}\n\n" + "\n\n".join(parts) + "\n"
