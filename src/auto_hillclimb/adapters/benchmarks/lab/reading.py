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

The same module makes the readable copies a declaration may ask for (``readable_copies``):
`copy_text` turns a task's own ``.docx`` or ``.xlsx`` document into text at stage time, for
an agent whose tools cannot open the container. It is never used to grade: the grader reads
no ``.xlsx``, and `READER_ID` does not cover `xlsx_text`. `COPIES_ID` names what a copy holds
in the benchmark's content hash.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Final, Protocol
from xml.etree import ElementTree

__all__ = [
    "COPIES_ID",
    "COPY_SUFFIXES",
    "MAX_TEXT_CHARS",
    "READER_ID",
    "UNREADABLE_PREFIX",
    "OutputReader",
    "PackageReader",
    "copy_text",
    "docx_text",
    "looks_unreadable",
    "unreadable",
    "xlsx_text",
]

#: Names what a readable copy holds, in the content hash of a benchmark that makes them.
#: Change it whenever the text `copy_text` yields changes.
COPIES_ID: Final = "readable-copies-1"

#: The document types a readable copy is made of: containers an agent's plain file reader
#: shows as binary. A text document (``.eml``, ``.md``, ``.csv`` …) is readable as it is.
COPY_SUFFIXES: Final = frozenset({".docx", ".xlsx"})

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


_S: Final = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R: Final = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PR: Final = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _strings(node: ElementTree.Element | None) -> str:
    """The text of a shared or inline string: its runs, with phonetic hints left out."""
    if node is None:
        return ""
    return "".join(t.text or "" for t in node.iter(f"{_S}t"))


def _column(reference: str) -> int:
    """``C7`` gives 2: the zero-based column of a cell reference."""
    number = 0
    for char in reference:
        if not char.isalpha():
            break
        number = number * 26 + ord(char.upper()) - ord("A") + 1
    return number - 1


def _cell(cell: ElementTree.Element, shared: list[str]) -> str:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return _strings(cell.find(f"{_S}is")).strip()
    value = cell.findtext(f"{_S}v") or ""
    if kind == "s" and value.isdigit() and int(value) < len(shared):
        return shared[int(value)].strip()
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    return value.strip()


def _sheet_rows(root: ElementTree.Element, shared: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in root.iter(f"{_S}row"):
        cells: dict[int, str] = {}
        for index, cell in enumerate(row.findall(f"{_S}c")):
            reference = cell.get("r")
            cells[_column(reference) if reference else index] = _cell(cell, shared)
        if any(cells.values()):
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
    return rows


def xlsx_text(path: Path) -> str:
    """Every sheet of a ``.xlsx``, in workbook order, as a heading and a pipe table. A cell
    shows its stored value: a formula's last computed result, a number unformatted. Raises
    on a file that is not one."""
    with zipfile.ZipFile(path) as package:
        names = set(package.namelist())
        shared = (
            [
                _strings(item)
                for item in ElementTree.fromstring(package.read("xl/sharedStrings.xml")).findall(
                    f"{_S}si"
                )
            ]
            if "xl/sharedStrings.xml" in names
            else []
        )
        targets = {
            rel.get("Id"): rel.get("Target", "")
            for rel in ElementTree.fromstring(package.read("xl/_rels/workbook.xml.rels")).iter(
                f"{_PR}Relationship"
            )
        }
        workbook = ElementTree.fromstring(package.read("xl/workbook.xml"))
        blocks: list[str] = []
        for sheet in workbook.iter(f"{_S}sheet"):
            target = targets.get(sheet.get(f"{_R}id"), "")
            part = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            if part not in names:
                continue
            rows = _sheet_rows(ElementTree.fromstring(package.read(part)), shared)
            lines = [f"## {sheet.get('name', part)}"]
            if rows:
                width = max(len(row) for row in rows)
                for number, row in enumerate(rows):
                    padded = [cell.replace("|", "\\|") for cell in row] + [""] * (width - len(row))
                    lines.append("| " + " | ".join(padded) + " |")
                    if number == 0:
                        lines.append("|" + " --- |" * width)
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def copy_text(path: Path) -> str:
    """The text of a ``.docx`` or ``.xlsx`` document, for its readable copy. Raises on a file
    that cannot be read as one, or of another type (`COPY_SUFFIXES`)."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return docx_text(path)
    if suffix == ".xlsx":
        return xlsx_text(path)
    raise ValueError(f"no readable copy is made of {suffix} files")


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
