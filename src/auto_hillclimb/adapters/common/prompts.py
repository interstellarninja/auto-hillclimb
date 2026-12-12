"""A model-calling agent's prompts: Markdown templates in a ``prompts/`` folder beside its module,
with ``$name`` blanks filled the way a proposer brief's are (`string.Template`, `brief.py`).

Each folder holds a ``README.md``: the agent's role, what it is shown, what it must answer,
what it cannot see, and each template's blanks. A filled value is never read again, so a
``$`` or a brace in a persona or a view reaches the model as written. A template's last
newline ends the file, not the prompt: it is not sent.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from string import Template
from typing import Final

__all__ = ["PROMPTS_DIR", "Prompts"]

#: The folder beside an agent's module that holds its templates.
PROMPTS_DIR: Final = "prompts"


@cache
def _read(path: Path) -> str:
    return path.read_text("utf-8").removesuffix("\n")


class Prompts:
    """One agent's templates: ``Prompts(__file__)`` in the agent's module."""

    def __init__(self, module_file: str | Path) -> None:
        self.folder = Path(module_file).parent / PROMPTS_DIR

    def text(self, name: str, /) -> str:
        """The template ``name`` as written, without its last newline."""
        return _read(self.folder / name)

    def blanks(self, name: str, /) -> frozenset[str]:
        """The ``$name`` blanks the template ``name`` has."""
        return frozenset(Template(self.text(name)).get_identifiers())

    def render(self, name: str, /, **blanks: object) -> str:
        """The template ``name`` with every blank filled. A blank not given, or a value for a
        blank the template does not have, is a `ValueError`: the code and the template drifted
        apart."""
        wanted = self.blanks(name)
        if wanted != blanks.keys():
            missing = ", ".join(f"${b}" for b in sorted(wanted - blanks.keys())) or "none"
            extra = ", ".join(f"${b}" for b in sorted(blanks.keys() - wanted)) or "none"
            raise ValueError(
                f"{self.folder / name}: blanks not given: {missing}; given but not in it: {extra}"
            )
        return Template(self.text(name)).substitute(blanks)
