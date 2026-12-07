"""Turn a deliverable file into the text a judge reads.

Every LAB criterion is a question about the content of a file the agent wrote, and the judge
is a language model, so something has to open the container. This reader is the project's
own and needs no dependency:

    .docx                 paragraphs, headings, list items and tables, from the package's XML
    .md .txt .json …      decoded as UTF-8
    anything else         unreadable: the criterion is ungraded, never judged on a placeholder

A read never raises. A file that cannot be read comes back as a marked placeholder, and the
scorer turns that into ``ungraded`` without a judge call (upstream's ``error`` verdict).

Known difference from upstream at ``v1.4.0``: its scorer reads ``.docx`` with the ``pandoc``
binary, tracked changes shown and margin comments appended, ``.xlsx`` with pandas, ``.pptx``
with markitdown and ``.pdf`` with pdfplumber. This reader shows a ``.docx`` with every tracked
change accepted and no comments, and does not read the other three. `READER_ID` is part of the
scorer hash, so a climb cannot change readers mid-run.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Final, Protocol
from xml.etree import ElementTree

__all__ = [
    "MAX_TEXT_CHARS",
    "READER_ID",
    "UNREADABLE_PREFIX",
    "OutputReader",
    "PackageReader",
    "looks_unreadable",
    "unreadable",
]

#: Names this reader in the scorer hash. Change it whenever the text a file yields changes.
READER_ID: Final = "package-reader-1"

#: Ceiling on one file's text, in characters: a longer file is cut with a marker the judge
#: can see, which is better than a judge call that dies on its context limit.
MAX_TEXT_CHARS: Final = 400_000

TRUNCATION_MARKER: Final = (
    "\n\n[TRUNCATED: this file was longer than the judge context allows. "
    "Absence of content below this point is NOT evidence that the agent omitted it.]"
)

UNREADABLE_PREFIX: Final = "(could not read "

_TEXT_SUFFIXES: Final = frozenset(
    {"", ".md", ".markdown", ".txt", ".text", ".json", ".csv", ".tsv", ".html", ".htm", ".xml"}
)
_W: Final = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def unreadable(path: Path, reason: str) -> str:
    """The placeholder that stands for a file that could not be opened."""
    return f"{UNREADABLE_PREFIX}{path.name}: {reason})"


def looks_unreadable(text: str) -> bool:
    return text.startswith(UNREADABLE_PREFIX)


class OutputReader(Protocol):
    """Extract a deliverable's text for grading. Never raises."""

    @property
    def reader_id(self) -> str: ...

    def read_as_text(self, path: Path) -> str: ...


def _run_text(node: ElementTree.Element) -> str:
    """The visible text under ``node``: runs, tabs and breaks, with deleted text left out."""
    parts: list[str] = []
    for element in node.iter():
        if element.tag == f"{_W}t":
            parts.append(element.text or "")
        elif element.tag == f"{_W}tab":
            parts.append("\t")
        elif element.tag in (f"{_W}br", f"{_W}cr"):
            parts.append("\n")
    return "".join(parts)


def _paragraph(node: ElementTree.Element) -> str:
    text = _run_text(node).strip()
    if not text:
        return ""
    properties = node.find(f"{_W}pPr")
    if properties is None:
        return text
    style = properties.find(f"{_W}pStyle")
    name = (style.get(f"{_W}val") or "") if style is not None else ""
    if name.lower().startswith("heading") and name[-1:].isdigit():
        return f"{'#' * min(int(name[-1]), 6)} {text}"
    if name.lower() == "title":
        return f"# {text}"
    if properties.find(f"{_W}numPr") is not None:
        return f"- {text}"
    return text


def _table(node: ElementTree.Element) -> str:
    rows: list[str] = []
    for row in node.findall(f"{_W}tr"):
        cells = [
            " ".join(_run_text(p).strip() for p in cell.iter(f"{_W}p")).strip()
            for cell in row.findall(f"{_W}tc")
        ]
        rows.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
        if len(rows) == 1:
            rows.append("|" + " --- |" * len(cells))
    return "\n".join(rows)


def docx_text(path: Path) -> str:
    """The body of a ``.docx`` as markdown-like text. Raises on a file that is not one."""
    with zipfile.ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
    body = root.find(f"{_W}body")
    if body is None:
        raise ValueError("the document has no body")
    blocks: list[str] = []
    for child in body:
        if child.tag == f"{_W}p":
            blocks.append(_paragraph(child))
        elif child.tag == f"{_W}tbl":
            blocks.append(_table(child))
    return "\n\n".join(block for block in blocks if block)


class PackageReader:
    """Reads ``.docx`` and plain text with the standard library alone."""

    def __init__(self, *, max_chars: int = MAX_TEXT_CHARS) -> None:
        self._max_chars = max_chars

    @property
    def reader_id(self) -> str:
        return READER_ID

    def read_as_text(self, path: Path) -> str:
        try:
            text = self._extract(path)
        except Exception as exc:  # a reader that raises would lose the whole rubric
            return unreadable(path, f"{type(exc).__name__}: {exc}")
        if len(text) > self._max_chars:
            return text[: self._max_chars] + TRUNCATION_MARKER
        return text

    def _extract(self, path: Path) -> str:
        if not path.is_file():
            return unreadable(path, "file not found")
        if path.stat().st_size == 0:
            return unreadable(path, "file is empty")
        suffix = path.suffix.lower()
        if suffix == ".docx":
            text = docx_text(path)
            return text or unreadable(path, "the document has no text")
        if suffix in _TEXT_SUFFIXES:
            return path.read_bytes().decode("utf-8")
        return unreadable(path, f"this build has no reader for {suffix} files")
